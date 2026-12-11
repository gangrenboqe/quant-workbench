# LQRW 项目进度

> 建立：2026-12-03 10:3x
> 编号说明：**P 编号**＝本人习惯的进度编号；**Gate**＝规范原文的门槛名（LQRW_IMPLEMENTATION_SPEC.md 第 17 节）。一一对应。
> 状态词严格区分：PLANNED / GENERATED / EXECUTED / TESTED / VERIFIED / BLOCKED / REJECTED

---

## 一、进度总表

| P | Gate | 阶段 | 状态 | 完成标准 | 证据位置 |
|---|---|---|---|---|---|
| **P0** | Gate 0 | 环境审计 | ✅ VERIFIED | 环境查清、路径确认、依赖方案定 | `docs/ENVIRONMENT_AUDIT.md` |
| **P1** | Gate 1 | 数据闭环 | ✅ VERIFIED | 导入→存储→质量检查→可追溯 | `outputs/reports/data_quality_demo.md` + `outputs/reports/test_results.txt`（24 项全过） |
| **P2** | Gate 2 | 回测闭环 | ✅ VERIFIED | 三策略→交易→资金→净值→指标 | `tests/test_p2.py`（37 项）· `outputs/reports/test_results.txt` · `outputs/reports/p2_demo_session.txt` · `docs/BACKTEST_ASSUMPTIONS.md` |
| **P3** | Gate 3 | 结果可信 | ✅ VERIFIED | 成本/时间规则/样本外/可复现 | `outputs/reports/p3_real_data.md` + `p3_real_results.json` + `p3_fetch_log.md`（真实行情 5 标的×501 日已入库，来源 B 腾讯接口，授权 60 号工单第二节） |
| **P4** | Gate 4 | 演示完整 | ⛔ 未开始 | 报告+图+文档+测试证据 | — |
| **P5** | Gate 5 | 机器学习 | ✅ VERIFIED | 特征/标签/切分/指标记录 | `docs/ML_EXPERIMENT.md` + `docs/工单61_终审报告_1203.md`（embargo 后跨界=0，132 项测试） | 特征/标签/切分/指标记录 | `docs/ML_EXPERIMENT.md` v1.1 + `ml_experiment_results.json`（pre-embargo 对照留档）+ `tests/test_ml.py` 18 项 |
| **P6** | Gate 6 | 接 PAG | ⛔ 未开始 | Agent 调已批准工具 | — |

⛔ 未过前一阶段不进下一阶段。

---

## 二、P0 明细（已完成）

| 项 | 结果 |
|---|---|
| Python | 3.13.14（解释器目录名 3.13.12） |
| SQLite | 3.53.1 |
| unittest / pip | 可用 / 26.1.2 |
| 虚拟环境 | 无 |
| Git | 2.55.0 |
| 磁盘 E: | 可用 74G |
| 浏览器 | Chrome + Edge |
| pandas numpy matplotlib sklearn torch scipy | **全部未安装** |
| 同名项目 | 不存在，无覆盖风险 |
| 依赖方案 | 纯标准库，Gate 1–4 不装任何东西 |

**P0 已裁决事项**：

