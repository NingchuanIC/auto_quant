# D002 开放假设原生 Pilot

> 历史报告。报告状态以文内日期为准。当前入口及各阶段结果见 [Benchmark 汇总](FACTOR_RESEARCH_BENCHMARK_V2.md)。

2026-12-02，北京时间。AutoQuant Full 自行结束，保留了两个因子。RD-Agent Guided 完成两组配对训练和回测，第一轮候选被拒，第二轮的反馈因模型转发故障中断。两边的预算内选择已冻结，Common Evaluation、前缀检查和独立 Holdout 均已完成。

> 成交量的相对变化越小，短期价格信号是否越稳定？

两方使用 D002 原文、DeepSeek `deepseek-flash`、Seed 42、同一截断的 CSI300 行情和 Alpha20 起点。实验顺序为 AutoQuant Full、RD-Agent Guided 各最多 1,800 秒。两边使用已有 Windows 原生 Conda、12 个逻辑处理器、CPU LightGBM 12 线程、2 个 Qlib workers。研究视图最后交易日为 2020-08-04，原生反馈窗口为 2017-01-01 至 2020-08-01。独立 Holdout 窗口为 2023-01-01 至 2024-12-31。[任务原文](../benchmarks/hypothesis/development_tasks.jsonl) · [批次计划](../runs/hypothesis_benchmark/native-real-d002-01/task_manifest.json)

| 运行记录 | AutoQuant Full | RD-Agent Guided |
| --- | ---: | ---: |
| 完成配对训练和回测 | 1 轮 | 2 轮 |
| 完成研究反馈及接受／拒绝决策 | 1 轮 | 1 轮 |
| 根据上一轮实验反馈完成的后续配对 | 0 轮 | 1 轮 |
| 模型拟合 | 2 次 | 4 次 |
| 候选定义 | 2 个 | 4 个 |
| 冻结库新增 | 2 个 | 0 个 |
| 实际研究耗时 | 307.75 秒 | 1,390.62 秒 |
| 模型用量回执 | 52 | 25 |
| 输入／输出 token | 691,908／23,453 | 53,097／6,643 |

初始 Alpha20 因子库为 RESI5、WVMA5、RSQR5、KLEN、RSQR10、CORR5、CORD5、CORR10、ROC60、RESI10、VSTD5、RSQR60、CORR60、WVMA60、STD5、RSQR20、CORD60、CORD10、CORR20、KLOW。两边均从 Alpha20 比较新增候选，RD-Agent 第一轮拒绝后第二轮继续使用 Alpha20。下表中的对照成绩来自各方法自己的原生反馈流程。跨方法比较使用独立 Common Evaluation。[冻结初始库](../runs/hypothesis_benchmark/native-real-d002-01/methods/autoquant/D002/seed-42/research/initial_factors.json)

## 研究轨迹

### AutoQuant Full

AutoQuant 把每日相对量变定义为 VolumeRelChangeAbs，即 `Abs($volume / Ref($volume, 1) - 1)`，把短期价格信号定义为 Momentum5，即 `$close / Ref($close, 5) - 1`。Treatment 把二者同时加入 Alpha20。完成 1 轮配对实验、2 次模型拟合。Control 和 Treatment 的纯拟合分别耗时 1.23 和 1.08 秒。配对实验阶段耗时 54.64 秒，评价阶段耗时 98.34 秒，研究总耗时 307.749 秒。52 次逻辑模型请求都有用量回执，输入 691,908 token、输出 23,453 token。[原生研究轨迹](../runs/hypothesis_benchmark/native-real-d002-01/methods/autoquant/D002/seed-42/research/report.md) · [拟合计时](../runs/hypothesis_benchmark/native-real-d002-01/methods/autoquant/D002/seed-42/research/events.jsonl) · [用量](../runs/hypothesis_benchmark/native-real-d002-01/methods/autoquant/D002/seed-42/research/summary.json)

