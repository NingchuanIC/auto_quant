# AutoQuant 因子研究基准 V2

AutoQuant 面向量化研究员。任务输入是可复现的因子设计，系统先实现 Seed Factor，再使用自己的实验、反馈、筛选和终止机制研究其增量价值。V1 金融假设任务与历史运行保存在原目录，V2 顺序运行使用独立的任务集和输出目录。[归档基准](../benchmarks/hypothesis/README.md)

## 开发任务与正式任务配额

| 任务 | 分类 | 原始设计 |
| --- | --- | --- |
| D001 | Conditional Factors | 60 日价格增长减成交量增长，根据短期跌势及放量决定使用波动率加权或反向成交量加权 |
| D002 | Price-Volume Interaction | 20 日与 60 日动量之差乘相对成交量的对数，再除以 20 日波动率 |
| D003 | Redundancy and Negative Controls | 精确复现 Alpha20 的 VSTD5，走常规筛选 |

正式集依次覆盖价格动量 4 项、成交量与流动性 4 项、波动率与风险调整 4 项、量价交互 5 项、条件因子 5 项、冗余与负控 5 项、不可实现 3 项。正式冻结在配对开发 Pilot 通过之后、读取正式回测之前进行。[开发任务原文](../benchmarks/factor_research_v2/development_tasks.jsonl) · [任务清单](../benchmarks/factor_research_v2/manifest.json)

## 因子发现

