"""strategies —— 策略注册表（P2）。

策略只生成信号，不直接修改资金或持仓（规范 6.1）。
按策略名注册，新增策略 = 新增一个模块并在 REGISTRY 登记，引擎零改动。
"""
from quantworkbench.strategies.base import Signal, StrategyBase
from quantworkbench.strategies.buy_hold import BuyHoldStrategy
from quantworkbench.strategies.moving_average import MovingAverageCrossStrategy
from quantworkbench.strategies.momentum import MomentumStrategy

REGISTRY = {
    "buy_hold": BuyHoldStrategy,
    "moving_average": MovingAverageCrossStrategy,
    "momentum": MomentumStrategy,
}


def get_strategy(name):
    """按名取策略类。未知名字抛 KeyError（CLI 层转成人话）。"""
    try:
        return REGISTRY[name]
    except KeyError:
        raise KeyError("未知策略：%s（可用：%s）" % (name, ", ".join(sorted(REGISTRY))))
