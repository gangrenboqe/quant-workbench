# DATA_DICTIONARY.md —— 数据字典（59 号工单 B3）

> 覆盖 `data/database/quant.db` 全部 9 张表。schema 定义源：`src/quantworkbench/database.py`。
> 🔴 **价格与金额一律是十进制字符串**（如 `"100.15"`），不是浮点——计算用 `Decimal` 转，落库前 quantize 10 位。
> 时间戳：`created_at` / `imported_at` / `detected_at` 为 UTC ISO8601（`YYYY-MM-DDTHH:MM:SSZ`）。

## 1. schema_meta —— 库版本

| 字段 | 类型 | 可空 | 含义 |
|---|---|---|---|
| key | TEXT PK | 否 | 元数据键（当前仅 `schema_version`） |
| value | TEXT | 否 | 值（当前 `2`：daily_bars 唯一键三字段规范版，见 §4） |

## 2. instruments —— 标的

| 字段 | 类型 | 可空 | 约束/含义 |
|---|---|---|---|
| id | INTEGER PK AUTOINC | 否 | 主键（daily_bars 外键引用） |
| symbol | TEXT | 否 | **UNIQUE**，标的代码（如 `DEMO_A`） |
| name | TEXT | 是 | 名称 |
| asset_type | TEXT | 否 | 默认 `equity` |
| market | TEXT | 是 | 市场（如 `CN`） |
| currency | TEXT | 是 | 币种（如 `CNY`） |
| created_at | TEXT | 否 | 创建时间 |

⚠️ P1 坑：`INSERT OR IGNORE` 未插入时 `lastrowid` 是上一条的 id——取 id 必须**先 SELECT 再 INSERT**。

## 3. datasets —— 数据集

| 字段 | 类型 | 可空 | 约束/含义 |
|---|---|---|---|
| id | INTEGER PK AUTOINC | 否 | 主键（daily_bars / quality_issues 外键） |
| dataset_name | TEXT | 否 | 名称（默认取文件名） |
| source_name | TEXT | 否 | 来源名（`generated` / 官网名等） |
| source_reference | TEXT | 是 | 来源引用（URL / 文件名；未显式传入时默认记原始文件名） |
| source_file | TEXT | 是 | **原始 CSV 文件名**（导入强制记录，重导入时回填缺失值） |
| frequency | TEXT | 否 | 频率，默认 `1d` |
| adjustment_basis | TEXT | 否 | 复权口径：`unknown` / `forward` / `backward`（回测假设文档第 1 条） |
| start_date / end_date | TEXT | 是 | 数据区间（YYYY-MM-DD） |
| row_count | INTEGER | 否 | 行数，默认 0 |
| imported_at | TEXT | 否 | 导入时间 |
| checksum | TEXT | 是 | 文件内容哈希——**重复导入按它复用 dataset_id**（P1 坑 3） |

## 4. daily_bars —— 日线行情

| 字段 | 类型 | 可空 | 约束/含义 |
|---|---|---|---|
| id | INTEGER PK AUTOINC | 否 | 主键 |
| instrument_id | INTEGER | 否 | → instruments.id |
| trade_date | TEXT | 否 | 交易日 YYYY-MM-DD |
| open / high / low / close | TEXT | 否 | **十进制字符串**价格；OHLC 逻辑由质量检查把关（high ≥ max(open,close) 等） |
| volume | TEXT | 否 | 成交量字符串（非负，检查覆盖） |
| adjusted_close | TEXT | 是 | 复权收盘价（当前未填） |
| dataset_id | INTEGER | 否 | → datasets.id |
| UNIQUE | | | `(dataset_id, instrument_id, trade_date)` —— **12-03 用户裁决**：支持多数据源/复权口径/版本并存比较 |

索引：`(dataset_id, trade_date)`、`(instrument_id, trade_date)`。

导入冲突策略（绝不静默覆盖）：
- 同 dataset 重复导入（文件 checksum 相同 → 复用 dataset_id）：值相同的行幂等跳过；
- 同 dataset + 同标的 + 同日期但值不同：保留既有行，记 `quality_issues
  (import_value_conflict, error, line:N)`，返回 `conflicts` 计数；
- 不同 dataset 的同日行情：**允许并存**（三字段键核心语义）。

历史库迁移：`init_db` 检测唯一键非上述规范（含两字段旧键、三字段旧顺序）自动重建
daily_bars，**重建前备份库文件为 `<db>.bak-YYYYMMDD`**（已存在不覆盖）。

## 5. backtest_runs —— 回测运行记录

