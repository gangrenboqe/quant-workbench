"""P3（Gate 3）+ 任务一三字段键五条规则的测试。

任务一（12-03 用户裁决，覆盖上轮收敛）：
- 唯一键 = (dataset_id, instrument_id, trade_date)
- 同 dataset 重复导入幂等；不同 dataset 同日并存；
  同 dataset 值冲突不静默覆盖；回测必须显式 dataset_id；run 记录 dataset_id+checksum。

任务二（Gate 3）：
- 时间切分不重叠、禁止打乱；
- 样本外区间不参与选参（切分保证 test 段独立）；
- 比较一致性（不同切分/成本拒绝比较）；
- 前缀因果泄漏检查抓到 CheatStrategy；
- 样本外重复调参提示。
"""
import os
import sys
import unittest
from decimal import Decimal

_here = os.path.dirname(os.path.abspath(__file__))
if _here not in sys.path:
    sys.path.insert(0, _here)

from quantworkbench import data_import, database
from quantworkbench.backtest.engine import run_backtest, load_dataset
from quantworkbench.evaluation import comparison, leakage_checks, validation
from quantworkbench.strategies import get_strategy

from test_p1 import TempDbCase
from test_p2 import import_bars, make_trend_rows, make_golden_cross_rows, db_rows
from test_p2_extra import CheatStrategy

D = Decimal


def run(db_path, ds_id, strategy="buy_hold", **kw):
    cls = get_strategy(strategy)
    obj = cls(kw.pop("params", None))
    return run_backtest(
        db_path, ds_id, cls.name, cls.version, obj,
        initial_cash=kw.pop("initial_cash", "100000"),
        commission_rate=kw.pop("commission", "0"),
        slippage_rate=kw.pop("slippage", "0"),
        position_limit=kw.pop("position_limit", "1"),
        trading_days=kw.pop("trading_days", 252),
        params_json=obj.describe()["params"], **kw)


# ── 任务一：三字段唯一键五条规则 ────────────────────────

