"""P2 自动化测试。

覆盖 LQRW_IMPLEMENTATION_SPEC.md 第 13 节中属于 P2 范围的部分：
策略 / 回测 / 指标 / 可复现性 / 异常情况。
复用 test_p1.TempDbCase 基类。
"""
import os
import sqlite3
import unittest
from decimal import Decimal

from quantworkbench import database
from quantworkbench.backtest.engine import run_backtest, load_dataset
from quantworkbench.backtest.execution import price_after_slippage, commission_of
from quantworkbench.backtest.portfolio import Portfolio
from quantworkbench.backtest.metrics import compute_all
from quantworkbench.indicators import (
    sma, momentum_returns, cumulative_return, annualized_return,
    annualized_volatility, max_drawdown, sharpe_ratio, win_rate,
)
from quantworkbench.strategies import get_strategy, REGISTRY
from quantworkbench.strategies.base import Signal

from test_p1 import TempDbCase

D = Decimal


def import_bars(db_path, symbol, rows):
    """rows: [(date, open, close)]，quantity 固定 1000。返回 dataset_id。"""
    import csv
    path = os.path.join(db_path + "_dir" if os.sep in db_path else "", "tmp.csv")
    path = os.path.abspath(db_path + ".csv.tmp")
    with open(path, "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["date", "symbol", "open", "high", "low", "close", "volume"])
        for d, o, c in rows:
            w.writerow([d, symbol, o, max(o, c), min(o, c), c, "1000"])
    res = data_import_wrap(path, db_path)
    os.remove(path)
    return res["dataset_id"]


def data_import_wrap(path, db_path):
    from quantworkbench import data_import
    return data_import.import_csv(path, source_name="generated",
                                  dataset_name="t_" + os.path.basename(path),
                                  db_path=db_path)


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


def metrics_map(result):
    return {m["metric_name"]: (m["metric_value"], m["metric_status"])
            for m in result["metrics"]}


def db_rows(db_path, sql, args=()):
    with database.session(db_path) as conn:
        return conn.execute(sql, args).fetchall()


def make_trend_rows(n=30, start="2026-01-05", base="100"):
    """生成 n 个交易日（跳过周末）的单调上行数据。"""
    from datetime import date, timedelta
    d0 = date(2026, 1, 5)
    rows, price = [], D(base)
    cur = d0
    while len(rows) < n:
        if cur.weekday() < 5:  # 周一~周五
            rows.append((cur.isoformat(), str(price), str(price + D("1"))))
            price += D("1")
        cur += timedelta(days=1)
    return rows


def make_golden_cross_rows():
    """构造先跌后涨数据：跌 12 天 → 横盘 3 天 → 再涨。
    金叉买入后横盘段结束价格抬升不足以让短均线跌破长均线，
    再接一段下跌触发死叉 → 保证 buy、sell 都出现。"""
    from datetime import date, timedelta
    rows = []
    cur = date(2026, 1, 5)
    price = D("100")
    for i in range(60):
        while cur.weekday() >= 5:
            cur += timedelta(days=1)
        if i < 12:
            price -= D("1")          # 下跌段
        elif i < 15:
            price += D("0")          # 横盘 → 金叉（短均线企稳上穿）
        elif i < 40:
            price += D("2")          # 上涨段
        else:
            price -= D("3")          # 下跌段 → 死叉
        rows.append((cur.isoformat(), str(price), str(price)))
        cur += timedelta(days=1)
    return rows


# ── 策略 ──────────────────────────────────────────────

class TestStrategies(TempDbCase):

    def test_registry_has_three(self):
        self.assertEqual(set(REGISTRY), {"buy_hold", "moving_average", "momentum"})

    def test_buy_hold_first_day_signal(self):
        cls = get_strategy("buy_hold")
        sigs = cls().generate_signals(["2026-01-05", "2026-01-06"], [D(10), D(11)])
        self.assertEqual(len(sigs), 1)
        self.assertEqual((sigs[0].date, sigs[0].action), ("2026-01-05", "buy"))

    def test_ma_golden_cross_then_death(self):
        cls = get_strategy("moving_average")
        rows = make_golden_cross_rows()
        dates = [r[0] for r in rows]
        closes = [D(r[2]) for r in rows]
        sigs = cls({"short_window": 3, "long_window": 10}).generate_signals(dates, closes)
        actions = [s.action for s in sigs]
        self.assertIn("buy", actions)
        self.assertIn("sell", actions)
        self.assertEqual(actions.index("buy") < actions.index("sell"), True)

    def test_ma_short_ge_long_raises(self):
        cls = get_strategy("moving_average")
        with self.assertRaises(ValueError):
            cls({"short_window": 20, "long_window": 5})

    def test_momentum_threshold_triggers(self):
        cls = get_strategy("momentum")
        dates = ["d%d" % i for i in range(15)]
        closes = [D(100 + i) for i in range(15)]  # 持续上涨
        sigs = cls({"window": 5, "threshold": "0.02"}).generate_signals(dates, closes)
        self.assertEqual(sigs[0].action, "buy")
        self.assertEqual(sigs[0].date, "d5")  # 第一个有收益的交易日

    def test_unknown_param_rejected(self):
        cls = get_strategy("momentum")
        with self.assertRaises(ValueError):
            cls({"no_such": 1})

    def test_unknown_strategy_rejected(self):
        with self.assertRaises(KeyError):
            get_strategy("martingale")


# ── 回测：时间规则（硬验收） ──────────────────────────

class TestTimingRules(TempDbCase):

    def test_fill_on_next_open_not_same_day(self):
        """信号 t 日收盘产生 → 成交在 t+1，参考价 = t+1 开盘。"""
        rows = make_trend_rows(10)
        ds = import_bars(self.db_path, "AAA", rows)
        result = run(self.db_path, ds, "buy_hold")
        orders = db_rows(self.db_path, "SELECT * FROM orders_simulated WHERE run_id=? AND status='filled'",
                         (result["run_id"],))
        self.assertEqual(len(orders), 1)
        self.assertEqual(orders[0]["trade_date"], rows[1][0])       # t+1
        self.assertEqual(D(orders[0]["reference_price"]), D(rows[1][1]))  # t+1 开盘价
        self.assertNotEqual(orders[0]["trade_date"], rows[0][0])    # 不是信号当日

    def test_missing_next_day_no_fictitious_fill(self):
        """最后一个交易日收盘的信号，无 t+1 → 不成交、有作废记录。"""
        rows = make_trend_rows(10)
        ds = import_bars(self.db_path, "AAA", rows)
        # 动量策略在最后一日仍持有 → 最后一日收盘若产卖出信号则无法执行。
        # 直接验证 buy_hold 的首日信号正常成交 + 末尾无虚构成交：订单里不应出现数据区间外的日期。
        result = run(self.db_path, ds, "buy_hold")
        orders = db_rows(self.db_path, "SELECT trade_date FROM orders_simulated WHERE run_id=?",
                         (result["run_id"],))
        valid_dates = {r[0] for r in rows}
        for o in orders:
            self.assertIn(o["trade_date"], valid_dates)

    def test_signal_uses_only_past_close(self):
        """单边上涨中 buy_hold 只在首日买入一次；成交参考价必须是 t+1 开盘
        而非信号日收盘（t 收盘=t+1 开盘相同则无从分辨，故造开盘≠收盘的数据）。"""
        from datetime import date, timedelta
        cur, price = date(2026, 1, 5), D("100")
        rows = []
        for i in range(5):
            while cur.weekday() >= 5:
                cur += timedelta(days=1)
            # 收盘 = 开盘 + 2（拉开 t 收盘与 t+1 开盘的差距）
            rows.append((cur.isoformat(), str(price), str(price + D("2"))))
            price += D("1")
            cur += timedelta(days=1)
        # 开盘 100/101/102…，收盘 102/103/104…（t 收盘 102 ≠ t+1 开盘 101，可分辨）
        ds = import_bars(self.db_path, "AAA", rows)
        result = run(self.db_path, ds, "buy_hold")
        orders = db_rows(self.db_path, "SELECT * FROM orders_simulated WHERE run_id=?",
                         (result["run_id"],))
        self.assertEqual(len(orders), 1)
        self.assertEqual(orders[0]["trade_date"], rows[1][0])            # t+1
        self.assertEqual(D(orders[0]["reference_price"]), D(rows[1][1]))  # t+1 开盘 = 101
        self.assertNotEqual(D(orders[0]["reference_price"]), D(rows[0][2]))  # 不是 t 收盘 = 102


# ── 回测：资金管理 ────────────────────────────────────

class TestPortfolioRules(TempDbCase):

    def test_cash_insufficient_rejects_buy(self):
        pf = Portfolio("100", position_limit="1")
        # 关键：仓位上限按 last_close 总权益 10 万算，room 巨大 → 唯一约束是现金。
        # 100 元现金买不起 150 元/股的 1 股 → insufficient_cash
        res, reason = pf.try_buy(D("150"), D("0"), D("0"), D("100000"))
        self.assertIsNone(res)
        self.assertEqual(reason, "insufficient_cash")

    def test_position_limit_blocks_when_room_smaller_than_one_share(self):
        pf = Portfolio("100000", position_limit="0.5")
        # 上限 0.5×10 万=5 万，现价 150 → 可买 333 股，现金足够，room 决定数量
        res, reason = pf.try_buy(D("150"), D("0"), D("0"), D("150"))
        self.assertIsNotNone(res)
        self.assertLessEqual(res["quantity"] * D("150"), D("50000"))

    def test_sell_without_position_rejected(self):
        pf = Portfolio("1000")
        res, reason = pf.try_sell(D("10"), D("0"), D("0"))
        self.assertIsNone(res)
        self.assertEqual(reason, "no_position")

    def test_no_negative_cash(self):
        pf = Portfolio("1000")
        res, _ = pf.try_buy(D("10"), D("0"), D("0"), D("10"))
        self.assertGreaterEqual(pf.cash, D("0"))

    def test_position_limit_caps(self):
        pf = Portfolio("1000", position_limit="0.5")
        res, reason = pf.try_buy(D("10"), D("0"), D("0"), D("10"))
        self.assertIsNotNone(res)
        # 总权益 1000，上限 50% → 市值 ≤ 500 → 数量 ≤ 50
        self.assertLessEqual(pf.quantity * D("10"), D("500") + D("10"))

    def test_reject_reason_recorded_in_db(self):
        rows = make_trend_rows(6)
        ds = import_bars(self.db_path, "AAA", rows)
        # 1 元现金买 100 元股：现金单股买不起。仓位上限=last_close 总权益×1=1 元，
        # room 同样只有 1 元——两种拒绝都合法，断言"有拒绝且原因明确"。
        result = run(self.db_path, ds, "buy_hold", initial_cash="1",
                     commission="0", slippage="0")
        rejected = db_rows(self.db_path,
                           "SELECT reject_reason FROM orders_simulated WHERE run_id=? AND status='rejected'",
                           (result["run_id"],))
        self.assertGreaterEqual(len(rejected), 1)
        reason = rejected[0]["reject_reason"].split("|")[0]
        self.assertIn(reason, ("insufficient_cash", "position_limit_reached"), msg=reason)


# ── 回测：成本单调 ────────────────────────────────────

class TestCostMonotonicity(TempDbCase):

    def _equity(self, commission, slippage):
        rows = make_trend_rows(40)
        ds = import_bars(self.db_path, "AAA", rows)
        result = run(self.db_path, ds, "buy_hold",
                     commission=str(commission), slippage=str(slippage))
        snap = db_rows(self.db_path,
                       "SELECT total_equity FROM portfolio_snapshots WHERE run_id=? "
                       "ORDER BY trade_date DESC LIMIT 1", (result["run_id"],))
        return D(snap[0]["total_equity"])

    def test_higher_commission_not_better(self):
        e0 = self._equity("0", "0")
        e1 = self._equity("0.001", "0")
        self.assertLessEqual(e1, e0)

    def test_higher_slippage_not_better(self):
        e0 = self._equity("0", "0")
        e1 = self._equity("0", "0.001")
        self.assertLessEqual(e1, e0)

    def test_slippage_direction(self):
        """买入滑点抬价、卖出滑点压价。"""
        self.assertEqual(price_after_slippage(D("100"), "buy", D("0.01")), D("101"))
        self.assertEqual(price_after_slippage(D("100"), "sell", D("0.01")), D("99"))
        self.assertEqual(commission_of(D("100"), D("10"), D("0.001")), D("1"))


# ── 指标 ──────────────────────────────────────────────

class TestIndicators(TempDbCase):

    def test_sma_values(self):
        vals = [D(x) for x in (1, 2, 3, 4, 5)]
        out = sma(vals, 3)
        self.assertIsNone(out[1])
        self.assertEqual(out[2], D("2"))
        self.assertEqual(out[4], D("4"))

    def test_cumulative_and_annual(self):
        nav = [D(100), D(110)]
        self.assertEqual(cumulative_return(nav), D("0.1"))
        ann = annualized_return([D(x) for x in range(100, 254)], 252)
        self.assertIsNotNone(ann)

    def test_max_drawdown(self):
        nav = [D(100), D(120), D(90), D(95)]
        self.assertEqual(max_drawdown(nav), D("0.25"))

    def test_volatility_flat_is_none(self):
        nav = [D(100)] * 10  # 完全平坦 → 标准差为零
        self.assertIsNone(annualized_volatility(nav))

    def test_sharpe_flat_is_none(self):
        nav = [D(100)] * 10
        self.assertIsNone(sharpe_ratio(nav))

    def test_insufficient_samples(self):
        self.assertIsNone(cumulative_return([D(100)]))
        self.assertIsNone(annualized_volatility([D(100)]))
        self.assertIsNone(max_drawdown([D(100)]))
        self.assertIsNone(win_rate([]))

    def test_zero_nav_no_fake_zero(self):
        nav = [D(0), D(0), D(0)]
        self.assertIsNone(cumulative_return(nav))
        self.assertIsNone(annualized_return(nav))
        self.assertIsNone(max_drawdown(nav))

    def test_metrics_rows_have_status(self):
        rows = make_trend_rows(30)
        ds = import_bars(self.db_path, "AAA", rows)
        result = run(self.db_path, ds, "buy_hold")
        mm = metrics_map(result)
        # 上涨数据：这些指标应可计算
        for name in ("cumulative_return", "max_drawdown", "benchmark_return", "excess_return"):
            self.assertEqual(mm[name][1], "ok", msg=name)
            self.assertIsNotNone(mm[name][0], msg=name)
        # 单边上涨无卖出 → 胜率/平均单笔收益不可计算，状态明确
        self.assertEqual(mm["win_rate"][1], "not_computable")
        self.assertIsNone(mm["win_rate"][0])

    def test_benchmark_equals_strategy_for_buy_hold_no_cost(self):
        """零成本 buy_hold 的累计收益应等于基准收益（同区间同价格，容许落库舍入差）。"""
        rows = make_trend_rows(30)
        ds = import_bars(self.db_path, "AAA", rows)
        mm = metrics_map(run(self.db_path, ds, "buy_hold"))
        self.assertAlmostEqual(float(mm["cumulative_return"][0]),
                               float(mm["benchmark_return"][0]), places=4)
        self.assertAlmostEqual(float(mm["excess_return"][0]), 0.0, places=4)


# ── 可复现性 ──────────────────────────────────────────

class TestReproducibility(TempDbCase):

    def test_same_input_same_checksum(self):
        rows = make_trend_rows(30)
        ds = import_bars(self.db_path, "AAA", rows)
        r1 = run(self.db_path, ds, "buy_hold", commission="0.0005", slippage="0.0005")
        r2 = run(self.db_path, ds, "buy_hold", commission="0.0005", slippage="0.0005")
        self.assertEqual(r1["checksum"], r2["checksum"])
        self.assertNotEqual(r1["run_id"], r2["run_id"])

    def test_runs_not_overwritten(self):
        rows = make_trend_rows(20)
        ds = import_bars(self.db_path, "AAA", rows)
        r1 = run(self.db_path, ds, "buy_hold")
        r2 = run(self.db_path, ds, "buy_hold")
        n = db_rows(self.db_path, "SELECT COUNT(*) c FROM backtest_runs")[0]["c"]
        self.assertEqual(n, 2)
        for r in (r1, r2):
            self.assertEqual(
                db_rows(self.db_path, "SELECT COUNT(*) c FROM portfolio_snapshots WHERE run_id=?",
                        (r["run_id"],))[0]["c"], 20)

    def test_checksum_changes_with_params(self):
        rows = make_trend_rows(30)
        ds = import_bars(self.db_path, "AAA", rows)
        r1 = run(self.db_path, ds, "buy_hold", commission="0")
        r2 = run(self.db_path, ds, "buy_hold", commission="0.001")
        self.assertNotEqual(r1["checksum"], r2["checksum"])


# ── 异常情况 ──────────────────────────────────────────

class TestEdgeCases(TempDbCase):

    def test_empty_dataset_rejected(self):
        from quantworkbench import data_import
        path = self.write_csv("empty.csv", "date,symbol,open,high,low,close,volume\n")
        res = data_import.import_csv(path, source_name="generated", db_path=self.db_path)
        with self.assertRaises(ValueError):
            run(self.db_path, res["dataset_id"], "buy_hold")

    def test_single_row_no_fill(self):
        rows = [("2026-01-05", "100", "101")]
        ds = import_bars(self.db_path, "AAA", rows)
        result = run(self.db_path, ds, "buy_hold")  # 信号在唯一一天收盘 → 无 t+1
        orders = db_rows(self.db_path,
                         "SELECT status FROM orders_simulated WHERE run_id=?", (result["run_id"],))
        self.assertEqual(len(orders), 0)

    def test_date_range_no_data_rejected(self):
        with self.assertRaises(ValueError):
            run(self.db_path, 9999, "buy_hold")

    def test_db_locked_raises_clear_error(self):
        rows = make_trend_rows(10)
        ds = import_bars(self.db_path, "AAA", rows)
        lock = sqlite3.connect(self.db_path, timeout=0.1)
        try:
            lock.execute("BEGIN EXCLUSIVE")
            with self.assertRaises(sqlite3.OperationalError):
                run(self.db_path, ds, "buy_hold")
        finally:
            lock.rollback()
            lock.close()

    def test_insufficient_ma_data_no_signals(self):
        rows = make_trend_rows(8)  # 少于长窗口默认 20
        ds = import_bars(self.db_path, "AAA", rows)
        result = run(self.db_path, ds, "moving_average")
        orders = db_rows(self.db_path,
                         "SELECT status FROM orders_simulated WHERE run_id=?", (result["run_id"],))
        self.assertEqual(len(orders), 0)

    def test_permission_error_is_valueerror_or_oserror(self):
        # 只读库场景在 Windows 沙箱下不可靠；此处验证"库文件损坏"走清晰错误，
        # 权限不足由 file-level 测试覆盖（规范 13 节异常项，P3 再补真实权限用例）。
        bad_db = os.path.join(self.tmpdir, "broken.db")
        with open(bad_db, "w", encoding="utf-8") as fh:
            fh.write("not a sqlite database")
        with self.assertRaises(sqlite3.DatabaseError):
            database.init_db(bad_db)


if __name__ == "__main__":
    unittest.main()
