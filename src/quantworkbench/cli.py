"""命令行入口。

按 LQRW_IMPLEMENTATION_SPEC.md 第 12 节，命令名可调整，但要有等价功能和中文帮助。
"""
import argparse
import json
import os
import sys

from . import config, data_import, data_quality, database


def _print(obj):
    print(json.dumps(obj, ensure_ascii=False, indent=2, default=str))


def cmd_init(args):
    result = database.init_db(args.db)
    counts = database.table_counts(args.db)
    print("数据库已初始化。")
    print(f"  路径: {args.db or config.DB_PATH}")
    print(f"  schema 版本: {result['schema_version']}")
    print(f"  表数量: {len(result['tables'])}")
    print(f"  已是初始库: {result['already_initialized']}")
    print(f"  各表行数: {counts}")


def cmd_import_csv(args):
    if not os.path.exists(args.file):
        print(f"文件不存在: {args.file}", file=sys.stderr)
        return 2
    result = data_import.import_csv(
        args.file,
        source_name=args.source,
        source_reference=args.reference,
        dataset_name=args.name,
        frequency=args.frequency,
        adjustment_basis=args.adjustment,
        db_path=args.db,
        dry_run=args.dry_run,
    )
    _print(result)
    return 0


def cmd_list_datasets(args):
    rows = data_import.list_datasets(args.db)
    if not rows:
        print("还没有数据集。")
        return 0
    for r in rows:
        print(f"[{r['id']}] {r['dataset_name']}  来源={r['source_name']}  "
              f"文件={r.get('source_file') or '-'}  "
              f"频率={r['frequency']}  复权={r['adjustment_basis']}  "
              f"区间={r['start_date']}~{r['end_date']}  行数={r['row_count']}")
    return 0


def cmd_check_data(args):
    issues = data_quality.check_dataset(
        args.dataset_id, db_path=args.db,
        extreme_threshold=args.threshold,
        trading_calendar=None,
        persist=not args.no_persist,
    )
    summary = data_quality.summarize(issues)
    print(f"数据集 {args.dataset_id} 质量检查完成，共 {summary['total']} 条。")
    print("  按类型:", json.dumps(summary["by_type"], ensure_ascii=False))
    print("  按严重度:", json.dumps(summary["by_severity"], ensure_ascii=False))
    if args.verbose:
        print("\n明细:")
        for i in issues:
            print(f"  [{i.severity}] {i.issue_type} "
                  f"{i.symbol or ''} {i.trade_date or ''} :: {i.description}")
    return 0


def cmd_gen_demo(args):
    from . import demo_data
    paths = demo_data.generate_all(args.out_dir)
    for key, path in paths.items():
        with open(path, "r", encoding="utf-8") as fh:
            count = sum(1 for _ in fh) - 1
        print(f"{key}: {path} ({count} 行)")
    return 0


def cmd_schema(args):
    with database.session(args.db) as conn:
        for t in ("instruments", "datasets", "daily_bars", "backtest_runs",
                  "orders_simulated", "portfolio_snapshots", "metrics",
                  "quality_issues"):
            cols = [r[1] for r in conn.execute(f"PRAGMA table_info({t})")]
            print(f"{t}: {', '.join(cols)}")
    return 0


def _parse_params(pairs):
    """['short_window=5', ...] → dict（值保字符串，策略层做类型校验）。"""
    params = {}
    for item in pairs or []:
        if "=" not in item:
            raise ValueError("参数格式应为 key=value，收到：%r" % item)
        k, v = item.split("=", 1)
        params[k.strip()] = v.strip()
    return params