class TestThreeFieldKeyRules(TempDbCase):

    def test_rule1_same_dataset_reimport_idempotent(self):
        """规则 1：同一 dataset 重复导入 → 幂等，不重复写入。"""
        path = self.write_csv("r1.csv",
            "symbol,trade_date,open,high,low,close,volume\n"
            "A,2025-01-02,10,11,9,10.5,1000\n"
            "A,2025-01-03,10.5,12,10,11.5,1200\n")
        r1 = data_import.import_csv(path, db_path=self.db_path)
        r2 = data_import.import_csv(path, db_path=self.db_path)
        self.assertEqual(r1["dataset_id"], r2["dataset_id"])
        self.assertEqual(r2["inserted"], 0)
        self.assertEqual(r2["skipped_duplicate"], 2)
        self.assertEqual(r2["conflicts"], 0)
        self.assertEqual(len(db_rows(self.db_path, "SELECT 1 FROM daily_bars")), 2)

    def test_rule2_different_datasets_same_day_coexist(self):
        """规则 2：不同 dataset 的同日行情允许并存（三字段键核心目的）。"""
        mod = data_import
        p1 = self.write_csv("src_x.csv",
            "symbol,trade_date,open,high,low,close,volume\n"
            "A,2025-01-02,10,11,9,10.5,1000\n")
        p2 = self.write_csv("src_y.csv",
            "symbol,trade_date,open,high,low,close,volume\n"
            "A,2025-01-02,10,11,9,11.0,1200\n")  # 同日不同值、不同文件
        r1 = mod.import_csv(p1, db_path=self.db_path)
        r2 = mod.import_csv(p2, db_path=self.db_path)
        self.assertNotEqual(r1["dataset_id"], r2["dataset_id"])
        self.assertEqual(r2["inserted"], 1)   # 不被挡，正常写入
        self.assertEqual(r2["conflicts"], 0)  # 跨 dataset 不算冲突
        bars = db_rows(self.db_path,
                       "SELECT close, dataset_id FROM daily_bars"
                       " WHERE trade_date='2025-01-02' ORDER BY dataset_id")
        self.assertEqual(len(bars), 2, "两个数据集的同日行情必须并存")
        self.assertEqual(sorted(b["close"] for b in bars), ["10.5", "11.0"])

    def test_rule3_same_dataset_conflict_not_overwritten(self):
        """规则 3：同 dataset + 同标的 + 同日期值冲突 → 保留既有行、记冲突、报数。"""
        mod = data_import
        # 同一文件内同 (symbol, date) 两行不同值 → 同 dataset 冲突
        path = self.write_csv("r3.csv",
            "symbol,trade_date,open,high,low,close,volume\n"
            "A,2025-01-02,10,11,9,10.5,1000\n"
            "A,2025-01-02,10,11,9,99.9,2000\n")
        r = mod.import_csv(path, db_path=self.db_path)
        self.assertEqual(r["inserted"], 1)
        self.assertEqual(r["conflicts"], 1, "值冲突必须计数上报")
        self.assertEqual(r["skipped_duplicate"], 0)
        # 保留的是既有行（10.5），不是新值（99.9）——不静默覆盖
        bars = db_rows(self.db_path, "SELECT close FROM daily_bars")
        self.assertEqual([b["close"] for b in bars], ["10.5"])
        # 冲突写入 quality_issues，带行定位
        qi = db_rows(self.db_path,
                     "SELECT issue_type, severity, symbol, trade_date, row_ref"
                     " FROM quality_issues WHERE issue_type='import_value_conflict'")
        self.assertEqual(len(qi), 1)
        self.assertEqual(qi[0]["severity"], "error")
        self.assertEqual(qi[0]["symbol"], "A")
        self.assertEqual(qi[0]["trade_date"], "2025-01-02")
        self.assertEqual(qi[0]["row_ref"], "line:3")

    def test_rule4_backtest_requires_dataset_id(self):
        """规则 4：回测必须显式 dataset_id，缺失报错。"""
        rows = make_trend_rows(10)
        ds = import_bars(self.db_path, "AAA", rows)
        cls = get_strategy("buy_hold")
        with self.assertRaises(ValueError):
            run_backtest(self.db_path, None, cls.name, cls.version, cls())
        # 正常指定则通过
        res = run(self.db_path, ds, "buy_hold")
        self.assertEqual(res["config"]["dataset_id"], ds)

    def test_rule4b_no_cross_dataset_mixing(self):
        """规则 4 延伸：run 只读指定 dataset 的行，绝不混入其他 dataset 行情。"""
        mod = data_import
        p1 = self.write_csv("mix_a.csv",
            "symbol,trade_date,open,high,low,close,volume\n"
            "A,2025-01-02,10,11,9,10.5,1000\n"
            "A,2025-01-03,10.5,12,10,11.5,1200\n"
            "A,2025-01-06,11.5,12,11,11.8,1100\n")
        p2 = self.write_csv("mix_b.csv",
            "symbol,trade_date,open,high,low,close,volume\n"
            "A,2025-01-02,10,11,9,50.0,1000\n"   # 同日不同价（dataset 2 独有）
            "A,2025-01-07,50,51,49,50.5,1000\n")  # dataset 1 没有的日期
        r1 = mod.import_csv(p1, db_path=self.db_path)
        r2 = mod.import_csv(p2, db_path=self.db_path)
        res = run(self.db_path, r1["dataset_id"], "buy_hold")
        snaps = db_rows(self.db_path,
                        "SELECT trade_date, total_equity FROM portfolio_snapshots"
                        " WHERE run_id=? ORDER BY trade_date", (res["run_id"],))
        dates = [s["trade_date"] for s in snaps]
        self.assertEqual(dates, ["2025-01-02", "2025-01-03", "2025-01-06"],
                         "快照日期只能来自指定 dataset，不得混入 dataset 2 的日期")
        # dataset 1 的 close=10.5 生效（若混入 dataset 2 的 50.0 会露馅）
        data1 = load_dataset(self.db_path, r1["dataset_id"])
        self.assertEqual(data1["A"][0][2], D("10.5"))

    def test_rule5_run_records_dataset_id_and_checksum(self):
        """规则 5：实验记录保存 dataset_id 和数据 checksum。"""
        rows = make_trend_rows(10)
        ds = import_bars(self.db_path, "AAA", rows)
        res = run(self.db_path, ds, "buy_hold")
        row = db_rows(self.db_path, "SELECT dataset_id, config_json FROM backtest_runs"
                                    " WHERE run_id=?", (res["run_id"],))[0]
        self.assertEqual(row["dataset_id"], ds)
        import json
        cfg = json.loads(row["config_json"])
        self.assertEqual(cfg["dataset_id"], ds)
        self.assertEqual(len(cfg["dataset_checksum"]), 64)
        # 与 datasets 表一致
        ds_row = db_rows(self.db_path, "SELECT checksum FROM datasets WHERE id=?", (ds,))[0]
        self.assertEqual(cfg["dataset_checksum"], ds_row["checksum"])


# ── 任务二：时间切分 ────────────────────────────────────

