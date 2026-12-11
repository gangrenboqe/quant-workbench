# Gate 3 冒烟证据清单

> 归档依据：2026-12-03 用户裁决——保留证据，但移出正式数据目录，防止被回测默认读取。
> 本目录内文件**只作证据**，不是运行数据：正式数据库在 `data/database/quant.db`，正式 fixture 在 `data/fixtures/`。

## smoke_p3.db

- **用途**：证明三字段唯一键下的导入语义与回测溯源——同文件二次导入幂等（dataset_reused=true / inserted=0 / skipped=260 / conflicts=0）；不同 dataset 同 symbol 同日行情并存（dataset1 close=100.35 / dataset2 close=100.80）；run 记录含 dataset_id 与 checksum。
- **生成时间**：2026-12-03（Gate 3 实施会话 CLI 冒烟）
- **对应测试**：`tests/test_p3.py`（导入规则组 + 并存/冲突用例）
- **SHA-256**：`7977d33e1ef661cba41f724477ea6ac0b50d77d92704df7b1859e3272a7e4857`
- **大小**：315,392 B
- **数据性质**：全部为程序生成的合成行情（demo 数据），**不含真实行情、不含个人信息**。

## coexist_src2.csv

- **用途**：与 `demo_normal.csv` 同 symbol 同日但收盘价不同的第二数据源样例，实证「不同 dataset 的同日行情允许并存」这条用户裁决规则。
- **生成时间**：2026-12-03
- **对应测试**：`tests/test_p3.py` 并存用例；CLI `import-csv` 冒烟
- **SHA-256**：`5c30133c4a15aa7bfeda608e2bcb499bdef5563a42f5dbde38a0209f4c3c536d`
- **大小**：313 B
- **数据性质**：合成数据，**不含真实行情、不含个人信息**。

## 复核方式

```bash
python -c "import hashlib,sys; print(hashlib.sha256(open(sys.argv[1],'rb').read()).hexdigest())" evidence/gate3/smoke_p3.db
```
或用任意 SQLite 工具打开 smoke_p3.db，核对 `daily_bars` 的 `UNIQUE (dataset_id, instrument_id, trade_date)` 与并存行。