def cmd_run_backtest(args):
    from decimal import Decimal
    from quantworkbench.backtest.engine import run_backtest
    from quantworkbench.strategies import get_strategy

    try:
        cls = get_strategy(args.strategy)
    except KeyError as e:
        print(str(e), file=sys.stderr)
        return 2
    try:
        params = _parse_params(args.params)
        obj = cls(params)
        result = run_backtest(
            args.db, args.dataset_id, cls.name, cls.version, obj,
            initial_cash=str(Decimal(args.initial_cash)),
            commission_rate=str(Decimal(args.commission)),
            slippage_rate=str(Decimal(args.slippage)),
            position_limit=str(Decimal(args.position_limit)),
            trading_days=args.trading_days,
            params_json=obj.describe()["params"],
        )
    except ValueError as e:
        print(f"参数或数据错误：{e}", file=sys.stderr)
        return 2
    print(f"回测完成 run_id={result['run_id']}（校验和 {result['checksum'][:16]}…）")
    print("  参数:", json.dumps(result["config"]["params"], ensure_ascii=False))
    for sym, s in result["summary"].items():
        print(f"  {sym}: 成交 {s['filled_orders']} 笔 / 拒绝 {s['rejected_orders']} 笔 / "
              f"信号作废 {s['expired_signals']} 条 / 期末权益 {s['final_equity']}")
    print("  指标:")
    for m in result["metrics"]:
        if m["metric_status"] == "ok":
            print(f"    {m['metric_name']:<24} {m['metric_value']}")
        else:
            print(f"    {m['metric_name']:<24} [{m['metric_status']}]")
    return 0


def cmd_show_run(args):
    with database.session(args.db) as conn:
        run = conn.execute("SELECT * FROM backtest_runs WHERE run_id=?",
                           (args.run_id,)).fetchone()
        if run is None:
            print(f"运行不存在：{args.run_id}", file=sys.stderr)
            return 2
        print("── 运行记录 ──")
        for k in run.keys():
            print(f"  {k}: {run[k]}")
        print("── 订单 ──")
        orders = conn.execute("SELECT * FROM orders_simulated WHERE run_id=? ORDER BY id",
                              (args.run_id,)).fetchall()
        for o in orders:
            line = (f"  [{o['status']}] {o['trade_date']} {o['symbol']} {o['side']} "
                    f"数量={o['filled_quantity']} 参考={o['reference_price']}")
            if o["status"] == "filled":
                line += (f" 成交={o['fill_price']} 手续费={o['commission']} "
                         f"滑点={o['slippage_cost']}")
            else:
                line += f" 拒绝原因={o['reject_reason']}"
            print(line)
        print("── 净值（前 10 + 后 3）──")
        snaps = conn.execute("SELECT * FROM portfolio_snapshots WHERE run_id=? "
                             "ORDER BY trade_date", (args.run_id,)).fetchall()
        show = snaps[:10] + (["…"] if len(snaps) > 13 else []) + snaps[-3:] if len(snaps) > 13 else snaps
        for s in show:
            if s == "…":
                print("  …")
            else:
                print(f"  {s['trade_date']} 现金={s['cash']} 市值={s['market_value']} "
                      f"总权益={s['total_equity']} 持仓={s['position_quantity']}")
        print("── 指标 ──")
        metrics = conn.execute("SELECT * FROM metrics WHERE run_id=? ORDER BY id",
                               (args.run_id,)).fetchall()
        for m in metrics:
            if m["metric_status"] == "ok":
                print(f"  {m['metric_name']:<24} {m['metric_value']}")
            else:
                print(f"  {m['metric_name']:<24} [{m['metric_status']}] {m['note'] or ''}")
        return 0


def cmd_compare_runs(args):
    from quantworkbench.evaluation import comparison
    with database.session(args.db) as conn:
        for rid in (args.run_id_a, args.run_id_b):
            row = conn.execute("SELECT * FROM backtest_runs WHERE run_id=?", (rid,)).fetchone()
            if row is None:
                print(f"运行不存在：{rid}", file=sys.stderr)
                return 2
        # Gate 3 纪律：比较前必须核对数据集/切分区间/成本假设，不一致拒绝比较
        try:
            pa, pb = comparison.assert_comparable(conn, args.run_id_a, args.run_id_b)
        except ValueError as e:
            print(str(e), file=sys.stderr)
            return 2
        runs = {args.run_id_a: pa, args.run_id_b: pb}
        for rid, p in runs.items():
            print(f"[{rid}] 策略={p['strategy_name']} v{p['strategy_version']} "
                  f"数据集={p['dataset_id']} 区间={p['start_date']}~{p['end_date']} "
                  f"资金={p['initial_cash']} 费率={p['commission_rate']} "
                  f"滑点={p['slippage_rate']} 仓位={p['position_limit']}")
        print("── 一致性核对通过（同数据集/同切分/同成本）──")
        # 对齐两 run 的指标
        tables = {}
        for rid in runs:
            tables[rid] = {m["metric_name"]: (m["metric_value"], m["metric_status"])
                           for m in conn.execute("SELECT * FROM metrics WHERE run_id=?",
                                                 (rid,)).fetchall()}
        print("── 指标对比（A vs B）──")
        names = sorted(set(tables[args.run_id_a]) | set(tables[args.run_id_b]))
        for name in names:
            va, vb = tables[args.run_id_a].get(name, (None, "missing")), \
                     tables[args.run_id_b].get(name, (None, "missing"))
            sa = va[1] if va[1] == "ok" else f"[{va[1]}]"
            sb = vb[1] if vb[1] == "ok" else f"[{vb[1]}]"
            print(f"  {name:<24} A={va[0] if va[1]=='ok' else sa:<22} "
                  f"B={vb[0] if vb[1]=='ok' else sb}")
        return 0


