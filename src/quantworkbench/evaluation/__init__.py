"""evaluation —— 策略验证与防泄漏（规范第 9 节，Gate 3）。

定位（硬约束）：只读回测结果与行情，不参与策略执行。
- validation: 时间切分（禁止打乱、边界不重叠）
- leakage_checks: 前缀因果断言（信号只能用 ≤t 数据）
- comparison: 比较一致性核对 + 样本外重复使用标注

口径与检查能力边界见 docs/GATE3_EVALUATION.md。
"""
from quantworkbench.evaluation import validation, leakage_checks, comparison

__all__ = ["validation", "leakage_checks", "comparison"]
