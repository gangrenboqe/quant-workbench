"""leakage_checks.py —— 数据泄漏检查（规范 9.2/9.3，Gate 3）。

核心检查：前缀因果断言。
把数据逐步截断到前 i 个交易日，诚实策略在截断数据上产出的信号，必须与
全量数据上「日期落在该前缀内」的信号完全一致。若某策略用了 t 日之后的
数据（未来函数），截断后信号会变——第一个出现分歧的前缀长度就是证据。

检查能力边界（规范 9.3：不得声称能发现所有形式的泄漏）：
1. 能发现：信号依赖未来价格/未来行（如 CheatStrategy 用 t+1 收盘）。
2. 发现不了：
   - 泄漏发生在特征标准化/参数选择等「策略外部」的环节；
   - 用了 t 日盘中数据决定 t 日收盘信号（本框架只有日线，无盘中概念）；
   - 全样本统计量泄漏（如用全区间均值归一化，但截断后数值恰好不变）；
   - 幸存者偏差、数据集构造偏差——属于数据层问题，不在信号层检查范围。
3. 引擎侧兜底（非本模块）：即使策略作弊，成交也只发生在 t+1 开盘，
   未来收盘价拿不到定价权。
"""


def first_causality_divergence(strategy_cls, params, dates, closes):
    """返回第一个「截断后信号与全量不一致」的前缀长度；全部一致返回 None。

    strategy_cls: StrategyBase 子类；params: 参数 dict 或 None；
    dates/closes: 升序等长列表。
    """
    full = strategy_cls(params).generate_signals(dates, closes)
    full_keys = [(s.date, s.action) for s in full]
    for i in range(1, len(dates) + 1):
        sub = strategy_cls(params).generate_signals(dates[:i], closes[:i])
        sub_keys = [(s.date, s.action) for s in sub]
        allowed = set(dates[:i])
        expect = [k for k in full_keys if k[0] in allowed]
        if sub_keys != expect:
            return i
    return None


def check_strategy_causality(strategy_cls, params, dates, closes):
    """给出结构化结论（CLI/报告用）。"""
    i = first_causality_divergence(strategy_cls, params, dates, closes)
    if i is None:
        return {
            "passed": True,
            "first_divergence_prefix": None,
            "message": "前缀因果断言通过：%d 个交易日逐段截断，信号均只依赖 ≤t 数据"
                       % len(dates),
            "boundary": CAUSALITY_BOUNDARY,
        }
    return {
        "passed": False,
        "first_divergence_prefix": i,
        "message": "疑似未来数据泄漏：截断到前 %d 个交易日时信号发生变化"
                   "（第 %s 日信号依赖了其后数据）" % (i, dates[i - 1]),
        "boundary": CAUSALITY_BOUNDARY,
    }


CAUSALITY_BOUNDARY = (
    "能力边界：本检查只覆盖『信号层用未来行情』这一种泄漏；参数选择、特征构造、"
    "数据集筛选等环节的泄漏需人工审查，不能声称已发现所有泄漏形式。")