def cmd_evaluate(args):
    """Gate 3：时间切分 + 样本内/样本外对比 + 泄漏检查 + 样本外重复使用标注。

    纪律：参数只按 train 区间选定（本命令不做任何参数搜索），
    test 区间仅用于最终评估；比较与提示逻辑全在 evaluation 模块（只读）。
    """
    from decimal import Decimal
    from quantworkbench.backtest.engine import run_backtest, load_dataset
    from quantworkbench.evaluation import validation, leakage_checks, comparison
    from quantworkbench.strategies import get_strategy

    try:
        cls = get_strategy(args.strategy)
    except KeyError as e:
        print(str(e), file=sys.stderr)
        return 2
    if args.dataset_id is None:
        print("必须显式指定 --dataset-id（禁止跨数据集混行情）", file=sys.stderr)
        return 2
    try:
        params = _parse_params(args.params)
        obj = cls(params)
        data = load_dataset(args.db, args.dataset_id)
        if not data:
            print(f"数据集 {args.dataset_id} 内没有行情数据", file=sys.stderr)
            return 2
        dates = sorted({d for bars in data.values() for d, *_ in bars})
        split = validation.make_split(dates, args.train_ratio, args.validate_ratio)
    except ValueError as e:
        print(f"参数或数据错误：{e}", file=sys.stderr)
        return 2

    print(f"== 评估 {cls.name} v{cls.version}（dataset_id={args.dataset_id}）==")
    print(f"  切分（按时间顺序，禁止打乱）：共 {len(dates)} 个交易日")
    print(f"    train    {split['train_start']} ~ {split['train_end']}"
          f"（{split['counts']['train']} 天）")
    if split["validate_start"]:
        print(f"    validate {split['validate_start']} ~ {split['validate_end']}"
              f"（{split['counts']['validate']} 天）")
    print(f"    test     {split['test_start']} ~ {split['test_end']}"
          f"（{split['counts']['test']} 天）")
    print(f"  参数（仅在 train 区间选定，test 不参与选参）:",
          json.dumps(obj.describe()["params"], ensure_ascii=False))

    # 泄漏检查：在 train 区间上做前缀因果断言
    if not args.skip_causality:
        sym = sorted(data)[0]
        tr = [(d, c) for d, o, c in data[sym]
              if validation.in_range(d, split["train_start"], split["train_end"])]
        leak = leakage_checks.check_strategy_causality(
            cls, params, [x[0] for x in tr], [x[1] for x in tr])
        mark = "通过" if leak["passed"] else "未通过"
        print(f"  泄漏检查（前缀因果断言）：{mark} —— {leak['message']}")
        print(f"    {leak['boundary']}")
        if not leak["passed"]:
            print("  ⛔ 存在未来数据泄漏，样本外结果不可信，终止评估。")
            return 3

    common = dict(initial_cash=str(Decimal(args.initial_cash)),
                  commission_rate=str(Decimal(args.commission)),
                  slippage_rate=str(Decimal(args.slippage)),
                  position_limit=str(Decimal(args.position_limit)),
                  trading_days=args.trading_days,
                  params_json=obj.describe()["params"])
    r_in = run_backtest(args.db, args.dataset_id, cls.name, cls.version, cls(params),
                        start_date=split["train_start"], end_date=split["train_end"],
                        **common)
    r_out = run_backtest(args.db, args.dataset_id, cls.name, cls.version, cls(params),
                         start_date=split["test_start"], end_date=split["test_end"],
                         **common)
    print(f"  样本内 run_id={r_in['run_id']}  样本外 run_id={r_out['run_id']}")

    mi = {m["metric_name"]: m for m in r_in["metrics"]}
    mo = {m["metric_name"]: m for m in r_out["metrics"]}
    print("── 样本内 vs 样本外指标 ──")
    print(f"  {'指标':<22} {'train(样本内)':<24} test(样本外)")
    for name in ("cumulative_return", "annualized_return", "annualized_volatility",
                 "max_drawdown", "sharpe_ratio", "win_rate", "trade_count",
                 "benchmark_return", "excess_return"):
        def cell(m):
            x = m.get(name)
            if x is None:
                return "—"
            if x["metric_status"] != "ok":
                return f"[{x['metric_status']}]"
            try:
                return f"{float(x['metric_value']):.4f}"
            except (TypeError, ValueError):
                return x["metric_value"]
        print(f"  {name:<24} {cell(mi):<24} {cell(mo)}")

    with database.session(args.db) as conn:
        reuse = comparison.oos_reuse_report(
            conn, args.dataset_id, cls.name,
            split["test_start"], split["test_end"])
    if reuse["warning"]:
        print(f"  ⚠ {reuse['warning']}")
    else:
        print(f"  样本外区间上该策略历史 run：{reuse['run_count']} 次，"
              f"参数组 {reuse['distinct_param_sets']} 组（未见反复调参迹象）")
    print("  纪律提示：样本外成绩不可反复调参；改参后须另取更晚区间重新验证。")
    return 0


