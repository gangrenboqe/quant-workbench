# quant-workbench

**本地优先的量化工作台**：数据质量检查 → 防泄漏回测 → 机器学习实验。
**零第三方依赖**（只用 Python 标准库）。

> 这是个人项目。核心不是"策略能赚钱"，而是**每一处结论都能被机器重新验一遍**。

---

## 一、它解决什么问题

做量化实验最容易出的不是"策略不行"，而是**"结论是假的"**——因为数据或切分漏了东西，
你看到的 78% 其实含未来信息。quant-workbench 把这类事故做成了**可执行的检查**：

| 层 | 做什么 | 在哪 |
|---|---|---|
| **数据质量** | 缺失值、重复行、异常值、时间序列连续性、脏数据检出 | `src/quantworkbench/data_quality.py` |
| **导入与版本** | CSV → SQLite，校验和、来源、行数、起止日期全部入库可查 | `src/quantworkbench/data_import.py` · `database.py` |
| **回测** | 信号 t 日收盘生成、t+1 开盘执行；含手续费与滑点 | `src/quantworkbench/backtest/` |
| **防泄漏** | 标签窗口跨段必须剔除；标准化只用训练段统计量；超参只在中段选 | `src/quantworkbench/evaluation/leakage_checks.py` |
| **机器学习** | 6 个时序特征 + 逻辑回归 + 多数类基准对照 | `src/quantworkbench/ml/` |

---

## 二、可验证的证据（都是机器跑出来的，不是作者自述）

### 1️⃣ 测试全部由机器跑，每次 push 重跑

```
133 passed, 3 skipped
```

CI 在 **Python 3.11 / 3.12 / 3.13 × Ubuntu / Windows** 上跑（见下方徽章区）。
README 里出现的每个数字都由 CI 复核，**不接受"相信我"**。

### 2️⃣ 防泄漏是被测试盯着的，不是写在文档里的

`src/quantworkbench/ml/dataset.py` 里三个关键不变量，各有测试盯着：

| 不变量 | 实现在哪 | 测试 |
|---|---|---|
| embargo 后段内跨界数必须为 0 | `embargo_sample_idxs` / `count_label_spillover` | `tests/test_ml.py::TestEmbargo` |
| 标签窗口伸进下一段的样本必须剔除 | `make_labels` + `embargo_sample_idxs` | `tests/test_ml.py::TestEmbargo` |
| 标准化只用 train 段统计量 | `experiments.py` | `tests/test_ml.py::TestStandardizer` |

### 3️⃣ 模型结果必须赢过"多数类基准"才算数

`ml/experiments.py` 里每个实验都同时跑逻辑回归和**多数类基准**（把训练段的多数标签当预测）。
**如果模型赢不了基准，结果就是没信息**——这条也写成断言。

### 4️⃣ 确定性实现，结果可复现

逻辑回归用**零初始化 + 批量梯度下降**，**没有随机性**（`SEED = 0`，种子仅登记不参与随机）。
同一份数据跑两次，结果逐位相同。

### 5️⃣ 中性区间不强行二分类

收益率落在 `|r| < 0.5%` 的样本**直接丢弃**（`ml/dataset.py`），不硬塞成涨或跌。
序列末尾 H 行没有未来数据 → **不虚构标签**。

---

## 三、机器学习部分到底做了什么

**特征**（6 个，全部在 t 日收盘后可得，`ml/features.py`）：

| 特征 | 定义 |
|---|---|
| `ret_1` | 近 1 日收益 `close[t]/close[t-1]-1` |
| `ma_diff` | 均线差 `(SMA5-SMA20)/SMA20` |
| `vola_20` | 近 20 日日收益样本标准差 |
| `vol_chg` | 量能变化 `volume[t]/mean(volume[t-5:t])-1` |
| `mom_10` | 10 日动量 `close[t]/close[t-10]-1` |
| `pos_60` | 60 日收盘区间位置 `(close[t]-min)/(max-min)` |

窗口不足 → 该特征为 `None`，**不填充、不伪造**。

**标签**：未来 5 个交易日收益 `close[t+5]/close[t]-1`（H=5）。
特征窗口止于 t，标签窗口 t+1..t+5 —— **两者不重叠**；共享的 `close[t]` 是 t 日已收盘的已知信息。

**切分**：按日期区间切 train / validate / test。
**标准化**：只用 train 段统计量，validate/test 复用同一组。
**超参**（lr / 迭代数 / L2）：只在 train 训练、validate 选择，**test 只评估一次**。

---

## 四、怎么跑

```bash
git clone https://github.com/gangrenboqe/quant-workbench.git
cd quant-workbench

# 跑全部测试
python -m pip install pytest
PYTHONPATH=src python -m pytest tests -q

# 生成演示行情（不联网，纯合成）
PYTHONPATH=src python -m quantworkbench.cli gen-demo
PYTHONPATH=src python -m quantworkbench.cli init
PYTHONPATH=src python -m quantworkbench.cli import-csv --csv data/fixtures/demo_normal.csv --name demo_normal

# 看可用的命令
PYTHONPATH=src python -m quantworkbench.cli --help
```

---

## 五、边界（请先读这一节）

| 项 | 说明 |
|---|---|
| ⛔ **不含真实行情数据** | 公开仓只有 `data/fixtures/` 里的**合成**演示数据。真实行情是本地私有数据，不随仓分发 |
| ⛔ **不是可盈利策略** | 这是**实验与验证框架**，不是"能赚钱的策略"。任何收益结论都不构成投资建议 |
| ⚠️ **3 项测试会跳过** | `tests/test_ml.py::TestEmbargoRealData` 需要本地真实数据集 `real_sh600519`，没有时整类跳过。**embargo 算法本身的不变量由上面那个 `TestEmbargo` 用合成日期覆盖**（不依赖任何真实数据） |
| ⚠️ **Windows / macOS / Linux 行为一致** | 时间边界与切分全部用日期区间，不依赖时区 |
| ⚠️ **Python ≥ 3.11** | 用了 `Decimal`、match 语句与新式类型标注 |

---

## 六、目录

```
quant-workbench/
├── src/quantworkbench/
│   ├── ml/            features.py · dataset.py · experiments.py
│   ├── backtest/      engine.py · execution.py · metrics.py · portfolio.py
│   ├── evaluation/    validation.py · comparison.py · leakage_checks.py
│   ├── strategies/    策略实现
│   ├── data_import.py · data_quality.py · database.py · demo_data.py
│   └── cli.py
├── tests/             7 个测试文件（133 项）
├── docs/              规格、实现计划、环境审计
├── evidence/          独立复核产物（含 demo 数据库）
├── outputs/           实验结果与图表
└── data/fixtures/     合成演示数据（非真实行情）
```

---

## 七、许可

**PolyForm Noncommercial License 1.0.0** —— 可读、可跑、可学，**不得用于商业目的**。