class TestTimeSplit(unittest.TestCase):

    DATES = ["2026-01-%02d" % d for d in range(1, 29)]  # 28 个连续日

    def test_split_ordered_no_overlap(self):
        s = validation.make_split(self.DATES, 0.7, 0.15)
        self.assertLess(s["train_end"], s["validate_start"])
        self.assertLess(s["validate_end"], s["test_start"])
        self.assertEqual(s["train_start"], self.DATES[0])
        self.assertEqual(s["test_end"], self.DATES[-1])
        # 三段无交集
        tr = set(validation.split_dates(self.DATES, s, "train"))
        va = set(validation.split_dates(self.DATES, s, "validate"))
        te = set(validation.split_dates(self.DATES, s, "test"))
        self.assertFalse(tr & va)
        self.assertFalse(va & te)
        self.assertFalse(tr & te)
        self.assertEqual(tr | va | te, set(self.DATES))

    def test_unsorted_dates_rejected(self):
        """禁止打乱时间序列：乱序输入直接报错。"""
        bad = ["2026-01-03", "2026-01-01", "2026-01-02"]
        with self.assertRaises(ValueError):
            validation.make_split(bad)

    def test_duplicate_dates_rejected(self):
        bad = ["2026-01-01", "2026-01-01", "2026-01-02"]
        with self.assertRaises(ValueError):
            validation.make_split(bad)

    def test_insufficient_sample_rejected(self):
        with self.assertRaises(ValueError):
            validation.make_split(["2026-01-01", "2026-01-02"], 0.7, 0.15)

    def test_boundaries_parameterized(self):
        s1 = validation.make_split(self.DATES, 0.5, 0.2)
        s2 = validation.make_split(self.DATES, 0.8, 0.1)
        self.assertNotEqual(s1["train_end"], s2["train_end"])
        self.assertNotEqual(s1["test_start"], s2["test_start"])

    def test_bad_ratios_rejected(self):
        with self.assertRaises(ValueError):
            validation.make_split(self.DATES, 0.9, 0.2)   # 和 ≥ 1
        with self.assertRaises(ValueError):
            validation.make_split(self.DATES, 0.0, 0.2)   # train 为空


# ── 任务二：样本外纪律与比较一致性 ──────────────────────