IC 增加 0.002842，达到既定接受门槛，两个因子被保留。Agent 随后自行结束，将 D002 判为证据不足。它指出本轮只测到两项特征加入模型的整体增量，未分别测量低、高量变组的价格信号稳定性，且 IC 与 Rank IC 的方向不一致。Agent 自主调用了假设、准备、实验、评价和报告阶段。报告阶段解读了收益、换手、成本和信号指标。记录中没有独立的分组诊断工具调用，也没有第二轮因子变更。[阶段与诊断](../runs/hypothesis_benchmark/native-real-d002-01/methods/autoquant/D002/seed-42/research/iterations/001/001/records.json) · [冻结因子库](../runs/hypothesis_benchmark/native-real-d002-01/evaluations/autoquant/D002/seed-42/frozen/best_factor_library.json)

### RD-Agent Guided Research

真实模型在可行性阶段判断 D002 可检验。第一轮构造了三个量变指标。VOL_STD_RATIO_5D 是 5 日成交量标准差除以均值，VOL_ABS_CHG_RATIO_5D 是 `abs(V[t]/V[t-1] - 1)` 的 5 日均值，VOL_CV_10D 是 10 日成交量标准差除以均值。第一轮配对训练和回测阶段耗时 287.62 秒，预算开始后 578.92 秒完成反馈。反馈指出新增特征提高 IC，但降低成本后 ARR 和 IR、扩大回撤，因此拒绝整批候选，并提出以自身历史分布衡量量变稳定性。Agent 将 IC 提升视为部分支持，实验始终测的是组合结果。[可行性判定](../runs/hypothesis_benchmark/native-real-d002-01/methods/rd_agent/D002/seed-42/native/guided_feasibility.json) · [第一轮假设、公式和反馈](../runs/hypothesis_benchmark/native-real-d002-01/evaluations/rd_agent/D002/seed-42/research_trajectory.json)

第二轮根据第一轮反馈，生成 VOL_CV_20D_ZSCORE_20D。实际代码先算 20 日成交量变异系数，再用这条序列的 20 日滚动均值和标准差做 Z-score。以 Alpha20 为基准的配对训练和回测耗时 756.30 秒，在预算开始后 1,366.46 秒完成。Treatment 的 ARR、IR 和 MDD 优于本轮 Control，Rank IC 下降。随后反馈阶段遭模型转发器连续返回 HTTP 502，重试耗尽后于运行第 1,390.62 秒退出。第二轮有新研究方向和实验结果，但没有接受或拒绝决策。第三轮未产出可核验的实验或反馈。冻结器按最后一轮完成的反馈保留 Alpha20。故障重试没有计为研究迭代。[第二轮实际 Python](../runs/hypothesis_benchmark/native-real-d002-01/methods/rd_agent/D002/seed-42/native/workspaces/8b733107fdca46c092a11ac3d3c8334d/factor.py) · [第二轮原生指标](../runs/hypothesis_benchmark/native-real-d002-01/methods/rd_agent/D002/seed-42/native/workspaces/e2bd6c70b80e4d39808659914208f244/qlib_res.csv) · [退出回执](../runs/hypothesis_benchmark/native-real-d002-01/methods/rd_agent/D002/seed-42/supervisor.json)

RD-Agent 共 25 份成功模型用量回执，输入 53,097 token、输出 6,643 token。按阶段完成时间，可行性回执为 147/62，至第一轮反馈和第二轮提案完成为 41,085/4,902，其后为 11,865/1,679（输入/输出）。原生工作流有重叠步骤，故第一、第二轮的提案用量无法按轮准确切分。模型成本无账单回执。第二轮实际重训了 Alpha20 Control。四次拟合的时长纳入各轮配对阶段用时，现有日志没有一致的逐次纯拟合计时。[用量回执](../runs/hypothesis_benchmark/native-real-d002-01/evaluations/rd_agent/D002/seed-42/frozen/native_usage.json) · [运行日志](../runs/hypothesis_benchmark/native-real-d002-01/methods/rd_agent/D002/seed-42/native/runner.log)

| 原生研究反馈 | IC | Rank IC | ARR | IR | MDD |
| --- | ---: | ---: | ---: | ---: | ---: |
| AutoQuant 第一轮 Control | 0.026589 | 0.038225 | 0.043014 | 0.605222 | -0.107531 |
| AutoQuant 第一轮 Treatment | 0.029431 | 0.032587 | 0.047671 | 0.531609 | -0.105092 |
| RD-Agent 两轮 Control | 0.027299 | 0.039474 | 0.039913 | 0.547400 | -0.117311 |
| RD-Agent 第一轮 Treatment | 0.030995 | 0.031664 | 0.037524 | 0.415211 | -0.155890 |
| RD-Agent 第二轮 Treatment | 0.029334 | 0.032278 | 0.051866 | 0.571879 | -0.097934 |

