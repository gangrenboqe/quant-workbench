"""LQRW — 本地量化研究与策略验证平台。

设计约束（来自 LQRW_IMPLEMENTATION_SPEC.md 第 1 节）：
- 零第三方依赖，只用 Python 标准库
- 所有数据留在本机
- 策略只生成信号，不直接改资金或持仓
"""

__version__ = "0.1.0"
PROJECT_NAME = "local-quant-workbench"
