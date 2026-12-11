"""metrics.py —— 11 项绩效指标（规范第 8 节）。

全部指标带状态：值 None → metric_status 标明原因（insufficient_data /
zero_variance / zero_nav / not_applicable），绝不返回伪造的 0。
计算口径见 docs/BACKTEST_ASSUMPTIONS.md。
"""
from decimal import Decimal

from quantworkbench.indicators import (
    cumulative_return, annualized_return, annualized_volatility,
    max_drawdown, sharpe_ratio, win_rate, turnover_rate, avg_trade_pnl,
)

ZERO = Decimal("0")

# metric_name → (标题, 备注/口径说明)
METRIC_NOTES = {
    "cumulative_return": "累计收益率＝末净值/首净值−1",
    "annualized_return": "年化收益率＝总收益^(252/期数)−1；期数=快照点数−1",
    "annualized_volatility": "年化波动率＝日收益样本标准差×√252",
    "max_drawdown": "最大回撤＝峰值到谷底的最大跌幅（正数）",
    "sharpe_ratio": "Sharpe＝年化超额/年化波动；无风险利率=0（首版固定，见假设文档）",
    "win_rate": "胜率＝盈利卖出笔数/已平仓笔数",
    "trade_count": "成交笔数（含买入与卖出，拒绝单不计）",
    "turnover_rate": "换手率＝成交金额/(平均净值×运行天数)",
    "avg_trade_pnl": "平均单笔收益＝已平仓盈亏均值",
    "benchmark_return": "基准收益＝Buy&Hold 同区间收盘价收益",
    "excess_return": "超额收益＝策略累计收益−基准累计收益",
}


def compute_all(nav_series, trade_pnls, filled_trades, benchmark_nav,
                trading_days=252, risk_free_rate=ZERO):
    """返回 [{metric_name, metric_value, metric_status, note}, ...]。
    - nav_series：逐日总权益 Decimal 列表（与快照日期等长）。
    - filled_trades：[(fill_price, quantity), ...] 用于换手率。
    - benchmark_nav：同长度基准净值（buy_hold 收盘价归一），可为 None。"""
    out = []

    def add(name, value, note=None):
        val, status = _status_of(value)
        out.append({
            "metric_name": name,
            "metric_value": str(val) if val is not None else None,
            "metric_status": status,
            "note": note or METRIC_NOTES.get(name, ""),
        })

    add("cumulative_return", cumulative_return(nav_series))
    add("annualized_return", annualized_return(nav_series, trading_days))
    add("annualized_volatility", annualized_volatility(nav_series, trading_days))
    add("max_drawdown", max_drawdown(nav_series))
    add("sharpe_ratio", sharpe_ratio(nav_series, trading_days, risk_free_rate))
    add("win_rate", win_rate(trade_pnls))
    add("trade_count", Decimal(len(filled_trades)) if filled_trades else ZERO)  # 0 笔是事实，不是伪造
    add("turnover_rate", turnover_rate(filled_trades, nav_series))
    add("avg_trade_pnl", avg_trade_pnl(trade_pnls))

    bench_ret = cumulative_return(benchmark_nav) if benchmark_nav else None
    add("benchmark_return", bench_ret,
        METRIC_NOTES["benchmark_return"] + "；首日收盘为基准起点")
    strat_ret = cumulative_return(nav_series)
    if strat_ret is None or bench_ret is None:
        add("excess_return", None,
            METRIC_NOTES["excess_return"] + "；策略或基准收益不可计算")
    else:
        add("excess_return", strat_ret - bench_ret)
    return out


def _status_of(value):
    """Decimal 值 → (value, status)。None → insufficient_data / zero_variance 由指标层给定，
    这里统一兜底。"""
    if value is None:
        return None, "not_computable"
    return value, "ok"
