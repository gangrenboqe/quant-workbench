"""execution.py —— 成交定价与成本（规范 7.2 / 7.3）。

成本语义：
- slippage_rate：滑点率。买入实际价 = 参考价 × (1 + 滑点)；卖出实际价 = 参考价 × (1 - 滑点)。
  → 滑点只会让买贵卖便宜，方向由 side 决定，不允许"改善"。
- commission_rate：手续费率，按成交金额计（双向收取）。
- 全部 Decimal 计算，round 到 10 位小数落库。
"""
from decimal import Decimal

from quantworkbench.indicators import round_decimal

ZERO = Decimal("0")


def price_after_slippage(reference_price, side, slippage_rate):
    """按方向施加滑点：buy 抬价、sell 压价。"""
    if side == "buy":
        return reference_price * (Decimal(1) + slippage_rate)
    if side == "sell":
        return reference_price * (Decimal(1) - slippage_rate)
    raise ValueError("side 只能是 buy/sell，收到：%r" % side)


def commission_of(fill_price, quantity, commission_rate):
    """手续费 = 成交金额 × 费率（买卖双向）。"""
    return fill_price * quantity * commission_rate


def market_value(price, quantity):
    return price * quantity


def build_order_row(run_id, trade_date, symbol, side, requested_qty,
                    ref_price, fill_price, commission, slippage_cost,
                    status, reject_reason=None):
    """构造 orders_simulated 行（金额全部 round 后转字符串，与库内十进制字符串一致）。"""
    return {
        "run_id": run_id,
        "trade_date": trade_date,
        "symbol": symbol,
        "side": side,
        "requested_quantity": str(round_decimal(requested_qty, 6)),
        "filled_quantity": str(round_decimal(fill_price and requested_qty or requested_qty, 6)),
        "reference_price": str(round_decimal(ref_price)),
        "fill_price": str(round_decimal(fill_price)) if fill_price is not None else None,
        "commission": str(round_decimal(commission)) if commission is not None else None,
        "slippage_cost": str(round_decimal(slippage_cost)) if slippage_cost is not None else None,
        "status": status,
        "reject_reason": reject_reason,
    }