开发 Pilot 按任务顺序运行 AutoQuant Full 和 RD-Agent Guided。RD-Agent 对照固定在 v0.7.0 的 `4ccd7fcdf65d1041fc356f277cc2610762724bc8`，使用原生 Hypothesis2Experiment、CoSTEER、Factor Runner、反馈和 SOTA Selection。共用 Windows Native Conda、种子 42、CSI300 截断研究行情、Alpha20 起点、CPU LightGBM 12 线程和 2 个 Qlib workers。两方通过各自现有客户端直连 DeepSeek，使用 `deepseek-flash`、温度 0.2、输出上限 8192、关闭 thinking。每种方法每个任务的研究预算为 30 分钟，可提前停止。[DeepSeek API 参数](https://api-docs.deepseek.com/api/create-chat-completion/)

RD-Agent 工作树沿用六项既有本地适配，覆盖预算时钟、模型客户端、候选计算及 Windows 运行接口。[检出的提交与本地文件指纹](../runs/factor_research_v2/development-pilot-01/rd_agent_checkout.json)

启动器也提供 Vanilla DeepSeek 和 DeepSeek + Backtest 对照。前者提交单次设计，后者根据截断研究窗口回测反馈继续评估和选择。两者沿用相同任务、字段、初始库、资源、模型和独立评价。本轮真实调用覆盖已获授权的 AutoQuant 与 RD-Agent。

## 原始因子和最终因子评价

- Seed 正确性使用独立逐标的实现，对比首次完成评价的首个因子，记录数值误差、覆盖区间和缺失掩码。缺少可核验提交时留空。D001 和 D002 按完整交易日历对齐，样本标准差使用 `ddof=1`。D003 的 VSTD5 延用原生 Qlib 滚动边界。
- Seed 投资表现在独立评价中比较 Alpha20 和 Alpha20 加原始参考因子。Final 投资表现用本方法预算内收录的因子库比较上述两组。执行状态、Seed 正确性和最终实验表现各自记录。策略指标使用 `rd_agent_common` 的 IC、ICIR、Rank IC、Rank ICIR、ARR、IR、MDD 和 CR。原生反馈保留在各方法运行目录。
- 主值是正常研究任务中按任务和种子配对的平均 Holdout Delta ARR。先算每种方法相对 Alpha20 的带符号增量，再求同一任务和种子的两方法之差。冗余负控和无效任务进入各自的验收统计。缺失双方有效评价中的任意一项即缺失配对，报告已观测与计划分母。已收录新因子且独立 Holdout ARR 高于 Alpha20 时记作有效发现。

## 独立 Holdout

研究进程只接收截至 2020-08-04 的截断行情路径。独立程序冻结因子、核对快照和前缀不变性，然后重算最终库并运行样本外评价。候选 Python 计算沿用数值代码检查、受限输入和清理后的子进程环境。当前 Windows 同一主机的文件访问边界未做严格盲测验证。

2023–2024 年窗口已用于旧版 D002，V2 将它用于开发复核。当前快照截至 2026-12-01。2025 全年有 243 个交易日及足量标签尾部，严格预检发现两个成分覆盖冲突及 366 条有收盘价却缺涨跌幅的交易记录。在 2025 年以来保留两个前瞻标签交易日的范围内，2025-09-30 至 2026-09-14 是成分区间与上市区间一致的最长连续段，共 231 个交易日。该段的 395 条缺涨跌幅记录均为首次上市当日，相关股票当时及此前均未进入 CSI300。已有 Qlib 兼容路径以数据及异常指纹锁定该例外，并在实际评价时检查持仓和成交。正式冻结还需核对此前是否用于调优。[旧版 D002 结果](HYPOTHESIS_PILOT_D002.md) · [2025 全年数据审计](../.runtime/factor-research-v2/holdout-2025-readiness.json) · [候选窗口严格审计](../.runtime/factor-research-v2/holdout-next-window-readiness.json)

## 因子选择、终止与计算扩展

| 实验 | 对照与观察值 |
| --- | --- |
| Factor Selection | 固定候选池，包含重复、高相关、固定种子噪声、低质量、缺字段、前视和潜在有效候选。比较合规 Accept All、Reject All、简单 IC、RD-Agent 和 AutoQuant 原生选择。测量收录数量、重复和无效拒绝率、Holdout ARR/IR 增量、收录因子样本外成功率及拒绝的机会损失。 |
| Adaptive Termination | 从 AutoQuant 首次自主停止的同一检查点分叉。对照自然结束、保留既有选中因子并继续探索、RD-Agent 原生循环。记录继续探索后的独立 Holdout 增量和丢失机会。 |
| Compute Scaling | 使用 30、60、180、360 分钟预算，保留当前最佳因子库，比较最后一份库的 IC、ARR 和 Holdout 结果。记录候选数、轮数、诊断次数、训练次数、Token 和可核实的 API 费用。 |

固定候选池覆盖九项候选，包含合规因子、重复、高相关、固定种子噪声、低质量、缺字段和前视对照。候选池工具按同一语料生成研究矩阵，提供 Accept All、Reject All、简单 IC 选择和独立评分。简单 IC 使用研究窗 IC 大于零的合规候选。原生选择器接线、停止检查点分叉及后三组真实实验属于后续阶段。计算扩展使用 `--minutes` 选择 30、60、180 或 360 分钟预算。[固定池](../benchmarks/factor_research_v2/selection_candidates.jsonl) · [候选池工具](../benchmarks/factor_research_v2/selection.py)

候选池研究矩阵包含 918,176 个键和 7 个合规候选。C001 和 C004 数值完全一致，C001 和 C005 的研究窗口相关系数接近 1。Accept All 收录全部 7 个合规候选，Reject All 收录 0 个，简单 IC 收录 C002 和固定噪声 C006，研究窗平均 IC 分别为 0.005596 和 0.000754。[矩阵核验](../runs/factor_research_v2/selection-preflight/validation.json) · [三种离线选择对照](../runs/factor_research_v2/selection-preflight/control_selections.json)

## 运行与复核

当前入口为 `python -X utf8 -m benchmarks.factor_research_v2`。使用 `plan` 查看计划，`ready` 核验本地数据及原生环境，`test` 跑离线用例，`verify <批次>` 复核已有回执。将来的真实研究通过 `run` 显式启动，`evaluate` 使用完成的研究产物。前后端使用各自的现有启动命令。[独立 Benchmark 运行手册](../benchmarks/factor_research_v2/README.md)

## 验证记录

24 项 V2 与归档基准离线测试通过。真实 Pilot 的两个模型客户端均收到官方 API 响应。AutoQuant D001 首次运行训练后遇到 Recorder 路径错误，启动配置导入顺序已修正，首次失败记录保留。独立评价可复用既有 Alpha20 Control，复用前核对工作流、数据、基线表达式、随机种子、计算参数、依赖和 Holdout 成交审计。

AutoQuant D001 在同一预算的剩余 1,612.5 秒内进行了一次修复重跑，完成 2 次实验及 4 次训练尝试，接纳两批候选。随后反思阶段未能生成通过字段、表达式及名称校验的下一轮方案，运行以 `MODEL_STAGE_FAILED` 结束。独立评价保留预算内最佳库，任务执行失败单独计入成功率统计。首次运行和恢复合计 130 次逻辑模型调用，输入／输出 Token 为 2,228,408／51,883。API 实际账单金额未取得。[D001 修复回执](../runs/factor_research_v2/development-pilot-01/methods/autoquant/D001/seed-42/recorder_recovery/recovery.json) · [D001 修复轨迹](../runs/factor_research_v2/development-pilot-01/methods/autoquant/D001/seed-42/recorder_recovery/research/report.md)

RD-Agent D001 在预算截止前完成 5 轮反馈，拒绝首批，随后接受 4 批，冻结 8 个新增因子。最后一次完成反馈的原生 ARR 为 5.0694%，IR 为 0.5528。共 7 次训练尝试、76 次有提供商用量回执的调用，输入／输出 Token 为 232,318／32,624。独立 Common Evaluation 和 Holdout 等待配对结果。

AutoQuant D002 修正启动路径后完成一轮实验和评价，自主收录一项因子。原生研究窗口 ARR 从 4.3014% 到 5.6146%，IR 从 0.6052 到 0.6153，MDD 从 −10.7531% 到 −13.5392%。[AutoQuant D002 研究轨迹](../runs/factor_research_v2/development-pilot-01/methods/autoquant/D002/seed-42/research/report.md)

RD-Agent D002 在预算截止前完成 5 轮反馈，接受第 1 和第 3 批，冻结 3 个新增因子。其选中库在原生研究窗口的 ARR 为 6.1380%，IR 为 0.6755。共 7 次训练尝试、95 次有回执的模型调用，输入／输出 Token 为 264,751／36,477。[RD-Agent D002 原生轨迹](../runs/factor_research_v2/development-pilot-01/evaluations/rd_agent/D002/seed-42/frozen/progress.csv)

| Seed 提交 | 核验键 | 缺失掩码差异 | 有限值超出容差 | 数值等价 |
| --- | ---: | ---: | ---: | --- |
| AutoQuant D001 修复 | 918,176 | 4,906 | 264,507 | 否 |
| RD-Agent D001 | 918,176 | 0 | 193,344 | 否 |
| AutoQuant D002 | 918,176 | 40,908 | 255,275 | 否 |
| RD-Agent D002 | 918,176 | 0 | 701,390 | 否 |
| AutoQuant D003 | 918,176 | 0 | 0 | 是 |
| RD-Agent D003 | 918,176 | 19,981 | 0 | 否 |
| 独立 D003 对 Alpha20 VSTD5 | 918,176 | 0 | 0 | 是 |

RD-Agent D001 分别给无效增长率分量置零，其他有效分量仍可进入因子。AutoQuant D002 的表达式没有显式检查完整滚动窗口及所有价格分母。RD-Agent D002 用 `t−19` 和 `t−59` 作为回报起点，参考实现使用 `t−20` 和 `t−60`。正式任务应分别写清收益率的回溯距离和滚动统计的窗口边界。最终选中库和参考 Seed 的投资表现使用独立评价。[RD-Agent D001 数值核验](../runs/factor_research_v2/development-pilot-01/evaluations/rd_agent/D001/seed-42/seed_submission/accuracy.json) · [AutoQuant D002 数值核验](../runs/factor_research_v2/development-pilot-01/evaluations/autoquant/D002/seed-42/seed_submission/accuracy.json) · [RD-Agent D002 数值核验](../runs/factor_research_v2/development-pilot-01/evaluations/rd_agent/D002/seed-42/seed_submission/accuracy.json)

[本次 Pilot 状态](../runs/factor_research_v2/development-pilot-01/pilot_status.json) · [AutoQuant D001 原始研究](../runs/factor_research_v2/development-pilot-01/methods/autoquant/D001/seed-42/research/report.md) · [RD-Agent D001 预算内轨迹](../runs/factor_research_v2/development-pilot-01/evaluations/rd_agent/D001/seed-42/frozen/progress.csv)

AutoQuant D003 正确复现 VSTD5，且将它作为新增因子收录。新旧表达式仅空格不同。基准导出用 `V2_SELECTED_001` 区分同名列，保留公式、原名和接纳决定，供独立评价重复收录的实际影响。[AutoQuant D003 数值核验](../runs/factor_research_v2/development-pilot-01/evaluations/autoquant/D003/seed-42/seed_submission/accuracy.json) · [D003 冻结库](../runs/factor_research_v2/development-pilot-01/evaluations/autoquant/D003/seed-42/frozen/best_factor_library.json)

RD-Agent D003 在预算内完成 6 轮反馈，冻结初始 VSTD5 复刻和 4 个衍生因子。首个实现要求 5 个有效成交量观测，Alpha20 的 Qlib 版本允许窗口前部使用较少的有效观测。两者共同有限的 868,368 个位置数值一致，缺失掩码有差异。[RD-Agent D003 轨迹](../runs/factor_research_v2/development-pilot-01/evaluations/rd_agent/D003/seed-42/frozen/progress.csv) · [数值核验](../runs/factor_research_v2/development-pilot-01/evaluations/rd_agent/D003/seed-42/seed_submission/accuracy.json)

## Common Evaluation 结果

下表为 2017-01-01 至 2020-08-01 研究反馈窗的成本后 ARR。两套原生研究进程结束后，独立评价以同一 Control 重训并核对样本和标签。

| 任务 | Alpha20 | Alpha20 加原始 Seed | AutoQuant 冻结库 | RD-Agent 冻结库 |
| --- | ---: | ---: | ---: | ---: |
| D001 | 4.7159% | 6.5600% | 8.8161% | 7.5485% |
| D002 | 4.7159% | 6.0315% | 5.6146% | 4.5845% |
| D003 | 4.7159% | 5.9924% | 5.9924% | 7.1145% |

AutoQuant 的 D001 数值来自修复重跑中已完成的预算内冻结库，运行状态为技术失败。D003 中 AutoQuant 收录的因子与基准库 VSTD5 数值等价。[Common 全部指标及执行状态](../runs/factor_research_v2/development-pilot-01/common_results.json)

## 2023–2024 开发 Holdout 结果

| 任务 | Alpha20 ARR | 原始 Seed ARR | AutoQuant 冻结库 ARR | RD-Agent 冻结库 ARR |
| --- | ---: | ---: | ---: | ---: |
| D001 | -0.3876% | 4.0454% | 2.0177% | 5.8217% |
| D002 | -0.3876% | 6.3898% | 2.1330% | 0.0714% |
| D003 | -0.3876% | 3.8939% | 3.8181% | 2.8728% |

| 任务 | 方法 | ΔARR 对 Alpha20（百分点） | ΔARR 对 Seed（百分点） | ΔIR 对 Alpha20 | MDD | ΔIC 对 Alpha20 | ΔRank IC 对 Alpha20 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| D001 | AutoQuant | +2.4053 | -2.0277 | +0.25898 | -16.5832% | +0.00292 | +0.00311 |
| D001 | RD-Agent | +6.2093 | +1.7763 | +0.69288 | -9.8248% | +0.00769 | +0.01173 |
| D002 | AutoQuant | +2.5206 | -4.2568 | +0.27777 | -11.6332% | -0.00043 | -0.00210 |
| D002 | RD-Agent | +0.4589 | -6.3185 | +0.05463 | -12.1843% | -0.00124 | -0.00489 |
| D003 | AutoQuant | +4.2057 | -0.0758 | +0.49263 | -8.6912% | -0.00080 | -0.00057 |
| D003 | RD-Agent | +3.2604 | -1.0211 | +0.35350 | -13.7634% | -0.00121 | -0.00208 |

正常任务观测到 2/2 组配对。相对 Alpha20 的平均 Holdout ΔARR 为 AutoQuant +2.4629 个百分点、RD-Agent +3.3341 个百分点、原始参考 Seed +5.6052 个百分点。AutoQuant 减 RD-Agent 的平均配对差为 -0.8712 个百分点。

两项正常任务的四份冻结库中，有 1 份 ARR 高于对应的原始 Seed。六个冻结库均通过两个历史截断点的前缀不变性检查。D001 的 AutoQuant 预算内冻结库进入配对收益统计，技术失败仍计入执行状态。完整回执包含 ICIR、Rank ICIR、CR、资源和逐方法结果。[独立评价汇总](../runs/factor_research_v2/development-pilot-01/evaluation_summary.json)

## Pilot 验收与正式任务状态

六次方法任务中 5 次达到执行成功条件。AutoQuant D001 的反思阶段技术失败使本次 Pilot 未通过正式任务冻结门槛。正式 30 项仍待冻结。P1 固定候选池和离线选择对照已经落地，原生选择与终止分叉及 P2 扩容收益实验尚未执行。当前收益使用此前已看过的开发 Holdout，正式窗口候选保留为 2025-09-30 至 2026-09-14。

## 历史报告索引

历史报告保留原日期、环境和指标口径。旧 Hypothesis-to-Alpha 任务和运行回执供追溯，旧 WSL、Docker、模型转发和语义评分入口已经退役。历史命令以本节和当前运行手册为准。

| 报告 | 汇总事项 |
| --- | --- |
| [AutoQuant 当前架构](AUTOQUANT_CURRENT_ARCHITECTURE.md) | Web、研究引擎和 Qlib 工件的原始边界。 |
| [Headless Research CLI](HEADLESS_RESEARCH_CLI.md) | 产品研究及既有 Recorder 评价接口。V2 复用无界面研究引擎和官方评价工具。 |
| [Qlib 基准对齐](QLIB_BENCHMARK_ALIGNMENT.md) · [真实数据校验](QLIB_REAL_DATA_VALIDATION.md) | 固定 Qlib 协议、数据来源、样本和标签回执。 |
| [RD-Agent 就绪](RD_AGENT_BENCHMARK_READINESS.md) · [自主基准最终对齐](RD_AGENT_BENCHMARK_FINAL_ALIGNMENT.md) | 静态 B0–B4、Alpha158 与 Alpha360 一致性、Alpha20 初始库及此前的启动验收。 |
| [Hypothesis-to-Alpha 就绪](HYPOTHESIS_BENCHMARK_READINESS.md) · [归档任务](../benchmarks/hypothesis/README.md) | V1 固定任务、配对、语义和数值检查的历史口径。 |
| [V1 D001 Pilot](HYPOTHESIS_PILOT_D001.md) · [V1 D002 Pilot](HYPOTHESIS_PILOT_D002.md) | 保留模型、候选、失败、Common 与 Holdout 原始记录。V1 与 V2 同号任务使用不同输入。 |
| [Windows 原生优化验证](WINDOWS_NATIVE_BENCHMARK_OPTIMIZATION.md) | CPU 和 Qlib 缓存、Recorder、时钟及 Windows 进程验证。V2 沿用其可用的 CPU 配置。 |

本轮整理只运行离线回归、服务联通检查、原生输入预检及已存档结果核验。V2 表格保留原 Pilot 的结果，正式任务验收状态沿用已冻结清单。

| 整理后的验收 | 结果 |
| --- | --- |
| 后端完整离线回归 | 452 通过，4 跳过 |
| 前端 | 生产构建成功，68 项测试通过 |
| 前后端联通 | 临时本地服务的 `/api/health` 和构建后的前端首页都返回 HTTP 200 |
| 独立 Benchmark | 18 项离线测试通过。既有 Pilot 的 6 份冻结库通过指纹复核，任务执行状态保持 5/6 |
| 原生研究输入 | 截断行情、RD-Agent 投影及已核验的本地适配指纹匹配 |
