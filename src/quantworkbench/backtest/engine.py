"""engine.py —— 回测引擎编排（规范第 7 节，P2 核心）。

时间规则（硬验收，规范 7.1）：
- 第 t 日收盘数据生成信号；
- 最早在 t+1 交易日执行，成交参考价 = t+1 日开盘价；
- t+1 无数据 → 不虚构成交，信号作废并记录；
- 信号生成当日的收盘价不参与该信号自身的成交定价。

落库：backtest_runs / orders_simulated / portfolio_snapshots / metrics，
新 run 一律新增 run_id，不覆盖（规范第 10 节）。
"""
import hashlib
import json
import uuid
from datetime import datetime, timezone
from decimal import Decimal

from quantworkbench import database
from quantworkbench.backtest.execution import build_order_row
from quantworkbench.backtest.portfolio import Portfolio
from quantworkbench.backtest.metrics import compute_all, METRIC_NOTES
from quantworkbench.indicators import round_decimal

ZERO = Decimal("0")
SOFTWARE_VERSION = "lqrw-p2/1.0"


def load_dataset(db, dataset_id):
    """读某数据集全部日线（升序，带 symbol）。返回 {symbol: [(date, open_d, close_d), ...]}。"""
    with database.session(db) as conn:
        rows = conn.execute(
            "SELECT i.symbol AS symbol, b.trade_date AS trade_date, b.open AS open_price, "
            "b.close AS close_price FROM daily_bars b "
            "JOIN instruments i ON i.id = b.instrument_id "
            "WHERE b.dataset_id=? ORDER BY i.symbol, b.trade_date", (dataset_id,)).fetchall()
        data = {}
        for r in rows:
            data.setdefault(r["symbol"], []).append(
                (r["trade_date"], Decimal(r["open_price"]), Decimal(r["close_price"])))
        return data


def _engine_run_one_symbol(db, run_id, symbol, bars, strategy, cash, commission_rate,
                           slippage_rate, position_limit, trading_days):
    """单标的回测。bars: [(date, open, close)] 升序。"""
    dates = [b[0] for b in bars]
    closes = [b[2] for b in bars]
    opens = {b[0]: b[1] for b in bars}
    date_idx = {d: i for i, d in enumerate(dates)}

    signals = strategy.generate_signals(dates, closes)
    # 信号映射：执行日 → 该日全部信号（先卖后买，释放资金再买入）
    pending = {}
    for sig in signals:
        i = date_idx[sig.date]
        if i + 1 >= len(dates):
            # 缺下一交易日 → 不虚构成交，记录作废
            pending.setdefault("__expired__", []).append(sig)
        else:
            pending.setdefault(dates[i + 1], []).append(sig)

    pf = Portfolio(cash, position_limit)
    order_rows, filled_trades, expired = [], [], []
    snapshots = []

    for i, d in enumerate(dates):
        # 1) 当日开盘执行昨日收盘信号
        for sig in pending.get(d, []):
            last_close = closes[date_idx[sig.date]]  # 信号日的收盘价（过去数据，允许）
            if sig.action == "sell":
                res, reason = pf.try_sell(opens[d], slippage_rate, commission_rate)
            else:
                res, reason = pf.try_buy(opens[d], slippage_rate, commission_rate, last_close)
            if res is None:
                order_rows.append(build_order_row(
                    run_id, d, symbol, sig.action, Decimal("1"), opens[d],
                    None, None, None, "rejected", "%s|%s" % (reason, sig.reason)))
            else:
                order_rows.append(build_order_row(
                    run_id, d, symbol, sig.action, res["quantity"], opens[d],
                    res["price"], res["commission"], res["slippage_cost"],
                    "filled", None))
                filled_trades.append((res["price"], res["quantity"]))
        # 2) 收盘快照
        equity = pf.total_equity(closes[i])
        mv = equity - pf.cash
        prev_equity = snapshots[-1]["_eq"] if snapshots else None
        daily_ret = (equity / prev_equity - Decimal(1)) if prev_equity not in (None, ZERO) else None
        snapshots.append({
            "run_id": run_id, "trade_date": d,
            "cash": str(round_decimal(pf.cash)),
            "market_value": str(round_decimal(mv)),
            "total_equity": str(round_decimal(equity)),
            "daily_return": str(round_decimal(daily_ret)) if daily_ret is not None else None,
            "position_quantity": str(round_decimal(pf.quantity, 6)),
            "_eq": equity,
        })

    for sig in pending.get("__expired__", []):
        expired.append({"date": sig.date, "action": sig.action, "reason": sig.reason})

    # 3) 基准净值：首日收盘归一（同数据区间、buy&hold）
    if closes and closes[0] != ZERO:
        benchmark_nav = [c / closes[0] for c in closes]
    else:
        benchmark_nav = None

    metrics = compute_all(
        [s["_eq"] for s in snapshots],
        pf.realized_pnls,
        filled_trades,
        benchmark_nav,
        trading_days=trading_days,
    )
    return {
        "symbol": symbol,
        "orders": order_rows,
        "snapshots": [{k: v for k, v in s.items() if not k.startswith("_")} for s in snapshots],
        "metrics": metrics,
        "portfolio": pf,
        "expired_signals": expired,
        "benchmark_nav": benchmark_nav,
    }