def cmd_run_demo(args):
    """一键演示：建库 → 生成/导入三组 fixture → 质检 → 三策略回测 → 出报告。

    全程不联网。报告写到 outputs/reports/data_quality_demo.md。
    """
    from decimal import Decimal
    from . import demo_data
    from quantworkbench.backtest.engine import run_backtest
    from quantworkbench.strategies import get_strategy

    db = args.db or config.DB_PATH
    print("== LQRW run-demo（一键演示，不联网）==")

    # 1) 建库
    database.init_db(db)
    print("[1/5] 数据库已初始化:", db)

    # 2) fixture：缺失才生成，已存在不覆盖
    fixtures = {}
    for key, fname in (("normal", "demo_normal.csv"), ("dirty", "demo_dirty.csv"),
                       ("extreme", "demo_extreme.csv")):
        path = os.path.join(config.FIXTURES_DIR, fname)
        if not os.path.exists(path):
            demo_data.generate_all(config.FIXTURES_DIR)
            break
    for key, fname in (("normal", "demo_normal.csv"), ("dirty", "demo_dirty.csv"),
                       ("extreme", "demo_extreme.csv")):
        fixtures[key] = os.path.join(config.FIXTURES_DIR, fname)
    print("[2/5] 演示 CSV 就绪:", ", ".join(os.path.basename(p) for p in fixtures.values()))

    # 3) 导入（重复导入按 checksum 复用数据集，不产生重复行）
    imports = {}
    for key in ("normal", "dirty", "extreme"):
        r = data_import.import_csv(fixtures[key], source_name="generated",
                                   dataset_name="demo_" + key, db_path=db)
        imports[key] = r
        print(f"[3/5] 导入 demo_{key}: dataset_id={r['dataset_id']} "
              f"解析 {r['parsed_rows']} 行 / 新增 {r['inserted']} / "
              f"重复跳过 {r['skipped_duplicate']} / 值冲突 {r['conflicts']} / "
              f"解析问题 {r['parse_issues']} "
              f"/ sha256={r['checksum'][:12]}…")

    # 4) 质检（解析层问题 + 库内规则合并展示，才能区分三类）
    checks = {}
    for key in ("normal", "dirty", "extreme"):
        parse_issues = data_import.parse_csv(fixtures[key])["issues"]
        issues = data_quality.check_dataset(imports[key]["dataset_id"], db_path=db,
                                            persist=True)
        checks[key] = list(parse_issues) + list(issues)
        s = data_quality.summarize(checks[key])
        print(f"[4/5] 质检 demo_{key}: error={s['by_severity'].get('error', 0)} "
              f"warning={s['by_severity'].get('warning', 0)} "
              f"pending={s['by_severity'].get('pending', 0)}")

    # 5) 三策略回测（干净数据集 demo_normal）
    ds_id = imports["normal"]["dataset_id"]
    runs = {}
    for strat, params in (("buy_hold", None),
                          ("moving_average", {"short_window": 5, "long_window": 20}),
                          ("momentum", {"window": 10, "threshold": "0.02"})):
        cls = get_strategy(strat)
        obj = cls(params)
        res = run_backtest(db, ds_id, cls.name, cls.version, obj,
                           initial_cash="100000", commission_rate="0.0005",
                           slippage_rate="0.0005", position_limit="1",
                           params_json=obj.describe()["params"])
        runs[strat] = res
        m = {x["metric_name"]: x for x in res["metrics"]}
        print(f"[5/5] 回测 {strat}: run_id={res['run_id']} "
              f"checksum={res['checksum'][:12]}… "
              f"期末权益={res['summary']['DEMO_A']['final_equity']} "
              f"累计收益={m['cumulative_return']['metric_value'] or '[' + m['cumulative_return']['metric_status'] + ']'}")

    report = _render_demo_report(db, imports, checks, runs)
    os.makedirs(config.REPORTS_DIR, exist_ok=True)
    report_path = os.path.join(config.REPORTS_DIR, "data_quality_demo.md")
    with open(report_path, "w", encoding="utf-8") as fh:
        fh.write(report)
    print("报告已写入:", report_path)
    return 0