| 字段 | 类型 | 可空 | 约束/含义 |
|---|---|---|---|
| run_id | TEXT PK | 否 | 12 位 hex（uuid4），**新 run 新 id，不覆盖** |
| strategy_name / strategy_version | TEXT | 否 | 策略名与版本（如 `moving_average` / `1.0`） |
| dataset_id | INTEGER | 是 | → datasets.id；**engine 入口强制显式指定**（缺失报错，禁止跨 dataset 混行情） |
| start_date / end_date | TEXT | 是 | 实际回测区间（Gate 3 切分后为段边界） |
| initial_cash | TEXT | 否 | 初始资金（十进制字符串） |
| commission_rate / slippage_rate | TEXT | 否 | 费率/滑点（十进制字符串，非负） |
| position_limit | TEXT | 否 | 仓位上限 (0,1] |
| config_json | TEXT | 否 | **全参数 JSON**（含 dataset_checksum、range_start/range_end 切分区间、signal_rule、software_version）——可复现与比较一致性的依据 |
| created_at | TEXT | 否 | UTC 时间 |
| status | TEXT | 否 | `created` → `completed`（失败回滚不留行） |
| result_checksum | TEXT | 是 | **结果摘要 sha256**——相同输入+代码+参数应得到相同值（`test_same_input_same_checksum`） |

## 6. orders_simulated —— 模拟订单

| 字段 | 类型 | 可空 | 约束/含义 |
|---|---|---|---|
| id | INTEGER PK AUTOINC | 否 | 主键 |
| run_id | TEXT | 否 | → backtest_runs.run_id（索引） |
| trade_date | TEXT | 否 | **执行日**（=信号日 t+1；信号日不落库） |
| symbol | TEXT | 否 | 标的 |
| side | TEXT | 否 | `buy` / `sell` |
| requested_quantity | TEXT | 否 | 请求数量（十进制字符串，整股） |
| filled_quantity | TEXT | 否 | 成交数量（拒绝单与请求同值，供对照） |
| reference_price | TEXT | 否 | 参考价 = 执行日开盘价 |
| fill_price | TEXT | 是 | 成交价 = 参考价 ± 滑点（拒绝单为 NULL） |
| commission / slippage_cost | TEXT | 是 | 手续费 / 滑点成本（拒绝单为 NULL） |
| status | TEXT | 否 | `filled` / `rejected` |
| reject_reason | TEXT | 是 | `insufficient_cash\|原因` / `position_limit_reached\|原因` / `no_position\|原因` —— **所有拒绝必须记录** |

## 7. portfolio_snapshots —— 逐日组合快照

| 字段 | 类型 | 可空 | 约束/含义 |
|---|---|---|---|
| id | INTEGER PK AUTOINC | 否 | 主键 |
| run_id | TEXT | 否 | → backtest_runs.run_id（索引） |
| trade_date | TEXT | 否 | 快照日；**UNIQUE (run_id, trade_date)** |
| cash | TEXT | 否 | 现金（十进制字符串，≥0） |
| market_value | TEXT | 否 | 持仓市值 |
| total_equity | TEXT | 否 | 总权益 = cash + market_value（指标计算输入） |
| daily_return | TEXT | 是 | 日收益率（首日或前日净值为零时 NULL——不伪造 0） |
| position_quantity | TEXT | 否 | 收盘持仓股数（默认 `"0"`） |

## 8. metrics —— 指标

| 字段 | 类型 | 可空 | 约束/含义 |
|---|---|---|---|
| id | INTEGER PK AUTOINC | 否 | 主键 |
| run_id | TEXT | 否 | → backtest_runs.run_id |
| metric_name | TEXT | 否 | 11 项之一（见 BACKTEST_ASSUMPTIONS.md 第 12 节口径表）；UNIQUE (run_id, metric_name) |
| metric_value | TEXT | 是 | 值（十进制字符串）；**不可计算时为 NULL，绝不伪造 0** |
| metric_status | TEXT | 否 | 默认 `ok`；不可计算为 `not_computable`（样本不足/零方差/零净值） |
| note | TEXT | 是 | 口径说明（如"无风险利率=0 首版固定"） |

## 9. quality_issues —— 质量问题

| 字段 | 类型 | 可空 | 约束/含义 |
|---|---|---|---|
| id | INTEGER PK AUTOINC | 否 | 主键 |
| dataset_id | INTEGER | 否 | → datasets.id（索引） |
| symbol | TEXT | 是 | 涉事标的（表级问题为 NULL） |
| trade_date | TEXT | 是 | 涉事日期 |
| issue_type | TEXT | 否 | 12 类之一（duplicate_row / ohlc_logic / negative_volume / extreme_change / ...） |
| severity | TEXT | 否 | `error` / `warning` / `pending` |
| description | TEXT | 否 | 人话描述 |
| row_ref | TEXT | 是 | 源文件行引用（可追溯） |
| detected_at | TEXT | 否 | 检出时间 |

---
v1.0 · 2026-12-03 · Trae 应聘线（59 号工单 B3）。表结构变更必须同步本文件。
v1.1 · 2026-12-03 · 12-03 用户裁决落档：daily_bars 唯一键 = (dataset_id, instrument_id,
trade_date)（schema v2）；导入值冲突显式记录不覆盖；回测强制 dataset_id；
迁移前自动备份 quant.db；config_json 增记切分区间。