- 项目路径 `<项目根> —— 本人 12-03 确认
- LM Studio 服务端口 1235 —— 本人 12-03 裁决（VPN 不动）；⚠️ 12-03 10:27 实测 1235 **无监听**，LM Server 尚未启动
- P1 行情数据来源 —— **待本人裁决**（脚本生成 / 联网真实 / 先 A 后 B）
- OmniRoute 的 LMStudio-Node 连接已指向 1235；PAI 与 PAG 走 20128，不直连 LM

---

## 三、P1 要做什么（等人点头）

**做**：数据库建表 → CSV 导入 → 数据质量检查（12 类规则）→ 三组测试 CSV → 追溯查询。

**验收**：能导入、能查、能定位问题位置；重复导入不产生重复行情。

**不做**：回测、策略、报告、机器学习、联网、PAG 集成。

---

## 四、每轮交付的八项

1. 本轮完成内容
2. 实际修改文件（完整路径）
3. 实际执行的测试
4. 测试结果（带输出文件位置）
5. 尚未完成内容
6. 已知问题
7. 下一步计划
8. 需要本人确认的事项

⛔ 不写"已完成""测试通过"这类没有证据的话。

---

## 五、每轮收尾必做

- 更新本文件的状态列（只写实际发生的）
- 写交接条进 `协作看板.md` 第六节（五字段）
- 把新学到的经验追加进 `智能体协作经验沉淀.md`
- 更新 `workspace/dashboard/自端AI控制台.html` 的状态

---

## 六、责任边界

- 本人：定目标、定验收标准、判断结果、批准写入联网装依赖
- AI agent：写代码、跑测试、定位失败、修实现、给证据
- 对外材料不得把实现写成本人手写或调试

---

## 七、裁决记录

### 12-03 10:34 · P1 行情数据来源

**本人裁决**：③ 先①脚本生成跑通管道，Gate 3 之后换②联网真实行情跑一遍对比。

**含义**：
- P1 到 P3 用 `scripts/generate_demo_data.py` 生成的三组测试 CSV，**不联网**
- P3 之后（需本人再批准）联网下载真实行情，跑同一套管道做对比
- ⛔ 未经新批准，Gate 3 之前不联网

### 12-03 10:5x · 项目转 Trae 技术线

**本人裁决**：LQRW 后续在 Trae 某线继续。

**交接物**：
- `projects/58_迁移工单_LQRW量化工作台转Trae_1203.md` —— 迁移工单
- `projects/给Trae_开工提示词_LQRW_P2_1203.md` —— 可直接粘贴的开工提示词

**边界**：WorkBuddy 保留技术复核与推送；Trae 做 P2 实现；写的人不审自己。

### 12-03 11:1x · P2 实现完成（Trae 应聘线 · 待独立复核）

**Trae 交付**：P2 回测闭环全量——`indicators.py` / `strategies/{base,buy_hold,moving_average,momentum}.py` / `backtest/{engine,execution,portfolio,metrics}.py` / CLI 三命令 / `tests/test_p2.py` / `docs/BACKTEST_ASSUMPTIONS.md`。**61/61 通过**（P1 24 + P2 37，未删未改 P1 任何用例）。时间规则（t→t+1 开盘成交、缺 t+1 不虚构成交）、成本单调、指标状态化三项硬验收均有专门用例。详见协作看板交接条。**状态停在 TESTED：VERIFIED 必须由 WorkBuddy 独立复核后才能标。**

### 12-03 12:1x · 58 号 P2 复核通过（WorkBuddy 终审）→ 59 号工单完成（Trae 应聘线 · 待复核）

**设计者裁决（12-03，本单开工前）**：① 换手率口径**保留双边计** ② 参数默认值认现组（均线 5/20、动量 10/2%、费率滑点 0.05%）③ **P3 做参数敏感性分析** ④ P3 真实行情来源：**建议 A（交易所公开数据）或 B（第三方免费接口），拿一份真实源**。

**Trae 交付（59 号）**：
- **A 本地模型分流**：`scripts/local_llm.py`（零依赖，import 面仅 argparse/json/sys/time/urllib；只连 127.0.0.1 硬闸；未起服务抛 LocalLLMUnavailable 不静默回退；返回带 token 用量；180s 超时）· 三个真实任务跑通（台账抽取 24/31 行号覆盖——finish=length 截断，已如实定位；计数 48/48 一致；TODO 负验证一致）· `outputs/reports/local_llm_usage.md` 台账 · `AGENTS.md` 补脚本路径与台账路径 · A5 真实演示（本会话交接条抽文件清单 16/16 全对，273 token / 1.1s）
- **B LQRW P3 前置**：B1 参数敏感性 **63 次回测**（均线 6×6、动量 6×4、成本 4 档）→ `param_sensitivity.md` + JSON；结论诚实：均线 35 组合 20 正无结构、动量 24 组 9 正、相邻参数符号翻转 = 过拟合特征，**"当前合成数据无法区分参数优劣，需真实数据验证"**；成本档单调恶化符合规则。B2 假设文档第 2 节已按工单订正（防泄漏=策略自实现+截断法回归）。B3 `DATA_DICTIONARY.md` 全 9 表。B4 `evaluation/validation.py` 时间切分骨架（乱序/重复/比例非法全拒绝）+ 8 测试。
- **回归**：`python -m unittest discover -s tests` → **85/85 OK**（P1 24 + P2 37 + P3 前置 24）。产物：`test_results.txt` / `a2_local_tasks_results.txt` / `param_sensitivity.md` + `.json`。**状态 TESTED，等 WorkBuddy 复核。**

### 12-03 15:4x~16:1x · 60 号工单完成（Trae 技术线 · P3 联网真实行情 + 样本外验证 · 待复核）

**授权**：本人 12-03 15:1x 批准来源 B（腾讯/新浪两域名白名单 · ≤5 标的 · ≤500 交易日 · ≤15 请求）。**Trae 交付**：
- **3.1 下载器** `scripts/fetch_market_data.py`：域名硬闸 `_assert_allowed_host`（实测白名单外 3 个域名全拒）· 请求计数硬上限 15 · 30s 超时 + 重试≤2 退避 · 每请求记 `p3_fetch_log.md` · 原始响应落地 `data/raw/` 带 SHA-256。**实际 5 次请求**（每标的 1 次，腾讯源一次成功，未动用新浪备选）。
- **3.2 数据**：5 标的（600519/601318/300750/510300/159915）× 501 行（2024-11-12~2026-12-03）入库 `datasets` id 5–9；股票 forward / ETF none；质检 0 error 0 warning，**pending=1/标的（日历缺失，工单明示不补）**；⚠️ 接口回 501 行超授权 1 行（含当日已收盘 bar），如实记录未裁剪。
- **3.3/3.4**：三策略锁定参数全区间 + train(350)/test(76) 切分（`make_split` 正式 API，只按时间顺序）；预注册协议 train 选 Sharpe 最高→原参跑 test。
- **3.5 网格对比（最关键产出）**：同网格真实数据重跑（35+24 × 5 标的）。结论两方向都写：**合成数据"无法区分参数优劣"被证实**（合成最好点 s=15/l=40 与真实最好点不同、形状不相关）；但真实数据出现了合成没有的结构（长周期端跨标的正收益更稳定），且 train→test 迁移在 500 日内仍不稳定（翻转/零成交）——**参数敏感性必须真实数据+样本外双条件**。
- **3.6 报告**：`outputs/reports/p3_real_data.md`（含已知局限 7 条；不含"策略有效"表述；test 段 0.00%/零成交的机制披露）。
- **回归**：**114/114 OK**（实测，基线 114）。**状态 TESTED，等 WorkBuddy 复核。**

### 12-03 16:3x~ · 61 号工单完成（Trae 技术线 · ML 最小实验 + 三处补正 · 待复核）

**Trae 交付**：
- **2.1 ML 最小实验**：`ml/{features,dataset,experiments}.py`（6 特征全 ≤t 数据 · 标签 close[t+5]/close[t]-1 中性带 0.5% 丢弃 · 多数类基准 + 手写批量 GD 逻辑回归，标准化只用 train 统计量，零依赖）· 预注册协议（27 组网格 train 训练→validate F1 选→test 一次评估）· `first_causality_divergence` 泄漏自检 **5 标的全通过** · `docs/ML_EXPERIMENT.md` + `ml_experiment_results.json` + `tests/test_ml.py` 15 项。
  **结论如实（不粉饰）**：LR 只在 2/5 标的微弱超基准（+3.4pp/+1.4pp），3/5 持平或不如；其中 3 个标的 LR 完全退化为恒预测"涨"（混淆矩阵≈基准）。根因发现：**train→test 正类比例严重漂移**（如 300750：0.582→0.186）——5 日方向标签本身分布不稳定，这比"模型弱"更根本。"未明显超过多数类基准"按工单原话写进结论。
- **2.2** `fetch_market_data.py` 白名单补 `www.sse.com.cn/www.szse.cn/www.bse.cn`，实测三域放行、域外仍拒。
- **2.3** `p3_real_data.md` §3 零成交归因改为**三标的三个原因分开**（阈值未触发/段内无金叉/结构性，按 WorkBuddy 实测）。
- **2.4** 60 号工单第二节授权改 `≤ 501 行`（注明接口行为）；`p3_real_data.md` 已知局限加第 8 条（原样保留未裁剪的理由）。
- **回归**：**129/129 OK**（基线 114 + test_ml 15）。**状态 TESTED，等 WorkBuddy 复核。**

### 12-03 17:0x · 62 号工单完成（Trae 技术线 · 标签 embargo 返工 + 口径三处 · 待复核）

**背景**：61 号主体已终审 VERIFIED；本单只做标签跨段 embargo + 三处口径。
**Trae 交付**：
- **1.1 embargo**：`ml/dataset.py` 新增 `embargo_sample_idxs / count_label_spillover / label_end_date`（脚本侧 `apply_embargo/_count_label_crossings` 终审时已在，逻辑一致）。旧 JSON 备份为 `ml_experiment_results_pre_embargo.json`，重跑后 **5 标的跨界数全 0**（剔除 train 2–5 / validate 4–5 / test 0）。
- **1.2 结论按新数字重写**（`ML_EXPERIMENT.md` v1.1）：**test 段数字基本不变**（test 无跨界），但**选参被真实影响**——601318 最佳超参 lr0.05→0.1、LR acc 52.3%→**50.8%**（与基准差距扩大到 −3.1pp）；510300 超参 lr0.3→0.05。核心结论不变：**LR 未明显超过多数类基准（2/5 微弱超、3/5 持平或不如）**；退化表述修正为 **2 完全 + 1 接近**（旧版"3 完全"不精确）。**未调参硬凑**（网格/选参规则贴行核对原样）。
- **1.4 自检盲区**：`count_label_spillover` 进 `tests/test_ml.TestEmbargo`（4 项：跨界检出/只剔跨界/越界行剔除/结果文件跨界=0）。
- **2. 口径三处**：60 号工单第 47/148/157 行 500→501 按对照表改完。
- **回归**：**132/132 OK**（基线 129 + TestEmbargo 净增 3）。**状态 TESTED，等 WorkBuddy 复核。**

### 12-03 10:34 · 简历策略（待细化，暂不动简历）

**本人问题**：P1–P4 是否都算量化？要做两份简历吗？游戏版只更新？

**待本人定**：
- 简历做几版
- 量化项目写进哪一版、占多少篇幅
- 游戏版是否压缩回 1 页

---

## 八、裁决记录（12-03 15:1x）

| 事项 | 本人裁决 |
|---|---|
| 云端对照补跑 | **不等**——用网关 `call_logs` 历史实测 321 token/次 作量级参考；严格对照留待有 key 时补跑 `scripts/a2_dispatch_tasks.py` |
| P3 联网行情来源 | **B**——第三方免费接口（⛔ 不选 C：装第三方库破零依赖） |
| 并发写规矩 | **加一条**——已写进 `AGENTS.md` 0.1.2 节：同一项目同一时间只允许一条会话写；交回前当场重跑全量并报实际项数 |
