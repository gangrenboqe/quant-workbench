"""P2 补充测试（本轮交付新增项）。

覆盖：
- 数据库：session 生命周期（提交/回滚/关闭）、旧库迁移（唯一键重建 + source_file 补列）
- 导入：source_file 追溯、重导入 row_count 不归零
- 质检：日期乱序（真实检测）、复权口径混用（unknown 待确认 / 数据集内混用 / 跨数据集口径不一致）
- 回测：MA 策略成本三档单调（0 / 0.001 / 0.005）
- 防泄漏：故意「用未来数据」的坏策略样例，证明「信号只能用 t 及之前数据」断言能拦住
"""
import os
import sys
import sqlite3
import unittest
from decimal import Decimal

# 让 discover 与直接运行都能找到兄弟模块
_here = os.path.dirname(os.path.abspath(__file__))
if _here not in sys.path:
    sys.path.insert(0, _here)

from quantworkbench import data_import, data_quality, database
from quantworkbench.backtest.engine import run_backtest
from quantworkbench.strategies import get_strategy
from quantworkbench.strategies.base import Signal, StrategyBase

from test_p1 import TempDbCase
from test_p2 import import_bars, make_trend_rows, make_golden_cross_rows, db_rows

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


# ── session 生命周期 ────────────────────────────────────

class TestSessionLifecycle(TempDbCase):

    def test_session_commits_on_success(self):
        with database.session(self.db_path) as conn:
            conn.execute("INSERT INTO instruments(symbol, created_at) VALUES('S1','t')")
        rows = db_rows(self.db_path, "SELECT symbol FROM instruments WHERE symbol='S1'")
        self.assertEqual(len(rows), 1)

    def test_session_rolls_back_on_exception(self):
        with self.assertRaises(RuntimeError):
            with database.session(self.db_path) as conn:
                conn.execute("INSERT INTO instruments(symbol, created_at) VALUES('S2','t')")
                raise RuntimeError("boom")
        rows = db_rows(self.db_path, "SELECT symbol FROM instruments WHERE symbol='S2'")
        self.assertEqual(rows, [], "异常时必须回滚，不得留下半截数据")

    def test_session_closes_connection(self):
        with database.session(self.db_path) as conn:
            pass
        # session 结束后连接必须已关闭：再 execute 应抛 ProgrammingError
        with self.assertRaises(sqlite3.ProgrammingError):
            conn.execute("SELECT 1")

    def test_session_reusable_after_rollback(self):
        # 回滚后连接已关闭，后续 session 必须能正常写入（无泄漏锁）
        with self.assertRaises(RuntimeError):
            with database.session(self.db_path) as conn:
                conn.execute("INSERT INTO instruments(symbol, created_at) VALUES('S3','t')")
                raise RuntimeError("boom")
        with database.session(self.db_path) as conn:
            conn.execute("INSERT INTO instruments(symbol, created_at) VALUES('S4','t')")
        self.assertEqual(
            len(db_rows(self.db_path, "SELECT 1 FROM instruments WHERE symbol='S4'")), 1)


# ── 旧库迁移 ────────────────────────────────────────────

