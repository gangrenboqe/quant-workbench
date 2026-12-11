"""base.py —— 策略基类与信号结构（规范 6.1）。

信号语义（引擎据此执行，策略不得越权）：
- date：信号产生的交易日 t（由 t 日收盘数据得出）。
- action："buy" / "sell"。
- 引擎保证：该信号最早在 t+1 交易日、以 t+1 开盘价为参考价执行。
"""
from decimal import Decimal


class Signal(object):
    __slots__ = ("date", "action", "reason")

    def __init__(self, date, action, reason=""):
        if action not in ("buy", "sell"):
            raise ValueError("action 只能是 buy/sell，收到：%r" % action)
        self.date = date
        self.action = action
        self.reason = reason

    def __repr__(self):
        return "Signal(%s, %s, %s)" % (self.date, self.action, self.reason)


class StrategyBase(object):
    """所有策略继承此类。子类只实现 generate_signals。"""

    name = "base"
    version = "0"
    # 参数定义：{参数名: {"type": int/str, "default": x, "min": x, "max": x, "desc": 中文说明}}
    param_defs = {}

    def __init__(self, params=None):
        self.params = {}
        for key, spec in self.param_defs.items():
            self.params[key] = spec.get("default")
        if params:
            unknown = set(params) - set(self.param_defs)
            if unknown:
                raise ValueError("未知参数：%s（可用：%s）" % (
                    ", ".join(sorted(unknown)), ", ".join(sorted(self.param_defs))))
            self._validate(params)
            self.params.update(params)

    def _validate(self, params):
        for key, value in params.items():
            spec = self.param_defs[key]
            v = Decimal(str(value))
            if "min" in spec and v < Decimal(str(spec["min"])):
                raise ValueError("参数 %s 低于下限 %s" % (key, spec["min"]))
            if "max" in spec and v > Decimal(str(spec["max"])):
                raise ValueError("参数 %s 超过上限 %s" % (key, spec["max"]))

    def describe(self):
        """元信息（落库与 show-run 用）。子类可扩展。"""
        return {
            "name": self.name,
            "version": self.version,
            "params": {k: str(v) for k, v in self.params.items()},
            "param_defs": {k: v.get("desc", "") for k, v in self.param_defs.items()},
        }

    def generate_signals(self, dates, closes):
        """输入：升序日期列表 + 等长收盘价 Decimal 列表。
        输出：[Signal]，date 必须取自 dates。"""
        raise NotImplementedError