class TestOOSDiscipline(TempDbCase):

    def setUp(self):
        super().setUp()
        self.rows = make_golden_cross_rows()  # 60 个交易日
        self.ds = import_bars(self.db_path, "AAA", self.rows)
        self.dates = [r[0] for r in self.rows]
        self.split = validation.make_split(self.dates, 0.7, 0.15)

    def test_oos_run_confined_to_test_range(self):
        """样本外 run 的快照日期全部落在 test 区间——test 段独立、不重叠。"""
        res = run(self.db_path, self.ds, "moving_average",
                  params={"short_window": 3, "long_window": 10},
                  start_date=self.split["test_start"],
                  end_date=self.split["test_end"])
        snaps = db_rows(self.db_path,
                        "SELECT trade_date FROM portfolio_snapshots WHERE run_id=?",
                        (res["run_id"],))
        for s in snaps:
            self.assertGreaterEqual(s["trade_date"], self.split["test_start"])
            self.assertLessEqual(s["trade_date"], self.split["test_end"])
        # 切分记录落库：config 带区间
        self.assertEqual(res["config"]["range_start"], self.split["test_start"])
        self.assertEqual(res["config"]["range_end"], self.split["test_end"])

    def test_compare_rejects_different_split(self):
        """不同切分区间 → 拒绝比较。"""
        r1 = run(self.db_path, self.ds, "buy_hold",
                 start_date=self.split["train_start"], end_date=self.split["train_end"])
        r2 = run(self.db_path, self.ds, "buy_hold",
                 start_date=self.split["test_start"], end_date=self.split["test_end"])
        with database.session(self.db_path) as conn:
            with self.assertRaises(ValueError) as ctx:
                comparison.assert_comparable(conn, r1["run_id"], r2["run_id"])
        self.assertIn("区间", str(ctx.exception))

    def test_compare_rejects_different_cost(self):
        """不同成本假设 → 拒绝比较。"""
        r1 = run(self.db_path, self.ds, "buy_hold", commission="0")
        r2 = run(self.db_path, self.ds, "buy_hold", commission="0.001")
        with database.session(self.db_path) as conn:
            with self.assertRaises(ValueError) as ctx:
                comparison.assert_comparable(conn, r1["run_id"], r2["run_id"])
        self.assertIn("commission_rate", str(ctx.exception))

    def test_compare_rejects_different_dataset(self):
        """不同 dataset → 拒绝比较。"""
        mod = data_import
        p2 = self.write_csv("other.csv",
            "symbol,trade_date,open,high,low,close,volume\n"
            "AAA,2026-01-05,100,101,99,101,1000\n"
            "AAA,2026-01-06,101,102,100,102,1000\n"
            "AAA,2026-01-07,102,103,101,103,1000\n"
            "AAA,2026-01-08,103,104,102,104,1000\n")
        r_other = mod.import_csv(p2, db_path=self.db_path)
        r1 = run(self.db_path, self.ds, "buy_hold")
        r2 = run(self.db_path, r_other["dataset_id"], "buy_hold")
        with database.session(self.db_path) as conn:
            with self.assertRaises(ValueError) as ctx:
                comparison.assert_comparable(conn, r1["run_id"], r2["run_id"])
        self.assertIn("dataset_id", str(ctx.exception))

    def test_compare_allows_same_setup_different_strategy(self):
        """同数据集 + 同切分 + 同成本、不同策略 → 允许比较。"""
        kw = dict(start_date=self.split["test_start"], end_date=self.split["test_end"])
        r1 = run(self.db_path, self.ds, "buy_hold", **kw)
        r2 = run(self.db_path, self.ds, "momentum",
                 params={"window": 5, "threshold": "0.02"}, **kw)
        with database.session(self.db_path) as conn:
            pa, pb = comparison.assert_comparable(conn, r1["run_id"], r2["run_id"])
        self.assertEqual(pa["strategy_name"], "buy_hold")
        self.assertEqual(pb["strategy_name"], "momentum")

    def test_oos_reuse_warning_on_param_changes(self):
        """同一 test 区间上多组参数重复跑 → 样本外重复使用必须提示。"""
        kw = dict(start_date=self.split["test_start"], end_date=self.split["test_end"])
        run(self.db_path, self.ds, "moving_average",
            params={"short_window": 3, "long_window": 10}, **kw)
        run(self.db_path, self.ds, "moving_average",
            params={"short_window": 5, "long_window": 20}, **kw)
        with database.session(self.db_path) as conn:
            rep = comparison.oos_reuse_report(conn, self.ds, "moving_average",
                                              self.split["test_start"],
                                              self.split["test_end"])
        self.assertEqual(rep["distinct_param_sets"], 2)
        self.assertTrue(rep["warning"])
        self.assertIn("样本外重复使用", rep["warning"])

    def test_oos_no_warning_single_param_set(self):
        """同参数重跑（幂等验证）不算调参，不误报。"""
        kw = dict(start_date=self.split["test_start"], end_date=self.split["test_end"])
        run(self.db_path, self.ds, "moving_average",
            params={"short_window": 3, "long_window": 10}, **kw)
        run(self.db_path, self.ds, "moving_average",
            params={"short_window": 3, "long_window": 10}, **kw)
        with database.session(self.db_path) as conn:
            rep = comparison.oos_reuse_report(conn, self.ds, "moving_average",
                                              self.split["test_start"],
                                              self.split["test_end"])
        self.assertEqual(rep["distinct_param_sets"], 1)
        self.assertNotIn("样本外重复使用", rep["warning"] or "")


# ── 任务二：泄漏检查（evaluation 复用版） ───────────────

class TestLeakageChecks(unittest.TestCase):

    def setUp(self):
        self.rows = make_golden_cross_rows()
        self.dates = [r[0] for r in self.rows]
        self.closes = [D(r[2]) for r in self.rows]

    def test_honest_strategies_pass(self):
        for name, params in (("buy_hold", None),
                             ("moving_average", {"short_window": 3, "long_window": 10}),
                             ("momentum", {"window": 5, "threshold": "0.02"})):
            cls = get_strategy(name)
            res = leakage_checks.check_strategy_causality(cls, params,
                                                          self.dates, self.closes)
            self.assertTrue(res["passed"], msg=name)
            self.assertIn("边界", res["boundary"])

    def test_cheat_strategy_caught(self):
        res = leakage_checks.check_strategy_causality(CheatStrategy, None,
                                                      self.dates, self.closes)
        self.assertFalse(res["passed"], "前缀因果断言必须拦住用未来数据的坏策略")
        self.assertIsNotNone(res["first_divergence_prefix"])

    def test_boundary_disclosed(self):
        """检查能力边界必须随结果输出（规范 9.3：不得声称能发现所有泄漏）。"""
        res = leakage_checks.check_strategy_causality(
            get_strategy("buy_hold"), None, self.dates, self.closes)
        self.assertIn("只覆盖", res["boundary"])


if __name__ == "__main__":
    unittest.main()
