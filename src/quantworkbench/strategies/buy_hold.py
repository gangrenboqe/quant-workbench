"""buy_hold.py —— 策略 A：买入持有（基准）。"""
from quantworkbench.strategies.base import Signal, StrategyBase


class BuyHoldStrategy(StrategyBase):

    name = "buy_hold"
    version = "1.0"
    param_defs = {}

    # 输入要求：升序日线的 close；交易方向：做多（首版唯一方向）
    # 适用范围：单标的；已知限制：首日即满仓买入意图，仓位由引擎按资金规则裁剪
    def generate_signals(self, dates, closes):
        if not dates:
            return []
        # 首个有有效收盘价的交易日收盘后发出买入信号 → 引擎在下一交易日开盘执行
        return [Signal(dates[0], "buy", "买入持有：首日收盘建仓")]