# 解析层问题类型（格式错误）——与业务异常、待人工确认三分
_PARSE_LEVEL = {"missing_columns", "missing_symbol", "bad_date", "bad_number"}


def _render_demo_report(db, imports, checks, runs):
    from datetime import datetime
    lines = []
    lines.append("# LQRW 数据质量检查演示报告（run-demo 自动生成）")
    lines.append("")
    lines.append(f"> 生成时间：{datetime.now().isoformat(timespec='seconds')}")
    lines.append("> 数据来源：脚本生成的三组测试 CSV（`data/fixtures/`），**不联网**")
    lines.append("> 数据库：" + db)
    lines.append("> 复现：`python -m quantworkbench.cli run-demo`")
    lines.append("")
    lines.append("## 一、导入概况")
    lines.append("")
    lines.append("| 数据集 | dataset_id | 解析成功 | 新增行 | 重复跳过 | 解析期问题 | sha256(前12) |")
    lines.append("|---|---|---|---|---|---|---|")
    for key in ("normal", "dirty", "extreme"):
        r = imports[key]
        lines.append(f"| demo_{key} | {r['dataset_id']} | {r['parsed_rows']} | "
                     f"{r['inserted']} | {r['skipped_duplicate']} | {r['parse_issues']} | "
                     f"`{r['checksum'][:12]}` |")
    lines.append("")
    lines.append("## 二、质检结果分类（格式错误 / 业务异常 / 待人工确认）")
    lines.append("")
    for key in ("normal", "dirty", "extreme"):
        issues = checks[key]
        fmt = [i for i in issues if i.issue_type in _PARSE_LEVEL]
        biz = [i for i in issues if i.severity in ("error", "warning")
               and i.issue_type not in _PARSE_LEVEL]
        manual = [i for i in issues if i.severity == "pending"]
        lines.append(f"### demo_{key}（格式错误 {len(fmt)} / 业务异常 {len(biz)} / "
                     f"待人工确认 {len(manual)}）")
        lines.append("")
        if fmt:
            lines.append("**格式错误（解析层，定位到文件行）**")
            lines.append("")
            for i in fmt:
                lines.append(f"- [{i.severity}] {i.issue_type} {i.row_ref} :: {i.description}")
            lines.append("")
        if biz:
            lines.append("**业务异常（库内规则）**")
            lines.append("")
            for i in biz:
                sym = getattr(i, "symbol", None)
                td = getattr(i, "trade_date", None)
                loc = " ".join(x for x in (sym, td, i.row_ref) if x)
                lines.append(f"- [{i.severity}] {i.issue_type} {loc} :: {i.description}")
            lines.append("")
        if manual:
            lines.append("**待人工确认（不判错）**")
            lines.append("")
            for i in manual:
                sym = getattr(i, "symbol", None) or ""
                lines.append(f"- [pending] {i.issue_type} {sym} :: {i.description}")
            lines.append("")
        if not (fmt or biz or manual):
            lines.append("无问题。")
            lines.append("")
    lines.append("## 三、回测摘要（数据集 demo_normal，初始资金 100000，"
                 "手续费 0.0005，滑点 0.0005，仓位上限 1）")
    lines.append("")
    lines.append("| 策略 | run_id | result_checksum(前12) | 成交 | 拒绝 | 信号作废 | 期末权益 |")
    lines.append("|---|---|---|---|---|---|---|")
    for strat, res in runs.items():
        sym = "DEMO_A"
        s = res["summary"][sym]
        lines.append(f"| {strat} | `{res['run_id']}` | `{res['checksum'][:12]}` | "
                     f"{s['filled_orders']} | {s['rejected_orders']} | "
                     f"{s['expired_signals']} | {s['final_equity']} |")
    lines.append("")
    lines.append("### 关键指标")
    lines.append("")
    lines.append("| 策略 | 累计收益 | 年化收益 | 年化波动 | 最大回撤 | Sharpe | 基准收益 | 超额收益 |")
    lines.append("|---|---|---|---|---|---|---|---|")
    for strat, res in runs.items():
        m = {x["metric_name"]: x for x in res["metrics"]}

        def cell(name):
            x = m.get(name)
            if x is None:
                return "—"
            if x["metric_status"] != "ok":
                return f"[{x['metric_status']}]"
            try:
                return f"{float(x['metric_value']):.4f}"
            except (TypeError, ValueError):
                return x["metric_value"]
        lines.append(f"| {strat} | {cell('cumulative_return')} | "
                     f"{cell('annualized_return')} | {cell('annualized_volatility')} | "
                     f"{cell('max_drawdown')} | {cell('sharpe_ratio')} | "
                     f"{cell('benchmark_return')} | {cell('excess_return')} |")
    lines.append("")
    lines.append("## 四、追溯链")
    lines.append("")
    lines.append("- 数据集 → 原始文件名 + sha256：`datasets.source_file / checksum`")
    lines.append("- 回测 → 全部参数：`backtest_runs.config_json`；结果摘要：`result_checksum`")
    lines.append("- 订单/净值/指标：`orders_simulated / portfolio_snapshots / metrics`（按 run_id）")
    lines.append("- 指标口径与回测假设：`docs/BACKTEST_ASSUMPTIONS.md`；字段定义：`docs/DATA_DICTIONARY.md`")
    lines.append("")
    lines.append("> ⚠️ 回测为简化模拟（t+1 开盘成交、固定比例成本），不是真实交易系统。")
    lines.append("")
    return "\n".join(lines)


