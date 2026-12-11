"""moving_average.py —— 策略 B：移动平均线交叉（规范 6.2 B）。"""
from decimal import Decimal

from quantworkbench.indicators import sma
from quantworkbench.strategies.base import Signal, StrategyBase


class MovingAverageCrossStrategy(StrategyBase):

    name = "moving_average"
    version = "1.0"
    param_defs = {
        "short_window": {"type": int, "default": 5, "min": 1, "max": 250,
                         "desc": "短均线周期（交易日）"},
        "long_window": {"type": int, "default": 20, "min": 2, "max": 500,
                        "desc": "长均线周期（交易日）"},
    }

    def __init__(self, params=None):
        if params and "short_window" in params and "long_window" in params:
            if Decimal(str(params["short_window"])) >= Decimal(str(params["long_window"])):
                raise ValueError("short_window(%s) 必须小于 long_window(%s)"
                                 % (params["short_window"], params["long_window"]))
        super().__init__(params)

    def generate_signals(self, dates, closes):
        short_w = int(self.params["short_window"])
        long_w = int(self.params["long_window"])
        if short_w >= long_w:  # 双保险：直接构造实例绕过 __init__ 也能拦住
            raise ValueError("short_window(%d) 必须小于 long_window(%d)" % (short_w, long_w))
        n = len(dates)
        if n < long_w:
            return []  # 数据不足以算出长均线，不产信号（引擎侧 metrics 会标 insufficient）
        short_ma = sma(closes, short_w)
        long_ma = sma(closes, long_w)
        signals = []
        holding = False
        # 从第一个两条均线都有值的下标开始；i 日收盘后产生信号 → 引擎 i+1 日执行
        for i in range(long_w - 1, n):
            s, l = short_ma[i], long_ma[i]
            if s is None or l is None:
                continue
            diff_now = s - l
            if i == long_w - 1:
                holding = diff_now > 0  # 初始状态对齐，不做回溯补信号
                continue
            s_prev, l_prev = short_ma[i - 1], long_ma[i - 1]
            if s_prev is None or l_prev is None:
                continue
            diff_prev = s_prev - l_prev
            if diff_prev <= 0 and diff_now > 0:      # 金叉
                if not holding:
                    signals.append(Signal(dates[i], "buy", "金叉：短均线上穿长均线"))
                    holding = True
            elif diff_prev >= 0 and diff_now < 0:    # 死叉
                if holding:
                    signals.append(Signal(dates[i], "sell", "死叉：短均线下穿长均线"))
                    holding = False
        return signals
