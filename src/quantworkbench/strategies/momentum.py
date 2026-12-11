"""momentum.py —— 策略 C：简单动量（规范 6.2 C）。"""
from quantworkbench.indicators import momentum_returns
from quantworkbench.strategies.base import Signal, StrategyBase


class MomentumStrategy(StrategyBase):

    name = "momentum"
    version = "1.0"
    param_defs = {
        "window": {"type": int, "default": 10, "min": 1, "max": 250,
                   "desc": "动量回看窗口（交易日）"},
        "threshold": {"type": str, "default": "0.02", "min": "0", "max": "1",
                      "desc": "动量阈值：窗口收益 ≥ 阈值持有，< 0 退出"},
    }

    def generate_signals(self, dates, closes):
        from decimal import Decimal
        w = int(self.params["window"])
        th = Decimal(str(self.params["threshold"]))
        n = len(dates)
        rets = momentum_returns(closes, w)
        signals = []
        holding = False
        for i in range(n):
            r = rets[i]
            if r is None:
                continue
            if not holding and r >= th:
                signals.append(Signal(dates[i], "buy", "动量 %.4f ≥ 阈值 %.4f" % (r, th)))
                holding = True
            elif holding and r < 0:
                signals.append(Signal(dates[i], "sell", "动量转负 %.4f" % r))
                holding = False
        return signals
