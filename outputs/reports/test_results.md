# LQRW 测试结果报告

> 运行时间：2026-12-03
> 解释器：`C:\Users\USER\AppData\Local\Programs\Python\Python311\python.exe`（3.11）
> 命令：`python -m unittest discover -s tests`
> 工作目录：`<项目根>
> PYTHONPATH：`src`

## 汇总

```
Ran 108 tests in 23.440s
OK
```

**108/108 全绿，无失败、无错误、无跳过。**（77 项为上轮存量 + 22 项 test_p3 +
8 项 test_validation（B4 骨架，本轮补兼容 API 后通过）+ 1 项迁移测试新增）

---

## 测试清单（按模块）

### test_p1.py（24 项）—— 数据库 / 导入 / 质检

| # | 测试 | 覆盖点 |
|---|---|---|
| 1 | test_init_creates_all_tables | 8 张表全部建好 |
| 2 | test_reinit_is_idempotent | 重复初始化幂等 |
| 3 | test_reinit_keeps_data | 重初始化不清已有数据 |
| 4 | test_unique_constraint_on_bars | (instrument_id, trade_date) 唯一 |
| 5 | test_import_normal | 正常导入 2 行 |
| 6 | test_repeat_import_no_duplicates | 重复导入 skipped=2 inserted=0 |
| 7 | test_missing_file_raises | FileNotFoundError |
| 8 | test_bad_number_is_reported | 非法数值报 parse_issues |
| 9 | test_bad_date_is_reported | 非法日期报 parse_issues |
| 10 | test_null_value_is_reported | 空值报 parse_issues |
| 11 | test_column_alias_mapping | code/date/o/h/l/c/vol 别名 |
| 12 | test_bom_utf8 | UTF-8 BOM 正常解析 |
| 13 | test_dry_run_writes_nothing | dry_run 不写库 |
| 14 | test_checksum_recorded | SHA-256 64 字符 |
| 15 | test_clean_data_has_no_errors | 干净数据无 error |
| 16 | test_duplicate_date_detected | 重复日期由唯一约束挡下 |
| 17 | test_non_positive_price_detected | 价格 ≤0 → error |
| 18 | test_high_below_lows_detected | high<max(o,c,low) → error |
| 19 | test_low_above_highs_detected | low>min(o,c,high) → error |
| 20 | test_negative_volume_detected | 负成交量 → error |
| 21 | test_extreme_change_marked_not_deleted | 极端波动标 warning 不删数据 |
| 22 | test_missing_trading_day_pending_without_calendar | 无日历 → pending |
| 23 | test_missing_trading_day_detected_with_calendar | 有日历 → error |
| 24 | test_issues_persisted | 质检结果写进 quality_issues |

### test_p2.py（37 项）—— 策略 / 回测 / 指标 / 可复现 / 异常

| # | 测试 | 覆盖点 |
|---|---|---|
| 25 | test_registry_has_three | 三策略注册 |
| 26 | test_buy_hold_first_day_signal | 首日 buy 信号 |
| 27 | test_ma_golden_cross_then_death | 金叉买入死叉卖出 |
| 28 | test_ma_short_ge_long_raises | 短≥长参数校验 |
| 29 | test_momentum_threshold_triggers | 动量阈值触发 |
| 30 | test_unknown_param_rejected | 未知参数拒绝 |
| 31 | test_unknown_strategy_rejected | 未知策略 KeyError |
| 32 | test_fill_on_next_open_not_same_day | t+1 开盘成交 |
| 33 | test_missing_next_day_no_fictitious_fill | 缺 t+1 不虚构成交 |
| 34 | test_signal_uses_only_past_close | 参考价 = t+1 开盘 ≠ t 收盘 |
| 35 | test_cash_insufficient_rejects_buy | 现金不足拒绝 |
| 36 | test_position_limit_blocks_when_room_smaller_than_one_share | 仓位上限裁剪 |
| 37 | test_sell_without_position_rejected | 无持仓卖出拒绝 |
| 38 | test_no_negative_cash | 现金不为负 |
| 39 | test_position_limit_caps | 仓位上限约束 |
| 40 | test_reject_reason_recorded_in_db | 拒绝原因落库 |
| 41 | test_higher_commission_not_better | 手续费提高结果不变差 |
| 42 | test_higher_slippage_not_better | 滑点提高结果不变差 |
| 43 | test_slippage_direction | 买贵卖便宜 |
| 44 | test_sma_values | SMA 手算对照 |
| 45 | test_cumulative_and_annual | 累计/年化收益 |
| 46 | test_max_drawdown | 最大回撤 0.25 |
| 47 | test_volatility_flat_is_none | 平坦净值 → None |
| 48 | test_sharpe_flat_is_none | 平坦 → Sharpe None |
| 49 | test_insufficient_samples | 样本不足 → None |
| 50 | test_zero_nav_no_fake_zero | 净值=0 不伪造 0 |
| 51 | test_metrics_rows_have_status | 指标 status 字段 |
| 52 | test_benchmark_equals_strategy_for_buy_hold_no_cost | 零成本 buy_hold = 基准 |
| 53 | test_same_input_same_checksum | 同参数重跑 checksum 一致 |
| 54 | test_runs_not_overwritten | 不覆盖旧 run |
| 55 | test_checksum_changes_with_params | 参数变 checksum 变 |
| 56 | test_empty_dataset_rejected | 空数据集 ValueError |
| 57 | test_single_row_no_fill | 单行无 t+1 不成交 |
| 58 | test_date_range_no_data_rejected | 不存在数据集 ValueError |
| 59 | test_db_locked_raises_clear_error | 数据库锁 OperationalError |
| 60 | test_insufficient_ma_data_no_signals | MA 数据不足无信号 |
| 61 | test_permission_error_is_valueerror_or_oserror | 损坏库 DatabaseError |

### test_p2_extra.py（16 项）—— 本轮新增

| # | 测试 | 覆盖点 |
|---|---|---|
| 62 | test_session_commits_on_success | session 正常提交 |
| 63 | test_session_rolls_back_on_exception | session 异常回滚 |
| 64 | test_session_closes_connection | session 结束连接关闭 |
| 65 | test_session_reusable_after_rollback | 回滚后可复用 |
| 66 | test_two_field_key_migrated_to_three_field / test_old_order_three_field_normalized | 旧唯一键迁移到三字段规范 + 迁移前备份 + source_file 补列（P3 轮改写） |
| 67 | test_source_file_recorded | source_file 落库 |
| 68 | test_reimport_row_count_not_zeroed | 重导入 row_count 不归零 |
| 69 | test_out_of_order_detected | 文件行序乱序检出 |
| 70 | test_adjustment_unknown_is_pending | 口径 unknown → pending |
| 71 | test_adjustment_mixed_within_dataset | 数据集内复权混用 → error |
| 72 | test_adjustment_basis_conflict_across_datasets | 跨数据集口径不一致 → warning |
| 73 | test_three_tier_commission_monotonic | MA 策略 0/0.001/0.005 单调 |
| 74 | test_slippage_three_tier_monotonic | MA 策略滑点三档单调 |
| 75 | test_honest_strategies_pass_causality_check | 诚实策略通过因果性检查 |
| 76 | test_cheat_strategy_caught | 坏策略（用未来数据）被拦住 |
| 77 | test_engine_still_executes_cheat_at_next_open | 作弊策略引擎仍 t+1 开盘成交 |

---

## 硬验收项

| 验收 | 用例 | 结果 |
|---|---|---|
| 时间规则（t→t+1 开盘成交） | test_fill_on_next_open_not_same_day, test_signal_uses_only_past_close | ✅ |
| 缺 t+1 不虚构成交 | test_missing_next_day_no_fictitious_fill, test_single_row_no_fill | ✅ |
| 成本单调（手续费/滑点升高结果不变好） | test_higher_commission_not_better, test_higher_slippage_not_better, test_three_tier_commission_monotonic, test_slippage_three_tier_monotonic | ✅ |
| 指标状态化（不伪造 0） | test_zero_nav_no_fake_zero, test_insufficient_samples, test_volatility_flat_is_none | ✅ |
| 可复现（同参数 checksum 一致） | test_same_input_same_checksum | ✅ |
| 不覆盖旧 run | test_runs_not_overwritten | ✅ |
| 未来数据检测 | test_cheat_strategy_caught, test_honest_strategies_pass_causality_check | ✅ |
| session 生命周期（commit/rollback/close） | test_session_commits_on_success, test_session_rolls_back_on_exception, test_session_closes_connection | ✅ |
| 旧库迁移 | test_two_field_key_migrated_to_three_field, test_old_order_three_field_normalized | ✅ |
| 复权口径三档 | test_adjustment_unknown_is_pending, test_adjustment_mixed_within_dataset, test_adjustment_basis_conflict_across_datasets | ✅ |

---

## run-demo 输出（最终一轮，完整）

```
== LQRW run-demo（一键演示，不联网）==
[1/5] 数据库已初始化: <项目根>
[2/5] 演示 CSV 就绪: demo_normal.csv, demo_dirty.csv, demo_extreme.csv
[3/5] 导入 demo_normal: dataset_id=1 解析 260 行 / 新增 0 / 重复跳过 260 / 解析问题 0 / sha256=6dc96f0cd191…
[3/5] 导入 demo_dirty: dataset_id=2 解析 117 行 / 新增 0 / 重复跳过 117 / 解析问题 4 / sha256=c915ad8820ed…
[3/5] 导入 demo_extreme: dataset_id=3 解析 90 行 / 新增 0 / 重复跳过 90 / 解析问题 0 / sha256=353a362fb1a8…
[4/5] 质检 demo_normal: error=0 warning=0 pending=2
[4/5] 质检 demo_dirty: error=9 warning=2 pending=2
[4/5] 质检 demo_extreme: error=0 warning=4 pending=2
[5/5] 回测 buy_hold: run_id=f182eaa50a51 checksum=eb4e7c79eb05… 期末权益=93660.4899287200 累计收益=-0.0633951007128
[5/5] 回测 moving_average: run_id=65753177b4f3 checksum=8637115f924a… 期末权益=96181.5527254450 累计收益=-0.03818447274555
[5/5] 回测 momentum: run_id=a895a9a19522 checksum=7982cb854a58… 期末权益=93089.3990968725 累计收益=-0.069106009031275
报告已写入: <项目根>
```

- 质检 error=9（demo_dirty）= 库内 5 条业务 error + 解析层 4 条格式 error，报告按
  「格式错误 / 业务异常 / 待人工确认」三分展示，全部带行定位（`line:N` / `bar_id:N`）。
- 三个 run 的 result_checksum 与本轮此前两次 run-demo 完全一致
  （eb4e7c79eb05 / 8637115f924a / 7982cb854a58），而 run_id 各不相同——
  **可复现且不覆盖旧运行**的直接实证。

## CLI 成本三档对照（验收 4，moving_average 5/20，dataset 1，滑点 0）

| commission | 期末权益 |
|---|---|
| 0 | 97444.4000000000 |
| 0.001 | 96181.5774000000 |
| 0.005 | 91312.4602500000 |

严格单调递减 ✅（单元测试 `test_three_tier_commission_monotonic` 同步覆盖）。

---

# P3 轮新增（任务一三字段键 + 任务二 Gate 3）

## test_p3.py（22 项）

| 组 | 测试 | 覆盖点 |
|---|---|---|
| 三字段键 | test_rule1_same_dataset_reimport_idempotent | 规则1：同 dataset 重复导入幂等（inserted=0, conflicts=0） |
| 三字段键 | test_rule2_different_datasets_same_day_coexist | 规则2：不同 dataset 同日行情并存 |
| 三字段键 | test_rule3_same_dataset_conflict_not_overwritten | 规则3：值冲突保留既有行 + import_value_conflict 落库 + line:3 定位 + conflicts=1 |
| 三字段键 | test_rule4_backtest_requires_dataset_id | 规则4：dataset_id=None → ValueError |
| 三字段键 | test_rule4b_no_cross_dataset_mixing | 规则4延伸：快照日期只来自指定 dataset |
| 三字段键 | test_rule5_run_records_dataset_id_and_checksum | 规则5：run 保存 dataset_id + dataset_checksum（与 datasets 表一致） |
| 切分 | test_split_ordered_no_overlap / test_boundaries_parameterized / test_bad_ratios_rejected | 边界有序不重叠、参数化、比例校验 |
| 切分 | test_unsorted_dates_rejected / test_duplicate_dates_rejected / test_insufficient_sample_rejected | 禁止打乱、拒绝重复日期、样本不足 |
| 样本外 | test_oos_run_confined_to_test_range | 样本外 run 快照全落 test 区间，切分记入 config |
| 比较 | test_compare_rejects_different_split / _different_cost / _different_dataset | 不一致拒绝比较 |
| 比较 | test_compare_allows_same_setup_different_strategy | 同数据集/切分/成本不同策略允许比较 |
| 调参纪律 | test_oos_reuse_warning_on_param_changes / test_oos_no_warning_single_param_set | 多组参数触发警告；同参数重跑不误报 |
| 泄漏 | test_honest_strategies_pass / test_cheat_strategy_caught / test_boundary_disclosed | 前缀因果断言（evaluation 复用版）拦住 CheatStrategy，边界随结果输出 |

## test_validation.py（8 项，B4 骨架既有测试）

本轮为 `evaluation/validation.py` 补 `time_split / check_split / segment_dates /
SplitError` 兼容 API 后全部通过（未删改该文件任何用例）：切分有序连续、比例精确
（60/20/20）、乱序/重复/样本不足/比例越界报 SplitError、边界自检「不在数据中」、
demo_normal 端到端。

## 实库迁移核对（quant.db）

```
迁移前: daily_bars 468 行, UNIQUE (instrument_id, trade_date)
init_db: schema_version=2, migrated=True,
         backup_file=...\data\database\quant.db.bak-20261203 (4,829,184 bytes)