class TestMigration(TempDbCase):

    # 上轮误收敛的两字段旧键（现网 quant.db 实际状态）
    OLD_DDL_2FIELD = """
    CREATE TABLE daily_bars_old (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        instrument_id INTEGER NOT NULL REFERENCES instruments(id),
        trade_date TEXT NOT NULL,
        open TEXT NOT NULL, high TEXT NOT NULL, low TEXT NOT NULL,
        close TEXT NOT NULL, volume TEXT NOT NULL,
        adjusted_close TEXT,
        dataset_id INTEGER NOT NULL REFERENCES datasets(id),
        UNIQUE (instrument_id, trade_date)
    );
    """
    # 更早的三字段旧顺序键
    OLD_DDL_3FIELD_OLDORDER = """
    CREATE TABLE daily_bars_old (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        instrument_id INTEGER NOT NULL REFERENCES instruments(id),
        trade_date TEXT NOT NULL,
        open TEXT NOT NULL, high TEXT NOT NULL, low TEXT NOT NULL,
        close TEXT NOT NULL, volume TEXT NOT NULL,
        adjusted_close TEXT,
        dataset_id INTEGER NOT NULL REFERENCES datasets(id),
        UNIQUE (instrument_id, trade_date, dataset_id)
    );
    """

    def _make_old_db(self, ddl):
        with database.session(self.db_path) as conn:
            conn.execute("DROP TABLE daily_bars")
            conn.execute(ddl.replace("daily_bars_old", "daily_bars"))
            conn.execute("ALTER TABLE datasets DROP COLUMN source_file")
            conn.execute("INSERT INTO instruments(symbol, created_at) VALUES('M','t')")
            conn.execute("INSERT INTO datasets(dataset_name, source_name, imported_at)"
                         " VALUES('d1','s','t')")
            conn.execute("INSERT INTO datasets(dataset_name, source_name, imported_at)"
                         " VALUES('d2','s','t')")
            sql = ("INSERT INTO daily_bars(instrument_id, trade_date, open, high, low,"
                   " close, volume, dataset_id) VALUES(?,?,?,?,?,?,?,?)")
            conn.execute(sql, (1, "2025-01-02", "1", "2", "0.5", "1.5", "10", 1))
            try:
                # 两字段旧键下这条会撞约束——正好验证旧键语义存在
                conn.execute(sql, (1, "2025-01-02", "1", "2", "0.5", "1.6", "11", 2))
                cross_ok = True
            except sqlite3.IntegrityError:
                cross_ok = False
            return cross_ok

    def test_two_field_key_migrated_to_three_field(self):
        # 两字段旧键：跨 dataset 同日不能并存（旧语义确认）
        cross_ok = self._make_old_db(self.OLD_DDL_2FIELD)
        self.assertFalse(cross_ok, "旧两字段键下同 (iid,date) 跨数据集应被挡")

        result = database.init_db(self.db_path)  # 触发迁移
        self.assertTrue(result["migrated"])
        self.assertEqual(result["schema_version"], 2)

        # 迁移后三字段键：跨 dataset 同日允许并存（用户裁决核心语义）
        with database.session(self.db_path) as conn:
            conn.execute("INSERT INTO daily_bars(instrument_id, trade_date, open, high,"
                         " low, close, volume, dataset_id) VALUES(1,'2025-01-02','1','2',"
                         "'0.5','1.6','11',2)")
        bars = db_rows(self.db_path, "SELECT close, dataset_id FROM daily_bars"
                                   " WHERE trade_date='2025-01-02' ORDER BY dataset_id")
        self.assertEqual(len(bars), 2, "不同 dataset 同日必须并存")
        self.assertEqual(bars[0]["close"], "1.5")  # 原行保留不丢

        # 同 dataset 同键仍唯一
        with self.assertRaises(sqlite3.IntegrityError):
            with database.session(self.db_path) as conn:
                conn.execute("INSERT INTO daily_bars(instrument_id, trade_date, open, high,"
                             " low, close, volume, dataset_id) VALUES(1,'2025-01-02','1','2',"
                             "'0.5','1.7','12',1)")

        # 迁移前已备份
        from datetime import date as _date
        bak = self.db_path + ".bak-" + _date.today().strftime("%Y%m%d")
        self.assertTrue(os.path.exists(bak), "迁移前必须备份 quant.db")

        # source_file 列补回
        cols = [r[1] for r in db_rows(self.db_path, "PRAGMA table_info(datasets)")]
        self.assertIn("source_file", cols)

    def test_old_order_three_field_normalized(self):
        # 三字段旧顺序键 → 规范顺序，行数不丢
        cross_ok = self._make_old_db(self.OLD_DDL_3FIELD_OLDORDER)
        self.assertTrue(cross_ok, "三字段旧顺序键下跨数据集同日本就可并存")
        result = database.init_db(self.db_path)
        self.assertTrue(result["migrated"])
        bars = db_rows(self.db_path, "SELECT dataset_id, close FROM daily_bars ORDER BY dataset_id")
        self.assertEqual([b["close"] for b in bars], ["1.5", "1.6"])
        # 已是规范键后再 init 不重复迁移、不重复备份
        r2 = database.init_db(self.db_path)
        self.assertFalse(r2["migrated"])
        self.assertIsNone(r2["backup_file"])



# ── 导入追溯 ────────────────────────────────────────────

class TestImportTraceability(TempDbCase):

    GOOD = ("symbol,trade_date,open,high,low,close,volume\n"
            "AAA,2025-01-02,10,11,9,10.5,1000\n"
            "AAA,2025-01-03,10.5,12,10,11.5,1200\n")

    def test_source_file_recorded(self):
        path = self.write_csv("trace_me.csv", self.GOOD)
        r = data_import.import_csv(path, db_path=self.db_path)
        self.assertEqual(r["source_file"], "trace_me.csv")
        rows = db_rows(self.db_path,
                       "SELECT source_file, checksum FROM datasets WHERE id=?",
                       (r["dataset_id"],))
        self.assertEqual(rows[0]["source_file"], "trace_me.csv")
        self.assertEqual(len(rows[0]["checksum"]), 64)

    def test_reimport_row_count_not_zeroed(self):
        """旧 bug：重导入后 datasets.row_count 被写成 0。"""
        path = self.write_csv("good.csv", self.GOOD)
        r1 = data_import.import_csv(path, db_path=self.db_path)
        r2 = data_import.import_csv(path, db_path=self.db_path)
        self.assertEqual(r2["inserted"], 0)
        self.assertEqual(r2["skipped_duplicate"], 2)
        rows = db_rows(self.db_path, "SELECT row_count FROM datasets WHERE id=?",
                       (r1["dataset_id"],))
        self.assertEqual(rows[0]["row_count"], 2)


