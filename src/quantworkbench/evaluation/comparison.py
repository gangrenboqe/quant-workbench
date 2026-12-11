"""comparison.py —— 回测结果比较纪律（规范 9.2，Gate 3）。

本模块只读 backtest_runs / metrics，不参与策略执行。

两条纪律：
1. 比较一致性：不同策略/不同 run 比较前，必须核对 dataset_id、回测区间
   （切分边界）、成本假设（初始资金/手续费/滑点/仓位上限/年化天数）。
   任一不同 → 拒绝比较并列出差异（规范 9.2「基准策略是否使用相同数据区间」）。
2. 防反复调参：同一 dataset + 同一策略 + 同一 test 区间上，若历史 run 出现过
   多组不同参数，说明样本外成绩已被重复用于选参——样本外即失效，必须提示。
   （机制是计数标注，不是阻断：边界见 oos_reuse_report 文档。）
"""
import json

# 参与一致性核对的成本/设置字段（backtest_runs 列 + config_json 键）
RUN_COLUMNS = ("dataset_id", "start_date", "end_date", "initial_cash",
               "commission_rate", "slippage_rate", "position_limit")
CONFIG_FIELDS = ("trading_days",)


def run_profile(conn, run_id):
    """读一次 run 的可比较画像（数据集/区间/成本/参数）。"""
    row = conn.execute("SELECT * FROM backtest_runs WHERE run_id=?", (run_id,)).fetchone()
    if row is None:
        raise ValueError("运行不存在：%s" % run_id)
    cfg = json.loads(row["config_json"]) if row["config_json"] else {}
    profile = {k: row[k] for k in RUN_COLUMNS}
    profile["run_id"] = run_id
    profile["strategy_name"] = row["strategy_name"]
    profile["strategy_version"] = row["strategy_version"]
    for f in CONFIG_FIELDS:
        profile[f] = cfg.get(f)
    profile["params"] = cfg.get("params", {})
    profile["dataset_checksum"] = cfg.get("dataset_checksum")
    return profile


def compare_profiles(pa, pb):
    """返回差异列表（空列表 = 可比较）。策略名与参数允许不同，其余必须一致。"""
    diffs = []
    if pa["dataset_id"] != pb["dataset_id"]:
        diffs.append("dataset_id 不同：%s vs %s" % (pa["dataset_id"], pb["dataset_id"]))
    elif pa.get("dataset_checksum") != pb.get("dataset_checksum"):
        diffs.append("同 dataset_id 但数据 checksum 不同（数据集被改动过）")
    if (pa["start_date"], pa["end_date"]) != (pb["start_date"], pb["end_date"]):
        diffs.append("回测区间（切分边界）不同：%s~%s vs %s~%s"
                     % (pa["start_date"], pa["end_date"],
                        pb["start_date"], pb["end_date"]))
    for f in ("initial_cash", "commission_rate", "slippage_rate",
              "position_limit", "trading_days"):
        if pa[f] != pb[f]:
            diffs.append("成本/设置不同：%s = %s vs %s" % (f, pa[f], pb[f]))
    return diffs


def assert_comparable(conn, run_id_a, run_id_b):
    """可比较则返回 (pa, pb)；否则抛 ValueError 并列出全部差异。"""
    pa = run_profile(conn, run_id_a)
    pb = run_profile(conn, run_id_b)
    diffs = compare_profiles(pa, pb)
    if diffs:
        raise ValueError("拒绝比较（规范 9.2 比较一致性）：" + "；".join(diffs))
    return pa, pb


def oos_reuse_report(conn, dataset_id, strategy_name, test_start, test_end):
    """统计同一 test 区间上该策略的历史 run 与参数组数。

    distinct_param_sets > 1 → 样本外被反复调参使用，样本外成绩失效，必须提示。
    边界说明：这是「计数标注」机制，不是硬阻断——它只能看到落库的 run；
    在库外改参再导入新数据绕过切分记录的行为检测不到。
    """
    rows = conn.execute(
        "SELECT run_id, config_json FROM backtest_runs"
        " WHERE dataset_id=? AND strategy_name=? AND start_date=? AND end_date=?"
        " AND status='completed' ORDER BY created_at",
        (dataset_id, strategy_name, test_start, test_end)).fetchall()
    param_sets = {}
    for r in rows:
        cfg = json.loads(r["config_json"]) if r["config_json"] else {}
        key = json.dumps(cfg.get("params", {}), sort_keys=True, ensure_ascii=False)
        param_sets.setdefault(key, []).append(r["run_id"])
    distinct = len(param_sets)
    warning = None
    if distinct > 1:
        warning = ("样本外重复使用警告：同一 test 区间 [%s, %s] 上该策略已有 %d 组"
                   "不同参数共 %d 次 run——样本外成绩已被用于调参，不再可信，"
                   "需另取更晚区间作真正样本外。" % (test_start, test_end, distinct, len(rows)))
    elif len(rows) > 1:
        warning = ("同一 test 区间上同参数重复 run %d 次（幂等验证可接受；"
                   "若曾据此改参请自查）。" % len(rows))
    return {
        "run_count": len(rows),
        "distinct_param_sets": distinct,
        "param_sets": {k: v for k, v in param_sets.items()},
        "warning": warning,
    }
