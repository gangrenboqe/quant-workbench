# GATE3_EVALUATION.md —— 样本外验证与评估纪律（Gate 3，12-03 批准）

> 模块：`src/quantworkbench/evaluation/`（**只读回测结果与行情，不参与策略执行**）。
> CLI：`python -m quantworkbench.cli evaluate <strategy> --dataset-id N [...]`
> 对应规范 LQRW_IMPLEMENTATION_SPEC.md 第 9 节。

## 1. 时间切分规则（validation.py）

- 切分**只按时间顺序**：train 在前、validate 居中、test（样本外）在最后。
- **禁止随机打乱时间序列**：输入日期必须严格升序且无重复，否则直接报错
  （`make_split` 抛 ValueError；`time_split` 抛 SplitError）。
- 边界明确且不重叠：`train_end < validate_start`，`validate_end < test_start`；
  三段并起来等于全区间（无空洞）。
- 切分点参数化：`train_ratio` / `validate_ratio`（默认 0.7 / 0.15），
  `validate_ratio=0` 可不留验证段（边界为 None）；每段最少交易日数 `min_each` 可配。
- 统一实现（12-03 用户裁决，见第 7 节）：规则只在正式 API `make_split /
  validate_split / split_dates` 里实现一份；`time_split / check_split /
  segment_dates / Split` 是薄适配层（B4 签名），只做 dict ↔ namedtuple、
  抛错 ↔ 问题列表的转换，内部全部委托正式实现。等价性由
  `tests/test_validation_equivalence.py` 回归。

## 2. 样本外纪律

- 策略参数**只能按 train 区间选定**；test 区间仅用于最终评估。
  `evaluate` 命令不做任何参数搜索——它用你传入的参数分别跑 train 段与 test 段。
- 切分逻辑保证调参看不到 test 区间：`run_backtest(..., start_date, end_date)`
  只加载区间内日线（`config_json.range_start/range_end` 落库可追溯）。
- **样本外成绩不可反复调参**：`comparison.oos_reuse_report` 统计同一
  dataset + 策略 + test 区间上的历史 run 参数组数；
  出现 >1 组不同参数即提示「样本外已被用于调参，不再可信，需另取更晚区间」。
  同参数重跑（幂等验证）不算调参，不误报。
- 机制边界：这是**计数标注，不是硬阻断**——它只能看到落库的 run；
  在库外改参、换数据集绕过记录的行为检测不到。

## 3. 比较一致性前提（comparison.py）

两次 run 只有在以下条件全部一致时才允许比较，否则 `assert_comparable`
拒绝并列出差异：

| 核对项 | 来源 |
|---|---|
| dataset_id（且 dataset_checksum 相同） | backtest_runs / config_json |
| 回测区间 start_date~end_date（= 切分边界） | backtest_runs |
| initial_cash / commission_rate / slippage_rate / position_limit | backtest_runs |
| trading_days | config_json |

策略名与策略参数**允许**不同（这正是比较对象）。
CLI `compare-runs` 已接入该核对：不一致时打印差异并返回退出码 2。

## 4. 数据泄漏检查（leakage_checks.py）

- 核心方法：**前缀因果断言**——把数据逐段截断到前 i 个交易日，
  诚实策略在截断数据上的信号必须与全量数据中该前缀内的信号完全一致；
  若策略用了 t 日之后的数据，截断后信号会变，返回第一个分歧前缀长度。
- 样例：`tests/test_p2_extra.CheatStrategy`（t 日信号偷看 t+1 收盘价）
  被该检查拦住；三个登记策略全部通过。
- 🔴 **检查能力边界**（规范 9.3，不得夸大）：
  1. 只覆盖「信号层用未来行情」这一种泄漏形式；
  2. 发现不了：策略外环节（参数选择、特征标准化、标签构造）的泄漏、
     日线粒度下的盘中数据泄漏、截断后数值恰好不变的全样本统计量泄漏、
     幸存者偏差与数据集构造偏差；
  3. 引擎侧兜底（非本模块职责）：即使策略作弊，成交也只发生在 t+1 开盘，
     未来收盘价拿不到定价权。
- 不能声称自动检查能够发现所有形式的数据泄漏。

## 5. API 归属与兼容性（12-03 用户裁决）

| 层 | 符号 | 地位 | 归属 |
|---|---|---|---|
| 正式 API（唯一实现） | `make_split` / `validate_split` / `split_dates` / `in_range` / `SplitError` | 全部切分与校验规则只在这里实现一次 | **LQRW 主实现会话** |
| 兼容入口（薄适配层） | `time_split` / `check_split` / `segment_dates` / `Split` | 仅做数据结构转换（dict ↔ namedtuple、抛错 ↔ 问题列表），零规则复制 | 供 B4 骨架测试使用 |

归属规则（写死）：
1. **核心验证 API 归 LQRW 主实现会话**；其他会话需要不同签名/返回形态时，
   **只能通过适配层扩展**（委托正式实现），**不得另建验证规则**。
2. `tests/test_validation.py`（B4 骨架测试）保留不删；它断言的兼容入口行为
   即适配层的验收面。
3. 等价性回归：`tests/test_validation_equivalence.py` 断言两套 API 对同一输入
   （5 组合法比例 × 边界与分段一致、7 组非法输入 × 异常类型与消息逐字一致、
   无验证段边界 × 自检问题列表一致）。适配层若漂移规则，该文件必红。
4. 异常类型统一为 `SplitError`（`ValueError` 子类）——两套 API 抛同一类型，
   按 `ValueError` 断言的既有测试（test_p3）与按 `SplitError` 断言的 B4 测试
   同时成立。

## 6. 数据集范围（12-03 用户裁决，与 Gate 1/2 联动）

- `daily_bars` 唯一键 = `(dataset_id, instrument_id, trade_date)`：
  不同数据集的同日行情允许并存（多数据源/复权口径/版本比较的基础）。
- 回测必须显式指定 dataset_id，缺失报错，绝不跨 dataset 混行情。
- 同 dataset 值冲突不静默覆盖：保留既有行 + `import_value_conflict` 记录 + 计数上报。

## 7. CLI 用法

```text
python -m quantworkbench.cli evaluate moving_average --dataset-id 1 ^
    --params short_window=5 long_window=20 --train-ratio 0.7 --validate-ratio 0.15
```

输出：切分边界 → 前缀因果泄漏检查（train 段）→ 样本内/样本外两次 run →
指标对比表 → 样本外重复使用提示。泄漏检查未通过时终止评估（退出码 3）。

---

v1.0 · 2026-12-03 · Gate 3 交付（evaluation 模块 + CLI evaluate + 108 项测试全绿）。
v1.1 · 2026-12-03 · 用户裁决落档：Validation API 统一——正式实现 make_split 系，
B4 签名降为薄适配层（零规则复制），归属规则见第 5 节；等价性测试
`tests/test_validation_equivalence.py`；`backtest_runs.dataset_id NOT NULL` 登记至
`docs/PENDING_MIGRATIONS.md` P-1（暂不迁库）。
