# PENDING_MIGRATIONS.md —— 待办 schema 迁移登记

> 原则（12-03 用户裁决）：不为单个约束立即冒险迁库；待下一次正常 schema
> migration 窗口一并完成。本文件是唯一登记处，执行一条勾销一条并留证据。

## P-1 `backtest_runs.dataset_id` → NOT NULL

- **状态**：登记，未执行（用户明确：不迁 quant.db）。
- **现状**：`daily_bars` 唯一键已迁至三字段（schema v2，quant.db 已生效，
  备份 `data/database/quant.db.bak-20261203`）。`backtest_runs.dataset_id`
  列在 SQLite 中仍可空；当前由 `backtest/engine.py` 入口强制校验
  （`dataset_id is None` → ValueError）+ 测试 `test_rule4_backtest_requires_dataset_id`
  覆盖，属应用层约束，非库级约束。
- **动机**：把「回测必须绑定数据集」从代码约定升级为库级硬约束。
- **执行规程（七步，逐条留证据）**：
  1. **备份库**：复制为 `<db>.bak-YYYYMMDD`（已存在不覆盖），记录大小与 sha256。
  2. **检查历史数据**：`SELECT COUNT(*) FROM backtest_runs WHERE dataset_id IS NULL`。
  3. **有 NULL 则隔离处理**：把这些行移入 `backtest_runs_orphan` 隔离表并记录，
     ⛔ 不擅自填充猜测来源（宁可隔离留痕，不可伪造血缘）。
  4. **重建表加 NOT NULL**：SQLite 不能 ALTER 列约束——新表
     `dataset_id INTEGER NOT NULL REFERENCES datasets(id)`，照搬数据，DROP 旧表，
     RENAME，全程单事务（session() 语义）。
  5. **核对外键与索引**：`PRAGMA foreign_key_check` 零输出；
     相关索引重建；`PRAGMA integrity_check` = ok。
  6. **行数一致**：迁移前后 `COUNT(*)` 相等（或差额恰等于第 3 步隔离数）。
  7. **验证约束生效**：直接 `INSERT ... dataset_id=NULL` 必须抛
     `sqlite3.IntegrityError`（测试用例断言）。
- **SCHEMA_VERSION**：执行时 2 → 3，并同步 `docs/DATA_DICTIONARY.md` §5。

## 备注

- 本文件由 12-03 裁决产生；engine 入口校验在迁移完成前**保持现状不放松**。
- 下一次迁库窗口（如 Gate 4 报告字段、真实行情接入引入的新列）应顺带执行 P-1，
  避免为单条约束专门冒险。