def _filter_range(data, start_date, end_date):
    """按 [start_date, end_date] 过滤每个 symbol 的日线；区间外无数据的 symbol 剔除。"""
    out = {}
    for sym, bars in data.items():
        sel = [b for b in bars
               if (start_date is None or b[0] >= start_date)
               and (end_date is None or b[0] <= end_date)]
        if sel:
            out[sym] = sel
    return out


def run_backtest(db_path, dataset_id, strategy_name, strategy_version, strategy_obj,
                 initial_cash="100000", commission_rate="0.0005", slippage_rate="0.0005",
                 position_limit="1", trading_days=252, params_json=None,
                 start_date=None, end_date=None):
    """主入口：跑回测并落库。返回 run_id 与各 symbol 结果。

    dataset_id 必须显式给出（12-03 用户裁决）：回测只读该数据集内的行情，
    绝不跨 dataset 混用；缺失直接报错。start_date/end_date 可选，用于
    样本内/样本外区间切分（evaluation 模块使用）。
    """
    if dataset_id is None:
        raise ValueError("回测必须显式指定 dataset_id：禁止跨数据集混行情（12-03 裁决）")
    cash = Decimal(str(initial_cash))
    fee = Decimal(str(commission_rate))
    slip = Decimal(str(slippage_rate))
    plim = Decimal(str(position_limit))
    if cash <= ZERO or fee < ZERO or slip < ZERO or not (ZERO < plim <= Decimal(1)):
        raise ValueError("资金必须为正；费率与滑点非负；仓位上限在 (0,1]")

    with database.session(db_path) as conn:
        ds = conn.execute("SELECT id, checksum FROM datasets WHERE id=?", (dataset_id,)).fetchone()
        if ds is None:
            raise ValueError("数据集不存在：id=%s" % dataset_id)
        dataset_checksum = ds["checksum"]

    data = load_dataset(db_path, dataset_id)
    if not data:
        raise ValueError("数据集内没有行情数据：id=%s" % dataset_id)
    # 区间切分（样本内/外评估用）：只保留 [start_date, end_date] 内的日线
    if start_date or end_date:
        data = _filter_range(data, start_date, end_date)
        if not data:
            raise ValueError("指定区间 [%s, %s] 内没有行情数据：dataset_id=%s"
                             % (start_date, end_date, dataset_id))

    run_id = uuid.uuid4().hex[:12]
    created_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    config = {
        "dataset_id": dataset_id, "dataset_checksum": dataset_checksum,
        "initial_cash": str(initial_cash), "commission_rate": str(commission_rate),
        "slippage_rate": str(slippage_rate), "position_limit": str(position_limit),
        "trading_days": int(trading_days),
        "params": params_json or {},
        # 实际回测区间（切分口径）：None 表示未裁剪
        "range_start": start_date, "range_end": end_date,
        "signal_rule": "t日收盘生成 → t+1日开盘执行；t+1缺失则作废不虚构",
        "software_version": SOFTWARE_VERSION,
    }

    # 单次事务：run 行 + 订单 + 快照 + 指标 + checksum 一起提交；
    # 任何异常 session() 自动回滚，不留半成品 run（规范第 10 节：不覆盖旧结果）。
    with database.session(db_path) as conn:
        first_dates = [bars[0][0] for bars in data.values()]
        last_dates = [bars[-1][0] for bars in data.values()]
        conn.execute(
            "INSERT INTO backtest_runs (run_id, strategy_name, strategy_version, dataset_id, "
            "start_date, end_date, initial_cash, commission_rate, slippage_rate, position_limit, "
            "config_json, created_at, status) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (run_id, strategy_name, strategy_version, dataset_id,
             min(first_dates), max(last_dates),
             str(round_decimal(cash)), str(round_decimal(fee)), str(round_decimal(slip)),
             str(round_decimal(plim)), json.dumps(config, ensure_ascii=False, sort_keys=True),
             created_at, "created"))

        all_orders, all_metrics = [], []
        summary = {}
        for symbol in sorted(data):
            res = _engine_run_one_symbol(conn, run_id, symbol, data[symbol], strategy_obj,
                                         cash, fee, slip, plim, int(trading_days))
            for o in res["orders"]:
                conn.execute(
                    "INSERT INTO orders_simulated (run_id, trade_date, symbol, side, "
                    "requested_quantity, filled_quantity, reference_price, fill_price, "
                    "commission, slippage_cost, status, reject_reason) "
                    "VALUES (:run_id,:trade_date,:symbol,:side,:requested_quantity,"
                    ":filled_quantity,:reference_price,:fill_price,:commission,"
                    ":slippage_cost,:status,:reject_reason)", o)
            for s in res["snapshots"]:
                conn.execute(
                    "INSERT INTO portfolio_snapshots (run_id, trade_date, cash, market_value, "
                    "total_equity, daily_return, position_quantity) VALUES (?,?,?,?,?,?,?)",
                    (s["run_id"], s["trade_date"], s["cash"], s["market_value"],
                     s["total_equity"], s["daily_return"], s["position_quantity"]))
            for m in res["metrics"]:
                conn.execute(
                    "INSERT OR REPLACE INTO metrics (run_id, metric_name, metric_value, "
                    "metric_status, note) VALUES (?,?,?,?,?)",
                    (run_id, m["metric_name"], m["metric_value"], m["metric_status"], m["note"]))
            all_orders.extend(res["orders"])
            all_metrics.extend(res["metrics"])
            summary[symbol] = {
                "filled_orders": sum(1 for o in res["orders"] if o["status"] == "filled"),
                "rejected_orders": sum(1 for o in res["orders"] if o["status"] == "rejected"),
                "expired_signals": len(res["expired_signals"]),
                "final_equity": res["snapshots"][-1]["total_equity"] if res["snapshots"] else None,
            }

        digest_src = json.dumps(
            {"config": config, "summary": summary,
             "metrics": [[m["metric_name"], m["metric_value"], m["metric_status"]]
                         for m in all_metrics]},
            ensure_ascii=False, sort_keys=True)
        checksum = hashlib.sha256(digest_src.encode("utf-8")).hexdigest()

        conn.execute(
            "UPDATE backtest_runs SET status='completed', result_checksum=? WHERE run_id=?",
            (checksum, run_id))

    return {"run_id": run_id, "summary": summary, "metrics": all_metrics,
            "config": config, "checksum": checksum}
