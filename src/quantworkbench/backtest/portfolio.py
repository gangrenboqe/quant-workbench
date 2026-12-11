"""portfolio.py —— 资金与持仓记账（规范 7.4）。

规则（首版，全部硬性）：
- 不允许负现金；现金不足拒绝买入（reject_reason=insufficient_cash）。
- 不允许无持仓卖出 / 卖超持仓（reject_reason=no_position / oversell）。
- 买入数量 = min(可用现金可买数量, 仓位上限允许的增量)，向下取整到 1 股。
  价格含滑点、另收手续费后再验现金，任何一步不足都拒绝并记录原因。
- position_limit：最大仓位比例（持仓市值 / 总资产上限，0-1]。
"""
from decimal import Decimal, ROUND_DOWN

from quantworkbench.backtest.execution import price_after_slippage, commission_of

ZERO = Decimal("0")
ONE = Decimal("1")


class Portfolio(object):

    def __init__(self, initial_cash, position_limit="1"):
        self.cash = Decimal(str(initial_cash))
        if self.cash <= ZERO:
            raise ValueError("初始资金必须为正数")
        self.position_limit = Decimal(str(position_limit))
        if not (ZERO < self.position_limit <= ONE):
            raise ValueError("position_limit 必须在 (0,1] 区间")
        self.quantity = ZERO
        self.avg_cost = ZERO          # 持仓加权平均成本（含买入手续费与滑点）
        self.realized_pnls = []       # 每笔已实现盈亏（卖出现金净入 − 对应成本）
        self.total_commission = ZERO
        self.total_slippage = ZERO

    def total_equity(self, last_price):
        mv = self.quantity * last_price if self.quantity > ZERO else ZERO
        return self.cash + mv

    # ---- 买入 ----
    def try_buy(self, ref_price, slippage_rate, commission_rate, last_close):
        """按现金与仓位上限算最大可买股数并成交；买不起返回 (None, 拒绝原因)。"""
        price = price_after_slippage(ref_price, "buy", slippage_rate)
        # 仓位上限：允许的持仓市值 ≤ 上限 × 信号日前收盘总权益
        base_equity = self.total_equity(last_close)
        cap_value = self.position_limit * base_equity
        room_value = cap_value - self.quantity * price
        # 现金可买的最大股数（含手续费预留）；单笔也必须现金足额
        cash_room = self.cash / (price * (ONE + commission_rate)) if commission_rate > ZERO \
            else self.cash / price
        max_by_cash = cash_room.to_integral_value(ROUND_DOWN)
        max_by_room = (room_value / price).to_integral_value(ROUND_DOWN) if room_value > ZERO else ZERO
        qty = min(max_by_cash, max_by_room)
        if qty < ONE:
            # 现金连一股都买不起 → insufficient_cash（优先于仓位上限，语义更贴近根因）；
            # 现金够但仓位 room 不足一股 → position_limit_reached
            if max_by_cash < ONE:
                return None, "insufficient_cash"
            return None, "position_limit_reached"
        slip_cost = (price - ref_price) * qty
        fee = commission_of(price, qty, commission_rate)
        cost = price * qty + fee
        if cost > self.cash:
            qty -= ONE
            if qty < ONE:
                return None, "insufficient_cash"
            slip_cost = (price - ref_price) * qty
            fee = commission_of(price, qty, commission_rate)
            cost = price * qty + fee
        # 记账
        new_qty = self.quantity + qty
        self.avg_cost = (self.avg_cost * self.quantity + cost) / new_qty
        self.cash -= cost
        self.quantity = new_qty
        self.total_commission += fee
        self.total_slippage += slip_cost
        return {"price": price, "quantity": qty,
                "commission": fee, "slippage_cost": slip_cost, "cash_after": self.cash}, None

    # ---- 卖出 ----
    def try_sell(self, ref_price, slippage_rate, commission_rate):
        if self.quantity <= ZERO:
            return None, "no_position"
        price = price_after_slippage(ref_price, "sell", slippage_rate)
        qty = self.quantity
        fee = commission_of(price, qty, commission_rate)
        proceeds = price * qty - fee
        if proceeds <= ZERO:
            return None, "proceeds_non_positive"
        pnl = proceeds - self.avg_cost * qty
        self.realized_pnls.append(pnl)
        self.cash += proceeds
        self.quantity = ZERO
        self.avg_cost = ZERO
        self.total_commission += fee
        self.total_slippage += (ref_price - price) * qty
        return {"price": price, "quantity": qty,
                "commission": fee, "slippage_cost": (ref_price - price) * qty,
                "cash_after": self.cash, "pnl": pnl}, None
