"""indicators.py —— 指标计算（P2，LQRW_IMPLEMENTATION_SPEC.md 第 6 节支撑）。

约定：
- 输入输出一律用 Decimal（库里价格是十进制字符串，直接 Decimal 化）。
- 「窗口不足 / 标准差为零 / 净值为零」等不可计算情形返回 None，由调用方
  写入 metrics.metric_status（不得伪造 0）。
- 所有函数不读数据库、不改全局状态。
"""
from decimal import Decimal, getcontext, ROUND_HALF_EVEN

getcontext().prec = 28

ZERO = Decimal("0")


def sma(values, window):
    """简单移动平均。返回与 values 等长的列表，窗口不足处为 None。"""
    n = len(values)
    if window <= 0:
        raise ValueError("window 必须为正整数")
    out = [None] * n
    if n < window:
        return out
    running = sum(values[:window])
    out[window - 1] = running / Decimal(window)
    for i in range(window, n):
        running = running + values[i] - values[i - window]
        out[i] = running / Decimal(window)
    return out


def momentum_returns(values, window):
    """过去 window 期收益率：values[i]/values[i-window] - 1。前 window 位为 None。"""
    n = len(values)
    out = [None] * n
    if window <= 0:
        raise ValueError("window 必须为正整数")
    for i in range(window, n):
        base = values[i - window]
        if base == ZERO:
            out[i] = None  # 基期为零，收益无定义，不伪造
        else:
            out[i] = (values[i] - base) / base
    return out


def cumulative_return(nav_series):
    """累计收益率 = 末值/首值 - 1。首值缺失或为 0 返回 None。"""
    vals = [v for v in nav_series if v is not None]
    if len(vals) < 2 or vals[0] == ZERO:
        return None
    return vals[-1] / vals[0] - Decimal(1)


def annualized_return(nav_series, trading_days=252):
    """年化收益率。n 为快照点数；区间按 n-1 个交易日折算（首点为基准）。"""
    vals = [v for v in nav_series if v is not None]
    n = len(vals)
    if n < 2 or trading_days <= 0 or vals[0] == ZERO:
        return None
    total = vals[-1] / vals[0]
    if total <= ZERO:
        # 净值非正时对数折算无定义
        return None
    periods = Decimal(n - 1)
    return total ** (Decimal(trading_days) / periods) - Decimal(1)


def daily_returns(nav_series):
    """逐日收益率列表（首元素 None）。净值为零处返回 None，不伪造。"""
    out = [None]
    for i in range(1, len(nav_series)):
        prev = nav_series[i - 1]
        if prev is None or prev == ZERO or nav_series[i] is None:
            out.append(None)
        else:
            out.append(nav_series[i] / prev - Decimal(1))
    return out


def annualized_volatility(nav_series, trading_days=252):
    """年化波动率 = 日收益率样本标准差 × sqrt(交易日数)。样本不足或全等返回 None。"""
    rets = [r for r in daily_returns(nav_series) if r is not None]
    n = len(rets)
    if n < 2 or trading_days <= 0:
        return None
    mean = sum(rets) / Decimal(n)
    var = sum((r - mean) ** 2 for r in rets) / Decimal(n - 1)  # 样本方差
    if var == ZERO:
        return None  # 标准差为零，Sharpe 也无法计算
    return var.sqrt() * Decimal(trading_days).sqrt()


def max_drawdown(nav_series):
    """最大回撤（正数，如 0.25 表示 25%）。峰值为 0 或非正时返回 None。"""
    vals = [v for v in nav_series if v is not None]
    if len(vals) < 2:
        return None
    peak = vals[0]
    if peak <= ZERO:
        return None
    worst = ZERO
    for v in vals:
        if v > peak:
            peak = v
        dd = (peak - v) / peak
        if dd > worst:
            worst = dd
    return worst


def sharpe_ratio(nav_series, trading_days=252, risk_free_rate=ZERO):
    """Sharpe = 年化超额收益 / 年化波动率。无风险利率首版为 0（必须标注）。
    分母不存在（波动率 None/零）或年化收益 None 时返回 None。"""
    ann = annualized_return(nav_series, trading_days)
    if ann is None:
        return None
    vol = annualized_volatility(nav_series, trading_days)
    if vol is None or vol == ZERO:
        return None
    return (ann - risk_free_rate) / vol


def win_rate(trade_pnls):
    """胜率 = 盈利笔数 / 有结果笔数。无已完成交易返回 None。pnl<=0 记为未盈利。"""
    closed = [p for p in trade_pnls if p is not None]
    if not closed:
        return None
    wins = sum(1 for p in closed if p > ZERO)
    return Decimal(wins) / Decimal(len(closed))


def turnover_rate(orders, nav_series):
    """换手率 = 成交金额总和 / (平均净值 × 运行日数)。
    orders: [(fill_price, quantity), ...]；不可计算返回 None。"""
    vals = [v for v in nav_series if v is not None and v > ZERO]
    days = len(vals)
    if days == 0:
        return None
    avg_nav = sum(vals) / Decimal(days)
    if avg_nav == ZERO:
        return None
    traded = sum(p * q for p, q in orders)
    return traded / (avg_nav * Decimal(days))


def avg_trade_pnl(trade_pnls):
    """平均单笔收益。无已完成交易返回 None。"""
    closed = [p for p in trade_pnls if p is not None]
    if not closed:
        return None
    return sum(closed) / Decimal(len(closed))


def round_decimal(value, places=10):
    """统一精度输出（落库前用），保持 Decimal。"""
    if value is None:
        return None
    q = Decimal(1).scaleb(-places)
    return value.quantize(q, rounding=ROUND_HALF_EVEN)
