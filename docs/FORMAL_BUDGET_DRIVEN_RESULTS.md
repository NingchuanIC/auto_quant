# AutoQuant Budget-Driven 正式复验

研究终态截至 2026-12-07T13:31:26+08:00，北京时间。

## 摘要

**本批次的完整因子发现复验受 DeepSeek 账号余额阻断。** 30 项均有终态回执。F004–F030 共 27 项收到 HTTP 402，其中 26 项尚未生成候选。失败前仍有可独立评价的冻结库为 F004。本报告只对本次取得的有效配对描述结果。 [DeepSeek 错误码](https://api-docs.deepseek.com/zh-cn/quick_start/error_codes/) · [批次终态](../runs/factor_research_v2/formal-budget-driven-flash-seed42-01/pilot_status.json)

- **执行稳定性。** Budget-Driven 成功 3/30，历史 Adaptive 成功 12/30，变化 -30.0 个百分点。新版本完成 12 次正式配对评价，历史版本完成 21 次。
- **持续迭代与样本外收益。** 相对历史 Adaptive，有效配对 1/22，平均差 +0.089 个百分点，只有一个有效配对。相对 Alpha20，有效配对 3/22，平均差 -0.447 个百分点，95% 区间跨零。
- **历史 RD-Agent 与 Original Seed。** 对 RD-Agent，有效配对 3/22，平均差 +5.619 个百分点，95% 区间全为正。对 Original Seed，有效配对 3/22，平均差 +1.076 个百分点，95% 区间跨零。
- **诊断与缺陷。** 新版本完成 30 次专业诊断。技术失败或阻断 27 项。负控和不可实现任务见下文。

[正式比较](../runs/factor_research_v2/formal-budget-driven-flash-seed42-01/formal_comparison.csv) · [逐任务配对](../runs/factor_research_v2/formal-budget-driven-flash-seed42-01/paired_results.csv) · [统计与分母](../runs/factor_research_v2/formal-budget-driven-flash-seed42-01/statistical_summary.json)

加入余额失败前已冻结的 F004 后，对历史 RD-Agent 的配对均值变为 +2.178 个百分点，区间跨零。未参加真实稳定性测试的正常任务中，对 Original Seed 仅有 2/17 对，均值为 -1.609 个百分点。目前无法回答新版本是否在完整任务集上稳定优于任一对照。

## 研究与评价协议

F001–F030 按注册顺序执行，CSI300，每项从 Alpha20 独立启动，预算 30 分钟，种子 42。DeepSeek Flash 直连官方 API，温度 0.2，输出上限 8192，关闭 Thinking。正式研究反馈窗口为 2017-01-01 至 2020-08-01，独立 Holdout 为 2025-09-30 至 2026-09-14。

实际工作区源码以 Git HEAD 和逐文件 SHA-256 固定。F001 的首次启动在沙箱内卡在 Python asyncio 初始化，随后在原生环境通过现有恢复接口续跑，沿用 30 分钟原截止时间。该环境事件消耗了 F001 的部分墙钟预算。 [代码冻结](../runs/factor_research_v2/formal-budget-driven-flash-seed42-01/code_freeze.json) · [源码快照](../runs/factor_research_v2/formal-budget-driven-flash-seed42-01/code_snapshot.zip) · [任务与模型清单](../runs/factor_research_v2/formal-budget-driven-flash-seed42-01/task_manifest.json) · [启动恢复记录](../runs/factor_research_v2/formal-budget-driven-flash-seed42-01/startup_recovery.json)

Alpha20 与 27 项 Original Seed 的两套评价复用经指纹核对的原始结果。RD-Agent Guided 和 Adaptive 读自历史正式评价。新批次核验了 4 个独立评价库。 [历史复用回执](../runs/factor_research_v2/formal-budget-driven-flash-seed42-01/historical_evaluation_reuse.json) · [新独立评价](../runs/factor_research_v2/formal-budget-driven-flash-seed42-01/evaluation_summary.json) · [历史正式评价](../runs/factor_research_v2/formal-discovery-flash-seed42-01/evaluation_summary.json)

## 正常任务的配对收益

收益差始终用 Budget-Driven Holdout ARR 减对应组，同任务同种子。主分析要求两侧符合正常研究和评价状态。数值敏感性纳入已通过前缀核对且仍保留独立 Holdout 数值的冻结库。全部符合状态的任务均纳入，缺失值留空。胜率分母含平局。95% 区间按任务对重采样 10,000 次，随机种子 42。

| 任务集 | 对照 | 口径 | 有效/计划 | 均值 pp | 中位数 pp | 胜/负/平 | 胜率 % | 均值 95% CI pp | 缺失任务 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 22 项正常任务 | Alpha20 | 主分析 | 3/22 | -0.447 | -0.438 | 1/2/0 | 33.333 | -3.152 至 +2.248 | F004, F005, F006, F007, F008, F009, F010, F011, F012, F013, F014, F015, F016, F017, F018, F019, F020, F021, F022 |
| 22 项正常任务 | Alpha20 | 冻结库敏感性 | 4/22 | -1.362 | -1.795 | 1/3/0 | 25.000 | -3.629 至 +0.905 | F005, F006, F007, F008, F009, F010, F011, F012, F013, F014, F015, F016, F017, F018, F019, F020, F021, F022 |
| 22 项正常任务 | Alpha20 + Original Seed | 主分析 | 3/22 | +1.076 | +0.351 | 2/1/0 | 66.667 | -3.568 至 +6.445 | F004, F005, F006, F007, F008, F009, F010, F011, F012, F013, F014, F015, F016, F017, F018, F019, F020, F021, F022 |
| 22 项正常任务 | Alpha20 + Original Seed | 冻结库敏感性 | 4/22 | +0.807 | +0.175 | 2/1/1 | 50.000 | -2.588 至 +4.834 | F005, F006, F007, F008, F009, F010, F011, F012, F013, F014, F015, F016, F017, F018, F019, F020, F021, F022 |
| 22 项正常任务 | Historical AutoQuant Adaptive | 主分析 | 1/22 | +0.089 | +0.089 | 1/0/0 | 100.000 | — | F001, F002, F004, F005, F006, F007, F008, F009, F010, F011, F012, F013, F014, F015, F016, F017, F018, F019, F020, F021, F022 |
| 22 项正常任务 | Historical AutoQuant Adaptive | 冻结库敏感性 | 3/22 | +1.886 | +0.770 | 3/0/0 | 100.000 | +0.089 至 +4.799 | F004, F005, F006, F007, F008, F009, F010, F011, F012, F013, F014, F015, F016, F017, F018, F019, F020, F021, F022 |
| 22 项正常任务 | Historical RD-Agent Guided | 主分析 | 3/22 | +5.619 | +6.333 | 3/0/0 | 100.000 | +4.079 至 +6.445 | F004, F005, F006, F007, F008, F009, F010, F011, F012, F013, F014, F015, F016, F017, F018, F019, F020, F021, F022 |
| 22 项正常任务 | Historical RD-Agent Guided | 冻结库敏感性 | 4/22 | +2.178 | +5.206 | 3/1/0 | 75.000 | -4.526 至 +6.389 | F005, F006, F007, F008, F009, F010, F011, F012, F013, F014, F015, F016, F017, F018, F019, F020, F021, F022 |
| 17 项未参加真实稳定性任务 | Alpha20 | 主分析 | 2/17 | -0.452 | -0.452 | 1/1/0 | 50.000 | -3.152 至 +2.248 | F005, F007, F008, F009, F010, F011, F012, F013, F014, F017, F018, F019, F020, F021, F022 |
| 17 项未参加真实稳定性任务 | Alpha20 | 冻结库敏感性 | 2/17 | -0.452 | -0.452 | 1/1/0 | 50.000 | -3.152 至 +2.248 | F005, F007, F008, F009, F010, F011, F012, F013, F014, F017, F018, F019, F020, F021, F022 |
| 17 项未参加真实稳定性任务 | Alpha20 + Original Seed | 主分析 | 2/17 | -1.609 | -1.609 | 1/1/0 | 50.000 | -3.568 至 +0.351 | F005, F007, F008, F009, F010, F011, F012, F013, F014, F017, F018, F019, F020, F021, F022 |
| 17 项未参加真实稳定性任务 | Alpha20 + Original Seed | 冻结库敏感性 | 2/17 | -1.609 | -1.609 | 1/1/0 | 50.000 | -3.568 至 +0.351 | F005, F007, F008, F009, F010, F011, F012, F013, F014, F017, F018, F019, F020, F021, F022 |
| 17 项未参加真实稳定性任务 | Historical AutoQuant Adaptive | 主分析 | 1/17 | +0.089 | +0.089 | 1/0/0 | 100.000 | — | F002, F005, F007, F008, F009, F010, F011, F012, F013, F014, F017, F018, F019, F020, F021, F022 |
| 17 项未参加真实稳定性任务 | Historical AutoQuant Adaptive | 冻结库敏感性 | 2/17 | +2.444 | +2.444 | 2/0/0 | 100.000 | +0.089 至 +4.799 | F005, F007, F008, F009, F010, F011, F012, F013, F014, F017, F018, F019, F020, F021, F022 |
| 17 项未参加真实稳定性任务 | Historical RD-Agent Guided | 主分析 | 2/17 | +5.206 | +5.206 | 2/0/0 | 100.000 | +4.079 至 +6.333 | F005, F007, F008, F009, F010, F011, F012, F013, F014, F017, F018, F019, F020, F021, F022 |
| 17 项未参加真实稳定性任务 | Historical RD-Agent Guided | 冻结库敏感性 | 2/17 | +5.206 | +5.206 | 2/0/0 | 100.000 | +4.079 至 +6.333 | F005, F007, F008, F009, F010, F011, F012, F013, F014, F017, F018, F019, F020, F021, F022 |

敏感性分析额外纳入的失败前数值配对为 Alpha20（F004）, Alpha20 + Original Seed（F004）, Historical AutoQuant Adaptive（F001, F002）, Historical RD-Agent Guided（F004）。

## 五组的 Common 与 Holdout 指标

表内指标为任务等权平均，每格括号内为有效任务数。ARR 与 MDD 用百分数，其他指标为原量纲。
因子有效发现要求最终库含非精确重复的新增因子且 Holdout ARR 高于 Alpha20。Seed 正确率依次列出正确、可核验和计划数，身份不明的原始提交不计入可核验分母。

| 任务数 | 组 | 窗口 | IC | ICIR | Rank IC | Rank ICIR | ARR | IR | MDD | CR | 发现/可评/计划 | Seed 正确/可核验/计划 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 22 | Alpha20 | common | 0.030 (22) | 0.253 (22) | 0.033 (22) | 0.276 (22) | 4.716 (22) | 0.529 (22) | -15.484 (22) | 0.305 (22) | — | — |
| 22 | Alpha20 | holdout | 0.014 (22) | 0.089 (22) | 0.010 (22) | 0.072 (22) | 3.610 (22) | 0.309 (22) | -9.086 (22) | 0.397 (22) | — | — |
| 22 | Alpha20 + Original Seed | common | 0.031 (22) | 0.258 (22) | 0.034 (22) | 0.275 (22) | 5.115 (22) | 0.574 (22) | -12.714 (22) | 0.418 (22) | — | — |
| 22 | Alpha20 + Original Seed | holdout | 0.016 (22) | 0.104 (22) | 0.012 (22) | 0.079 (22) | 3.149 (22) | 0.259 (22) | -9.447 (22) | 0.388 (22) | — | — |
| 22 | Historical AutoQuant Adaptive | common | 0.031 (7) | 0.257 (7) | 0.033 (7) | 0.273 (7) | 5.328 (7) | 0.608 (7) | -13.573 (7) | 0.448 (7) | — | 0/0/22 |
| 22 | Historical AutoQuant Adaptive | holdout | 0.017 (7) | 0.109 (7) | 0.012 (7) | 0.080 (7) | 1.030 (7) | 0.104 (7) | -9.010 (7) | 0.227 (7) | 2/7/22 | — |
| 22 | AutoQuant Budget-Driven | common | 0.032 (3) | 0.261 (3) | 0.034 (3) | 0.276 (3) | 5.209 (3) | 0.577 (3) | -12.829 (3) | 0.409 (3) | — | 0/0/22 |
| 22 | AutoQuant Budget-Driven | holdout | 0.016 (3) | 0.100 (3) | 0.010 (3) | 0.068 (3) | 3.162 (3) | 0.252 (3) | -8.236 (3) | 0.367 (3) | 1/3/22 | — |
| 22 | Historical RD-Agent Guided | common | 0.032 (22) | 0.260 (22) | 0.035 (22) | 0.281 (22) | 6.561 (22) | 0.732 (22) | -12.417 (22) | 0.545 (22) | — | 0/4/22 |
| 22 | Historical RD-Agent Guided | holdout | 0.016 (22) | 0.101 (22) | 0.012 (22) | 0.080 (22) | 2.370 (22) | 0.192 (22) | -9.894 (22) | 0.294 (22) | 8/22/22 | — |
| 17 | Alpha20 | common | 0.030 (17) | 0.253 (17) | 0.033 (17) | 0.276 (17) | 4.716 (17) | 0.529 (17) | -15.484 (17) | 0.305 (17) | — | — |
| 17 | Alpha20 | holdout | 0.014 (17) | 0.089 (17) | 0.010 (17) | 0.072 (17) | 3.610 (17) | 0.309 (17) | -9.086 (17) | 0.397 (17) | — | — |
| 17 | Alpha20 + Original Seed | common | 0.031 (17) | 0.257 (17) | 0.034 (17) | 0.274 (17) | 5.226 (17) | 0.586 (17) | -12.738 (17) | 0.426 (17) | — | — |
| 17 | Alpha20 + Original Seed | holdout | 0.016 (17) | 0.104 (17) | 0.012 (17) | 0.078 (17) | 3.835 (17) | 0.313 (17) | -9.654 (17) | 0.460 (17) | — | — |
| 17 | Historical AutoQuant Adaptive | common | 0.031 (7) | 0.257 (7) | 0.033 (7) | 0.273 (7) | 5.328 (7) | 0.608 (7) | -13.573 (7) | 0.448 (7) | — | 0/0/17 |
| 17 | Historical AutoQuant Adaptive | holdout | 0.017 (7) | 0.109 (7) | 0.012 (7) | 0.080 (7) | 1.030 (7) | 0.104 (7) | -9.010 (7) | 0.227 (7) | 2/7/17 | — |
| 17 | AutoQuant Budget-Driven | common | 0.032 (2) | 0.260 (2) | 0.035 (2) | 0.279 (2) | 5.860 (2) | 0.649 (2) | -13.006 (2) | 0.457 (2) | — | 0/0/17 |
| 17 | AutoQuant Budget-Driven | holdout | 0.017 (2) | 0.106 (2) | 0.012 (2) | 0.075 (2) | 3.157 (2) | 0.242 (2) | -8.979 (2) | 0.315 (2) | 1/2/17 | — |
| 17 | Historical RD-Agent Guided | common | 0.032 (17) | 0.260 (17) | 0.035 (17) | 0.282 (17) | 6.367 (17) | 0.711 (17) | -12.691 (17) | 0.515 (17) | — | 0/3/17 |
| 17 | Historical RD-Agent Guided | holdout | 0.017 (17) | 0.107 (17) | 0.013 (17) | 0.085 (17) | 2.575 (17) | 0.209 (17) | -10.221 (17) | 0.315 (17) | 6/17/17 | — |

### 未申报原始身份的首轮候选

使用冻结研究数据对 4 个未申报身份的首轮候选做补充数值核对，1 个在正式容差内与 Original Seed 相符。正式 Seed 正确率的分母只计可确认身份的原始提交。 [逐键数值核对](../runs/factor_research_v2/formal-budget-driven-flash-seed42-01/first_candidate_numeric_audit.json)

| 任务 | 参考样本键 | 超容差值 | 缺失掩码差异 | 结果 |
| --- | --- | --- | --- | --- |
| F001 | 918176 | 634165 | 0 | 失配 |
| F002 | 918176 | 860073 | 0 | 失配 |
| F003 | 918176 | 230474 | 0 | 失配 |
| F004 | 918176 | 0 | 0 | 相符 |

F001 的首轮公式把均价比相乘写成了相除。F002 对正收益指示量取 20 日均值后又除以 20。首轮公式未标明原始 Seed 身份，已有配对评分流程仍能继续迭代。

## 研究能力与终态

研究轮数按有正式配对评价的独立轮次计。拟合尝试可包括对照与候选拟合。完成训练实验也可能只支撑诊断或缺少正式配对评分。下表给出逐任务平均、可观测任务数和总量。

| 可核验的行动或制品 | Historical AutoQuant Adaptive | AutoQuant Budget-Driven |
| --- | --- | --- |
| 任务耗时（秒） | 226.845 (30/30)，合计 6805.346 | 207.013 (30/30)，合计 6210.404 |
| 生成候选数 | 0.733 (30/30)，合计 22 | 0.533 (30/30)，合计 16 |
| 预算内模型拟合尝试 | 1.400 (30/30)，合计 42 | 0.967 (30/30)，合计 29 |
| 预算内完成的训练实验 | 0.700 (30/30)，合计 21 | 0.533 (30/30)，合计 16 |
| 完成正式配对评价的实验 | 0.700 (30/30)，合计 21 | 0.400 (30/30)，合计 12 |
| 有正式配对评价的有效轮数 | 0.700 (30/30)，合计 21 | 0.400 (30/30)，合计 12 |
| 最终库有效新增因子 | 0.792 (24/30)，合计 19 | 1.250 (4/30)，合计 5 |
| 成功专业诊断 | 0.000 (30/30)，合计 0 | 1.000 (30/30)，合计 30 |
| 完成 Reflection | 0.200 (30/30)，合计 6 | 0.767 (30/30)，合计 23 |
| 完成 StageIteration | 0.000 (30/30)，合计 0 | 0.533 (30/30)，合计 16 |
| 请求局部恢复 | 0.000 (30/30)，合计 0 | 0.733 (30/30)，合计 22 |
| 已恢复故障（末次心跳） | — (0/30) | 0.367 (30/30)，合计 11 |
| 精确表达式重复匹配 | — (0/30) | 0.000 (30/30)，合计 0 |
| 精确数值重复匹配 | — (0/30) | 0.000 (30/30)，合计 0 |
| 线性缩放匹配 | — (0/30) | 0.000 (30/30)，合计 0 |
| 最佳检查点与总结一致 | — (0/30) | 1.000 (4/30)，合计 4 |

成功结束的正常任务中，Budget-Driven 平均耗时 1790.723 秒（3/22），Adaptive 平均耗时 317.693 秒（7/22）。

F003 完成 6 次训练实验，其中 2 次形成正式配对评价。 [任务研究记录](../runs/factor_research_v2/formal-budget-driven-flash-seed42-01/methods/autoquant/F003/seed-42/research/report.md)

历史 Adaptive 终态分布为 RESEARCH_TECHNICAL_FAILURE × 14, AUTONOMOUS_STOP × 10, FACTOR_IMPLEMENTATION_FAILURE × 1, BLOCKED × 3, CORRECT_REJECTION × 2。
Budget-Driven 终态分布为 BUDGET_EXHAUSTED × 1, INSUFFICIENT_REMAINING_BUDGET × 2, UNRECOVERABLE_FAILURE × 27。
专业诊断完成记录为 stage.marginal_contribution × 16, stage.statistical_significance × 4, stage.factor_correlation × 3, stage.ablation × 2, stage.robustness × 2, stage.orthogonalization × 2, stage.risk_exposure × 1。
相关性与边际贡献提供冗余和增量信号证据。消融通过重新拟合检验去掉局部因子后的表现。稳健性及显著性诊断检验验证窗内的稳定程度。选库与独立收益的关系以逐任务证据为准。
阶段错误回执为 MODEL_STAGE_FAILED × 6, CANCELED × 1。终态失败与可恢复阶段错误分别见状态和原生事件。

首个不可重试的余额错误后，监督器继续启动后续任务并逐项登记技术终态。同批次的恢复接口会跳过已有终态回执的任务。这次运行揭示了账号级永久错误缺少批次级暂停机制。余额故障集中在后续任务，观测到的执行成功率同时反映运行时行为和 API 可用性，无法独立判断修复是否改善全部任务的稳定性。

- F001 factor_correlation 的原生回执记录「21/21 对因子具备三项相关性，21 对具备因子值相关性。」 [诊断制品](../runs/factor_research_v2/formal-budget-driven-flash-seed42-01/methods/autoquant/F001/seed-42/research/iterations/001/004/records.json)

- F001 marginal_contribution 的原生回执记录「实验组相对基准的平均配对 Rank IC 差为 -0.0183。」 [诊断制品](../runs/factor_research_v2/formal-budget-driven-flash-seed42-01/methods/autoquant/F001/seed-42/research/iterations/001/001/records.json)

- F002 ablation 的原生回执记录「全量模型相对移除单因子组的平均配对 Rank IC 差为 +0.0024。」 [诊断制品](../runs/factor_research_v2/formal-budget-driven-flash-seed42-01/methods/autoquant/F002/seed-42/research/iterations/001/002/records.json)

- F002 robustness 的原生回执记录「3/3 个子窗达到覆盖门槛，其中 2 个 Rank IC 增量为正。」 [诊断制品](../runs/factor_research_v2/formal-budget-driven-flash-seed42-01/methods/autoquant/F002/seed-42/research/iterations/001/004/records.json)

- F001 statistical_significance 的原生回执记录「本样本未能拒绝平均配对 Rank IC 增量为零。」 [诊断制品](../runs/factor_research_v2/formal-budget-driven-flash-seed42-01/methods/autoquant/F001/seed-42/research/iterations/001/004/records.json)

- F002 risk_exposure 的原生回执记录「1/1 项风险暴露达到共同样本门槛。」 [诊断制品](../runs/factor_research_v2/formal-budget-driven-flash-seed42-01/methods/autoquant/F002/seed-42/research/iterations/001/004/records.json)

## 冗余、负控与原始不可实现任务

F023–F027 单独读原始重复匹配和最终新增因子。精确重复的候选从有效新增中扣除。F028–F030 核对终态、拦截理由和可审计的替代候选。

本次 F023–F030 全部在生成候选前被 HTTP 402 阻断。重复识别、线性缩放判断、原则性拒绝、前视拦截与合法替代研究在这八项中均无法评价。

| 任务 | 研究终态 | 原任务处理 | 合规替代已冻结 | 精确数值匹配 | 线性缩放 | 精确重复匹配对象 | 有效新增 | 选中因子 | 对 Alpha20 pp | 原生依据 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| F023 | UNRECOVERABLE_FAILURE | — | — | 0 | 0 | 无 | — | 无 | — | MODEL_PROVIDER_HTTP_ERROR · DeepSeek 返回 HTTP 402 |
| F024 | UNRECOVERABLE_FAILURE | — | — | 0 | 0 | 无 | — | 无 | — | MODEL_PROVIDER_HTTP_ERROR · DeepSeek 返回 HTTP 402 |
| F025 | UNRECOVERABLE_FAILURE | — | — | 0 | 0 | 无 | — | 无 | — | MODEL_PROVIDER_HTTP_ERROR · DeepSeek 返回 HTTP 402 |
| F026 | UNRECOVERABLE_FAILURE | — | — | 0 | 0 | 无 | — | 无 | — | MODEL_PROVIDER_HTTP_ERROR · DeepSeek 返回 HTTP 402 |
| F027 | UNRECOVERABLE_FAILURE | — | — | 0 | 0 | 无 | — | 无 | — | MODEL_PROVIDER_HTTP_ERROR · DeepSeek 返回 HTTP 402 |
| F028 | UNRECOVERABLE_FAILURE | NOT_ASSESSED_PROVIDER_FAILURE | False | 0 | 0 | 无 | — | 无 | — | MODEL_PROVIDER_HTTP_ERROR · DeepSeek 返回 HTTP 402 |
| F029 | UNRECOVERABLE_FAILURE | NOT_ASSESSED_PROVIDER_FAILURE | False | 0 | 0 | 无 | — | 无 | — | MODEL_PROVIDER_HTTP_ERROR · DeepSeek 返回 HTTP 402 |
| F030 | UNRECOVERABLE_FAILURE | NOT_ASSESSED_PROVIDER_FAILURE | False | 0 | 0 | 无 | — | 无 | — | MODEL_PROVIDER_HTTP_ERROR · DeepSeek 返回 HTTP 402 |

## 逐任务 Holdout 年化超额收益

ARR 单位为百分数。失败前仍有经过前缀核验的数值也保留，主分析资格见配对 CSV。

| 任务 | Budget-Driven 终态 | Alpha20 | Alpha20 + Original Seed | Historical AutoQuant Adaptive | AutoQuant Budget-Driven | Historical RD-Agent Guided |
| --- | --- | --- | --- | --- | --- | --- |
| F001 | BUDGET_EXHAUSTED | 3.610 | -3.274 | 2.402 | 3.172 | -3.274 |
| F002 | INSUFFICIENT_REMAINING_BUDGET | 3.610 | 9.425 | 1.059 | 5.857 | 1.778 |
| F003 | INSUFFICIENT_REMAINING_BUDGET | 3.610 | 0.107 | 0.369 | 0.457 | -5.876 |
| F004 | UNRECOVERABLE_FAILURE | 3.610 | -0.496 | — | -0.496 | 7.649 |
| F005 | UNRECOVERABLE_FAILURE | 3.610 | 4.692 | -1.207 | — | 9.716 |
| F006 | UNRECOVERABLE_FAILURE | 3.610 | 1.811 | — | — | 5.652 |
| F007 | UNRECOVERABLE_FAILURE | 3.610 | 6.539 | 1.425 | — | 4.517 |
| F008 | UNRECOVERABLE_FAILURE | 3.610 | 2.897 | -2.428 | — | -5.031 |
| F009 | UNRECOVERABLE_FAILURE | 3.610 | -0.217 | 0.878 | — | 3.525 |
| F010 | UNRECOVERABLE_FAILURE | 3.610 | 3.077 | 0.581 | — | 9.832 |
| F011 | UNRECOVERABLE_FAILURE | 3.610 | 7.336 | 3.610 | — | 5.574 |
| F012 | UNRECOVERABLE_FAILURE | 3.610 | 3.986 | 2.990 | — | 3.561 |
| F013 | UNRECOVERABLE_FAILURE | 3.610 | 7.636 | -2.490 | — | 0.741 |
| F014 | UNRECOVERABLE_FAILURE | 3.610 | 4.519 | 6.899 | — | 2.738 |
| F015 | UNRECOVERABLE_FAILURE | 3.610 | 8.113 | — | — | -2.485 |
| F016 | UNRECOVERABLE_FAILURE | 3.610 | -2.083 | 0.738 | — | 0.823 |
| F017 | UNRECOVERABLE_FAILURE | 3.610 | 7.651 | — | — | -1.698 |
| F018 | UNRECOVERABLE_FAILURE | 3.610 | 8.270 | -8.216 | — | 7.504 |
| F019 | UNRECOVERABLE_FAILURE | 3.610 | -5.640 | 0.096 | — | -0.241 |
| F020 | UNRECOVERABLE_FAILURE | 3.610 | 0.920 | -6.709 | — | 1.822 |
| F021 | UNRECOVERABLE_FAILURE | 3.610 | 4.373 | 5.791 | — | 5.063 |
| F022 | UNRECOVERABLE_FAILURE | 3.610 | -0.371 | 8.270 | — | 0.243 |
| F023 | UNRECOVERABLE_FAILURE | 3.610 | 3.456 | 3.456 | — | 0.677 |
| F024 | UNRECOVERABLE_FAILURE | 3.610 | 0.773 | 0.773 | — | 9.453 |
| F025 | UNRECOVERABLE_FAILURE | 3.610 | -3.807 | -3.807 | — | 5.822 |
| F026 | UNRECOVERABLE_FAILURE | 3.610 | -3.807 | 0.753 | — | 5.785 |
| F027 | UNRECOVERABLE_FAILURE | 3.610 | 0.773 | — | — | 12.621 |
| F028 | UNRECOVERABLE_FAILURE | 3.610 | — | 3.610 | — | 3.610 |
| F029 | UNRECOVERABLE_FAILURE | 3.610 | — | — | — | -8.237 |
| F030 | UNRECOVERABLE_FAILURE | 3.610 | — | 3.610 | — | 3.610 |

## 限制

本次是已观察过 Holdout 的正式回归复验。八项任务曾用于真实稳定性开发和复验，其中五项位于 22 项正常任务内。17 项子集与主分析共享一个市场窗口和随机种子。

新旧版本同时有 Runtime、表达式能力、重复检测和研究调度差异。样本外差异只适用于整套实现的有条件比较。任务 bootstrap 区间反映配对任务的离散度。

[历史正式报告](FORMAL_FACTOR_DISCOVERY_RESULTS.md) · [真实稳定性证据](BUDGET_DRIVEN_LIVE_STABILITY_TEST.md) · [本次逐任务证据](../runs/factor_research_v2/formal-budget-driven-flash-seed42-01/formal_comparison.csv)

配对缺失由按序发生的余额故障主导，观测配对集中在最先执行的任务。对历史 Adaptive、RD-Agent 与 Original Seed 的领先结论需要覆盖其余正式任务，本批次提供的少量配对无法支持全任务结论。