def build_parser():
    p = argparse.ArgumentParser(
        prog="quantworkbench.cli",
        description="本地量化研究与策略验证平台（Gate 1 数据闭环 + Gate 2 回测闭环 "
                    "+ Gate 3 样本外验证）",
    )
    p.add_argument("--db", default=None, help="数据库路径，默认 data/database/quant.db")
    sub = p.add_subparsers(dest="command", required=True)

    s = sub.add_parser("init", help="初始化数据库建表")
    s.set_defaults(func=cmd_init)

    s = sub.add_parser("import-csv", help="导入本地 CSV 行情")
    s.add_argument("file", help="CSV 文件路径")
    s.add_argument("--source", default=None, help="数据来源名称")
    s.add_argument("--reference", default=None, help="来源引用（URL、文件名等）")
    s.add_argument("--name", default=None, help="数据集名称，默认取文件名")
    s.add_argument("--frequency", default="1d", help="数据频率，默认 1d")
    s.add_argument("--adjustment", default="unknown",
                   help="复权口径：unknown / forward / backward")
    s.add_argument("--dry-run", action="store_true", help="只解析不写库")
    s.set_defaults(func=cmd_import_csv)

    s = sub.add_parser("list-datasets", help="列出所有数据集")
    s.set_defaults(func=cmd_list_datasets)

    s = sub.add_parser("check-data", help="对某个数据集跑质量检查")
    s.add_argument("dataset_id", type=int)
    s.add_argument("--threshold", type=float, default=0.35,
                   help="极端价格变化阈值，默认 0.35")
    s.add_argument("--no-persist", action="store_true", help="不写进 quality_issues 表")
    s.add_argument("--verbose", "-v", action="store_true", help="打印明细")
    s.set_defaults(func=cmd_check_data)

    s = sub.add_parser("gen-demo", help="生成三组演示行情 CSV（不联网）")
    s.add_argument("--out-dir", default=None, help="输出目录，默认 data/fixtures")
    s.set_defaults(func=cmd_gen_demo)

    s = sub.add_parser("schema", help="打印各表字段")
    s.set_defaults(func=cmd_schema)

    s = sub.add_parser("run-backtest", help="运行回测（信号 t 日收盘生成，t+1 开盘执行）")
    s.add_argument("strategy", help="策略名：buy_hold / moving_average / momentum")
    s.add_argument("--dataset-id", type=int, required=True, help="数据集 ID（list-datasets 查看）")
    s.add_argument("--params", nargs="*", default=None,
                   help="策略参数，key=value 形式，可多个")
    s.add_argument("--initial-cash", default="100000", help="初始资金，默认 100000")
    s.add_argument("--commission", default="0.0005", help="手续费率（双边），默认 0.0005")
    s.add_argument("--slippage", default="0.0005", help="滑点率（买入抬价/卖出压价），默认 0.0005")
    s.add_argument("--position-limit", default="1", help="最大仓位比例 (0,1]，默认 1")
    s.add_argument("--trading-days", type=int, default=252, help="年化交易日数，默认 252")
    s.set_defaults(func=cmd_run_backtest)

    s = sub.add_parser("show-run", help="查看一次回测的完整记录（订单/净值/指标）")
    s.add_argument("run_id", help="运行 ID（run-backtest 输出）")
    s.set_defaults(func=cmd_show_run)

    s = sub.add_parser("compare-runs", help="对比两次回测的参数与指标"
                                           "（Gate 3 纪律：数据集/切分/成本不一致则拒绝比较）")
    s.add_argument("run_id_a", help="运行 A")
    s.add_argument("run_id_b", help="运行 B")
    s.set_defaults(func=cmd_compare_runs)

    s = sub.add_parser("evaluate",
                       help="Gate 3 评估：按时间顺序切分 train/validate/test，"
                            "跑样本内与样本外回测并对比指标；含前缀因果泄漏检查与"
                            "样本外重复调参提示。参数只按 train 选定，test 不参与选参。")
    s.add_argument("strategy", help="策略名：buy_hold / moving_average / momentum")
    s.add_argument("--dataset-id", type=int, required=True,
                   help="数据集 ID（必填，禁止跨数据集混行情）")
    s.add_argument("--train-ratio", type=float, default=0.7,
                   help="train 段占比，默认 0.7")
    s.add_argument("--validate-ratio", type=float, default=0.15,
                   help="validate 段占比，默认 0.15（0=不留验证段）")
    s.add_argument("--params", nargs="*", default=None,
                   help="策略参数，key=value 形式，可多个")
    s.add_argument("--initial-cash", default="100000", help="初始资金，默认 100000")
    s.add_argument("--commission", default="0.0005", help="手续费率，默认 0.0005")
    s.add_argument("--slippage", default="0.0005", help="滑点率，默认 0.0005")
    s.add_argument("--position-limit", default="1", help="最大仓位比例 (0,1]，默认 1")
    s.add_argument("--trading-days", type=int, default=252, help="年化交易日数，默认 252")
    s.add_argument("--skip-causality", action="store_true",
                   help="跳过前缀因果泄漏检查（不推荐；仅调试用）")
    s.set_defaults(func=cmd_evaluate)

    s = sub.add_parser("run-demo",
                       help="一键演示：建库→导入三组演示CSV→质检报告→跑三策略→出 "
                            "outputs/reports/data_quality_demo.md（不联网）")
    s.set_defaults(func=cmd_run_demo)

    return p


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    config.ensure_dirs()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
