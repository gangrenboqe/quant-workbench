# LQRW 数据质量检查演示报告（run-demo 自动生成）

> 生成时间：2026-12-03T12:09:35
> 数据来源：脚本生成的三组测试 CSV（`data/fixtures/`），**不联网**
> 数据库：<项目根>
> 复现：`python -m quantworkbench.cli run-demo`

## 一、导入概况

| 数据集 | dataset_id | 解析成功 | 新增行 | 重复跳过 | 解析期问题 | sha256(前12) |
|---|---|---|---|---|---|---|
| demo_normal | 1 | 260 | 0 | 260 | 0 | `6dc96f0cd191` |
| demo_dirty | 2 | 117 | 0 | 117 | 4 | `c915ad8820ed` |
| demo_extreme | 3 | 90 | 0 | 90 | 0 | `353a362fb1a8` |

## 二、质检结果分类（格式错误 / 业务异常 / 待人工确认）

### demo_normal（格式错误 0 / 业务异常 0 / 待人工确认 2）

**待人工确认（不判错）**

- [pending] missing_trading_day DEMO_A :: 未配置交易日历，缺失交易日无法判定，需人工确认
- [pending] adjustment_basis_mixed  :: 数据集 demo_normal 复权口径为 unknown，是否复权无法判定，需人工确认

### demo_dirty（格式错误 4 / 业务异常 7 / 待人工确认 2）

**格式错误（解析层，定位到文件行）**

- [error] bad_number line:12 :: open 无法解析为数值: ''
- [error] bad_number line:22 :: volume 无法解析为数值: ''
- [error] bad_date line:72 :: 日期无法解析: '2025-13-45'
- [error] bad_number line:82 :: close 无法解析为数值: 'N/A'

**业务异常（库内规则）**

- [warning] date_out_of_order DEMO_B 2025-04-11 bar_id:290 :: 交易日期逆序：2025-04-11 在文件中出现在 2025-04-14 之前（文件行序 bar_id:289 → 290）
- [error] high_below_lows DEMO_B 2025-04-25 bar_id:299 :: high(1.00) 小于 open/close/low 的最大值
- [error] low_above_highs DEMO_B 2025-04-25 bar_id:299 :: low(99.00) 大于 open/close/high 的最小值
- [error] non_positive_price DEMO_B 2025-05-09 bar_id:309 :: close 价格非正数: 0.00
- [error] low_above_highs DEMO_B 2025-05-09 bar_id:309 :: low(56.36) 大于 open/close/high 的最小值
- [warning] extreme_price_change DEMO_B 2025-05-09 bar_id:309 :: 单日涨跌幅 100.00% 超过阈值 35%，已标记未删除
- [error] negative_volume DEMO_B 2025-05-23 bar_id:319 :: 成交量为负: -500

**待人工确认（不判错）**

- [pending] missing_trading_day DEMO_B :: 未配置交易日历，缺失交易日无法判定，需人工确认
- [pending] adjustment_basis_mixed  :: 数据集 demo_dirty 复权口径为 unknown，是否复权无法判定，需人工确认

### demo_extreme（格式错误 0 / 业务异常 4 / 待人工确认 2）

**业务异常（库内规则）**

- [warning] extreme_price_change DEMO_C 2025-06-23 bar_id:393 :: 单日涨跌幅 45.00% 超过阈值 35%，已标记未删除
- [warning] extreme_price_change DEMO_C 2025-07-28 bar_id:418 :: 单日涨跌幅 55.00% 超过阈值 35%，已标记未删除
- [warning] extreme_price_change DEMO_C 2025-09-08 bar_id:448 :: 单日涨跌幅 55.00% 超过阈值 35%，已标记未删除
- [warning] extreme_price_change DEMO_C 2025-09-09 bar_id:449 :: 单日涨跌幅 104.28% 超过阈值 35%，已标记未删除

**待人工确认（不判错）**

- [pending] missing_trading_day DEMO_C :: 未配置交易日历，缺失交易日无法判定，需人工确认
- [pending] adjustment_basis_mixed  :: 数据集 demo_extreme 复权口径为 unknown，是否复权无法判定，需人工确认

## 三、回测摘要（数据集 demo_normal，初始资金 100000，手续费 0.0005，滑点 0.0005，仓位上限 1）

| 策略 | run_id | result_checksum(前12) | 成交 | 拒绝 | 信号作废 | 期末权益 |
|---|---|---|---|---|---|---|
| buy_hold | `e4d91e48bab9` | `0acd4ac12416` | 1 | 0 | 0 | 93660.4899287200 |
| moving_average | `dd1ae65d92f4` | `935765af4d6f` | 13 | 0 | 0 | 96181.5527254450 |
| momentum | `ecfd546ff743` | `8795c0c7370f` | 27 | 0 | 0 | 93089.3990968725 |

### 关键指标

| 策略 | 累计收益 | 年化收益 | 年化波动 | 最大回撤 | Sharpe | 基准收益 | 超额收益 |
|---|---|---|---|---|---|---|---|
| buy_hold | -0.0634 | -0.0617 | 0.2195 | 0.2537 | -0.2813 | -0.0601 | -0.0033 |
| moving_average | -0.0382 | -0.0372 | 0.1397 | 0.1838 | -0.2661 | -0.0601 | 0.0219 |
| momentum | -0.0691 | -0.0673 | 0.1321 | 0.1493 | -0.5095 | -0.0601 | -0.0090 |

## 四、追溯链

- 数据集 → 原始文件名 + sha256：`datasets.source_file / checksum`
- 回测 → 全部参数：`backtest_runs.config_json`；结果摘要：`result_checksum`
- 订单/净值/指标：`orders_simulated / portfolio_snapshots / metrics`（按 run_id）
- 指标口径与回测假设：`docs/BACKTEST_ASSUMPTIONS.md`；字段定义：`docs/DATA_DICTIONARY.md`

> ⚠️ 回测为简化模拟（t+1 开盘成交、固定比例成本），不是真实交易系统。