# ── 质检补充 ────────────────────────────────────────────

class TestQualityExtra(TempDbCase):

    def _import(self, content, name="t.csv", **kw):
        path = self.write_csv(name, content)
        return data_import.import_csv(path, db_path=self.db_path, **kw)

    def test_out_of_order_detected(self):
        """文件行序乱序（后一行的日期比前一行早）必须被规则 2 抓到。"""
        r = self._import(
            "symbol,trade_date,open,high,low,close,volume\n"
            "A,2025-01-06,10,11,9,10.5,1000\n"
            "A,2025-01-03,10,11,9,10.5,1000\n"
            "A,2025-01-02,10,11,9,10.5,1000\n")
        issues = data_quality.check_dataset(r["dataset_id"], db_path=self.db_path,
                                            persist=False)
        ooo = [i for i in issues if i.issue_type == data_quality.OUT_OF_ORDER]
        self.assertTrue(ooo, "乱序必须被检出")
        self.assertEqual(ooo[0].severity, data_quality.SEVERITY_WARNING)

    def test_adjustment_unknown_is_pending(self):
        r = self._import(
            "symbol,trade_date,open,high,low,close,volume\n"
            "A,2025-01-02,10,11,9,10.5,1000\n")
        issues = data_quality.check_dataset(r["dataset_id"], db_path=self.db_path,
                                            persist=False)
        pend = [i for i in issues if i.issue_type == data_quality.ADJUSTMENT_MIXED]
        self.assertEqual(len(pend), 1)
        self.assertEqual(pend[0].severity, data_quality.SEVERITY_PENDING)

    def test_adjustment_mixed_within_dataset(self):
        """同一数据集里 adjusted_close 有的行有值有的没有 → error。"""
        r = self._import(
            "symbol,trade_date,open,high,low,close,volume,adj_close\n"
            "A,2025-01-02,10,11,9,10.5,1000,10.4\n"
            "A,2025-01-03,10.5,12,10,11.5,1200,\n")
        issues = data_quality.check_dataset(r["dataset_id"], db_path=self.db_path,
                                            persist=False)
        mixed = [i for i in issues
                 if i.issue_type == data_quality.ADJUSTMENT_MIXED
                 and i.severity == data_quality.SEVERITY_ERROR]
        self.assertTrue(mixed, "数据集内复权列半截有值半截没有必须报 error")

    def test_adjustment_basis_conflict_across_datasets(self):
        """同一 symbol 出现在两个不同 adjustment_basis 的数据集 → warning。"""
        self._import(
            "symbol,trade_date,open,high,low,close,volume\n"
            "A,2025-01-02,10,11,9,10.5,1000\n",
            name="f.csv", adjustment_basis="forward")
        r2 = self._import(
            "symbol,trade_date,open,high,low,close,volume\n"
            "A,2025-02-03,10,11,9,10.5,1000\n",
            name="g.csv", adjustment_basis="backward")
        issues = data_quality.check_dataset(r2["dataset_id"], db_path=self.db_path,
                                            persist=False)
        warn = [i for i in issues
                if i.issue_type == data_quality.ADJUSTMENT_MIXED
                and i.severity == data_quality.SEVERITY_WARNING]
        self.assertTrue(warn, "跨数据集复权口径不一致必须标 warning")


# ── MA 策略成本三档单调（验收 4） ──────────────────────

class TestCostMonotonicityMA(TempDbCase):

    def _final_equity(self, commission):
        rows = make_golden_cross_rows()
        ds = import_bars(self.db_path, "AAA", rows)
        result = run(self.db_path, ds, "moving_average",
                     params={"short_window": 3, "long_window": 10},
                     commission=str(commission), slippage="0")
        snap = db_rows(self.db_path,
                       "SELECT total_equity FROM portfolio_snapshots WHERE run_id=? "
                       "ORDER BY trade_date DESC LIMIT 1", (result["run_id"],))
        return D(snap[0]["total_equity"])

    def test_three_tier_commission_monotonic(self):
        e0 = self._final_equity("0")
        e1 = self._final_equity("0.001")
        e2 = self._final_equity("0.005")
        self.assertGreaterEqual(e0, e1, msg=f"0 vs 0.001: {e0} < {e1}")
        self.assertGreaterEqual(e1, e2, msg=f"0.001 vs 0.005: {e1} < {e2}")

    def test_slippage_three_tier_monotonic(self):
        rows = make_golden_cross_rows()
        ds = import_bars(self.db_path, "AAA", rows)

        def eq(sl):
            result = run(self.db_path, ds, "moving_average",
                         params={"short_window": 3, "long_window": 10},
                         commission="0", slippage=str(sl))
            snap = db_rows(self.db_path,
                           "SELECT total_equity FROM portfolio_snapshots WHERE run_id=? "
                           "ORDER BY trade_date DESC LIMIT 1", (result["run_id"],))
            return D(snap[0]["total_equity"])
        e0, e1, e2 = eq("0"), eq("0.001"), eq("0.005")
        self.assertGreaterEqual(e0, e1)
        self.assertGreaterEqual(e1, e2)