## 冻结与独立评价

AutoQuant 冻结 Alpha20 加 VolumeRelChangeAbs、Momentum5。RD-Agent 冻结 Alpha20，其第二轮未获得决策的候选未进入评价。Common 与 Holdout 的基线均使用同种子 Alpha20。 [AutoQuant 冻结回执](../runs/hypothesis_benchmark/native-real-d002-01/evaluations/autoquant/D002/seed-42/frozen/freeze.json) · [RD-Agent 冻结回执](../runs/hypothesis_benchmark/native-real-d002-01/evaluations/rd_agent/D002/seed-42/frozen/freeze.json)

AutoQuant 两个因子均通过 2018-12-28 和 2019-12-31 两个物理截断点。两个截点分别覆盖 802,976 和 876,176 个键，缺失掩码一致，所有有限值最大绝对误差为 0。RD-Agent 冻结库无新增 Python 因子，前缀检查通过，新增因子数为 0。 [AutoQuant 前缀检查](../runs/hypothesis_benchmark/native-real-d002-01/evaluations/autoquant/D002/seed-42/prefix_audit.json) · [RD-Agent 前缀检查](../runs/hypothesis_benchmark/native-real-d002-01/evaluations/rd_agent/D002/seed-42/prefix_audit.json)

### Common Evaluation（研究反馈窗口）

| 因子库 | IC | Rank IC | ARR | IR | MDD |
| --- | ---: | ---: | ---: | ---: | ---: |
| Alpha20 对照／RD-Agent 冻结库 | 0.030119 | 0.033311 | 0.047159 | 0.529095 | -0.154842 |
| AutoQuant 冻结库 | 0.029431 | 0.032587 | 0.047671 | 0.531609 | -0.105092 |
| AutoQuant 相对 Alpha20 | -0.000688 | -0.000724 | +0.000512 | +0.002514 | +0.049750 |
| RD-Agent 相对 Alpha20 | +0.000000 | +0.000000 | +0.000000 | +0.000000 | +0.000000 |

### 独立 Holdout（2023-01-01 至 2024-12-31）

| 因子库 | IC | Rank IC | ARR | IR | MDD |
| --- | ---: | ---: | ---: | ---: | ---: |
| Alpha20 对照／RD-Agent 冻结库 | 0.005556 | -0.002600 | -0.003876 | -0.046821 | -0.159404 |
| AutoQuant 冻结库 | 0.005562 | -0.005164 | 0.031957 | 0.296775 | -0.174426 |
| AutoQuant 相对 Alpha20 | +0.000007 | -0.002564 | +0.035833 | +0.343596 | -0.015022 |
| RD-Agent 相对 Alpha20 | +0.000000 | +0.000000 | +0.000000 | +0.000000 | +0.000000 |

增量按 Treatment 减 Alpha20 计算。MDD 为带符号的最大回撤，正增量表示回撤变浅。独立 Holdout 的评价结果从评估目录读取，未回传 Agent。 [AutoQuant 评价回执](../runs/hypothesis_benchmark/native-real-d002-01/evaluations/autoquant/D002/seed-42/score.json) · [RD-Agent 评价回执](../runs/hypothesis_benchmark/native-real-d002-01/evaluations/rd_agent/D002/seed-42/score.json)

## 执行边界和技术问题

按用户最新指令，运行时取消了额外 AppContainer 验收条件。AutoQuant 直接在可信原生研究进程调用模型。RD-Agent 从宿主转发器获得模型响应，生成代码在默认受限工作区中以原生进程执行。第一轮候选代码的检查等待计入研究用时，转发密钥没有传给候选进程。两个研究进程、候选计算及独立评价均未使用 WSL。两个研究流程停止后才开始独立评价。日志另外记录了多次请求文件的 Windows `PermissionError`，第一轮编码在重试后继续。第二轮反馈的 HTTP 502 由宿主转发器标记为传输失败，底层异常类型没有留存，无法进一步定位。[先前 AppContainer 探针](../.runtime/d002-access-check/Candidate/registry-result.json)