迁移后: daily_bars 468 行, UNIQUE (dataset_id, instrument_id, trade_date)  ← 行数零丢失
二次 init: migrated=False, backup=None  ← 幂等
```

## CLI 冒烟（smoke_p3.db，证据已由用户移至 `evidence/gate3/`，含 manifest.md）

- `init` → schema 2、9 表 ✅
- `import-csv demo_normal` 两次 → 第二次 dataset_reused=true / inserted=0 /
  skipped_duplicate=260 / conflicts=0 ✅（规则 1）
- `import-csv coexist_src2.csv`（同 symbol+date 不同值）→ 新 dataset_id=2，
  库内 2025-01-02 两行并存（100.35 vs 100.80）✅（规则 2）
- `run-backtest` 缺 `--dataset-id` → argparse 拦截报错 ✅（规则 4）
- `evaluate moving_average --dataset-id 1`：切分 train 182 / validate 39 / test 39，
  泄漏检查通过并输出能力边界，样本内外指标对比表，样本外 run 计数 1 组参数无警告 ✅
- 改参再 `evaluate` → 「⚠ 样本外重复使用警告：同一 test 区间上已有 2 组不同参数」✅
- `compare-runs`：不同切分 → 拒绝并列出区间差异；不同 dataset → 拒绝；
  同 dataset/区间/成本不同策略 → 通过并出对比表 ✅

---

## 复现命令

```powershell
$env:PYTHONPATH = "<项目根>"
Set-Location "<项目根>"
& "C:\Users\USER\AppData\Local\Programs\Python\Python311\python.exe" -m unittest discover -s tests
& "C:\Users\USER\AppData\Local\Programs\Python\Python311\python.exe" -m quantworkbench.cli run-demo
```