# ── 坏策略样例：故意用未来数据 ──────────────────────────

class CheatStrategy(StrategyBase):
    """故意造错的策略：t 日信号用了 t+1 日收盘价（未来函数）。

    仅用于测试「信号只能用 t 及之前数据」的断言能否拦住，不进策略注册表。
    """
    name = "cheat_lookahead"
    version = "0-test"
    param_defs = {}

    def generate_signals(self, dates, closes):
        sigs = []
        for i in range(len(dates) - 1):
            if closes[i + 1] > closes[i]:      # ← 偷看了明天的收盘价
                sigs.append(Signal(dates[i], "buy", "作弊：预知明天上涨"))
            elif closes[i + 1] < closes[i]:
                sigs.append(Signal(dates[i], "sell", "作弊：预知明天下跌"))
        return sigs


def first_causality_divergence(cls, params, dates, closes):
    """「信号只能用 t 及之前数据」断言：

    对每个前缀 dates[:i]，诚实策略在截断数据上产出的信号，必须与全量数据上
    信号在该前缀内的子集完全一致。若某个策略用了未来数据，截断后信号会变——
    返回第一个出现分歧的前缀长度；全部一致返回 None。
    """
    full = cls(params).generate_signals(dates, closes)
    full_keys = [(s.date, s.action) for s in full]
    for i in range(1, len(dates) + 1):
        sub = cls(params).generate_signals(dates[:i], closes[:i])
        sub_keys = [(s.date, s.action) for s in sub]
        allowed = set(dates[:i])
        expect = [k for k in full_keys if k[0] in allowed]
        if sub_keys != expect:
            return i
    return None


class TestLookaheadDetection(TempDbCase):

    def test_honest_strategies_pass_causality_check(self):
        rows = make_golden_cross_rows()
        dates = [r[0] for r in rows]
        closes = [D(r[2]) for r in rows]
        self.assertIsNone(first_causality_divergence(get_strategy("buy_hold"), None, dates, closes))
        self.assertIsNone(first_causality_divergence(
            get_strategy("moving_average"), {"short_window": 3, "long_window": 10}, dates, closes))
        self.assertIsNone(first_causality_divergence(
            get_strategy("momentum"), {"window": 5, "threshold": "0.02"}, dates, closes))

    def test_cheat_strategy_caught(self):
        rows = make_golden_cross_rows()
        dates = [r[0] for r in rows]
        closes = [D(r[2]) for r in rows]
        divergence = first_causality_divergence(CheatStrategy, None, dates, closes)
        self.assertIsNotNone(divergence, "断言必须能拦住用未来数据的坏策略")

    def test_engine_still_executes_cheat_at_next_open(self):
        """即使策略作弊，引擎也只在 t+1 开盘成交——参考价必须是成交日开盘价，
        不是信号日收盘价，也不是成交日收盘价（未来数据拿不到）。"""
        rows = make_trend_rows(15)  # (date, open, close)，close=open+1
        ds = import_bars(self.db_path, "AAA", rows)
        cls = CheatStrategy
        obj = cls()
        result = run_backtest(self.db_path, ds, cls.name, cls.version, obj,
                              commission_rate="0", slippage_rate="0")
        open_by_date = {r[0]: D(r[1]) for r in rows}
        close_by_date = {r[0]: D(r[2]) for r in rows}
        orders = db_rows(self.db_path,
                         "SELECT * FROM orders_simulated WHERE run_id=?", (result["run_id"],))
        filled = [o for o in orders if o["status"] == "filled"]
        self.assertTrue(filled)
        for o in filled:
            self.assertEqual(D(o["reference_price"]), open_by_date[o["trade_date"]],
                             "成交价必须是 t+1 开盘价")
            # 若引擎错误地用了未来数据（成交日收盘价定价），这里会不相等
            self.assertNotEqual(D(o["reference_price"]), close_by_date[o["trade_date"]])


if __name__ == "__main__":
    unittest.main()
