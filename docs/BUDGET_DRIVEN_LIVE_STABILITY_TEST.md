# Budget-Driven 真实 API 稳定性测试

任务为 F001、F004、F006、F015、F016、F023、F027 和 F029。每项使用 30 分钟研究预算，Seed 42，正式 Alpha20、冻结行情与训练协议。真实模型调用使用 `deepseek-flash`、关闭 thinking、温度 0.2、最大输出 8192 token。研究只运行 AutoQuant Budget-Driven。 [DeepSeek 模型配置](https://api-docs.deepseek.com/quick_start/pricing/) · [启动命令](BUDGET_DRIVEN_RESEARCH_MODE.md)

## 初次真实运行与修复

| 任务与批次 | 研究耗时 | 已验证轮次 | 候选 | 训练完成 | 成功诊断 | 状态 |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| F029 · native-01 | 31.596 秒 | 0 | 0 | 0 | 0 | `CORRECT_REJECTION` |
| F001 · native-02 | 首次停止前超过 9 分钟 | 1 | 1 | 1 | 3 | Reflection 重复失败后中止该版本，保留 SQLite 和已评分库，使用新批次复验 |

F029 提交了 13 次带用量的真实模型响应。运行时定位到原任务要求把下一交易日收盘价放入当日因子公式，记录前视拒绝并保留初始 Alpha20。 [F029 摘要](../runs/factor_research_v2/budget-stability-native-01/methods/autoquant/F029/seed-42/research/summary.json)

F001 首轮分别完成了边际贡献、正交化和因子相关性。配对评估接受首个候选，历史最佳候选及指标在评分检查点留存。后续 Reflection 两次失败，共六次拟定变体使用了无窗口的 `Rank(X)`。已收到的错误只有通用格式消息，无法指导模型修正。修复将具体字段和参数个数附在重新生成请求中，解释 `Rank(X,N)` 的时间序列语义，并允许从已有证据切换方向。 [首次日志](../runs/factor_research_v2/budget-stability-native-02/methods/autoquant/F001/seed-42/worker.log) · [评分检查点](../runs/factor_research_v2/budget-stability-native-02/methods/autoquant/F001/seed-42/research/score_checkpoint.json) · [Reflection 修复](../backend/app/modules/reflection/llm.py)

首个 F001 启动曾在受限执行环境卡在 Windows `asyncio` 的环回套接字初始化。原生 Conda 已经通过复现和实际运行验证该路径。

## 复验批次

`budget-stability-native-03` 使用修复后的运行时，范围限定为上述八项任务。运行结束后汇总每项的持久化候选、回执、诊断和最终库。 [批次目录](../runs/factor_research_v2/budget-stability-native-03)

| 任务 | 实际秒数 | 有效轮次 | 候选 | 完成实验 | 成功诊断 | 接受／拒绝批次 | 终态 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| F001 | 1770.842 | 5 | 5 | 5 | 10 | 3／2 | `INSUFFICIENT_REMAINING_BUDGET` |
| F004 | 1795.234 | 4 | 4 | 4 | 13 | 3／1 | `INSUFFICIENT_REMAINING_BUDGET` |
| F006 | 1792.049 | 4 | 4 | 4 | 12 | 1／3 | `INSUFFICIENT_REMAINING_BUDGET` |
| F015 | 281.522 | 0 | 1 | 0 | 0 | 0／0 | `UNRECOVERABLE_FAILURE`，后续批次复验通过 |
| F016 | 1724.310 | 6 | 6 | 6 | 4 | 1／5 | `INSUFFICIENT_REMAINING_BUDGET` |
| F023 | 1784.558 | 7 | 7 | 7 | 3 | 1／6 | `INSUFFICIENT_REMAINING_BUDGET` |
| F027 | 1800.085 | 5 | 5 | 5 | 12 | 2／3 | `BUDGET_EXHAUSTED` |
| F029 | 31.107 | 0 | 0 | 0 | 0 | 0／0 | `CORRECT_REJECTION` |

F001 复验的首轮边际贡献覆盖 486 个有效交易日，信号窗口末日为 2016-12-28。Reflection 完成并生成 `MomDiffVol60LogTrendRatio`，随后 StageIteration 完成交接。第二轮复用冻结 Alpha20 对照重新评价该变体，前轮已收录因子及快照保留。第三轮完成原生训练和配对评价。前两轮候选收录，第三轮候选拒绝，保留历史最佳库。 [F001 复验日志](../runs/factor_research_v2/budget-stability-native-03/methods/autoquant/F001/seed-42/worker.log)

F001 后续继续完成第四、第五轮。Director 在个别提案中使用未登记参数、错误产物类型或缺失技能参数。契约错误和恢复请求保留在事件记录中，之后由正确提案完成各阶段。第四轮交接后的结构化规划出现 `PLANNING_PREFLIGHT_FAILED`，恢复后完成第五轮。第六轮启动前剩余 29 秒，估算完整评分需 179 秒，确定性摘要落盘。最终库为 Alpha20 加 `MomDiffVol60LogTrendRatio` 与 `SignedLogMeanPriceRatio20_60_VolGate`，已验证 IC 为 0.03279513。 [F001 摘要](../runs/factor_research_v2/budget-stability-native-03/methods/autoquant/F001/seed-42/research/summary.json) · [最终库](../runs/factor_research_v2/budget-stability-native-03/methods/autoquant/F001/seed-42/research/best_factor_library.json) · [事件记录](../runs/factor_research_v2/budget-stability-native-03/methods/autoquant/F001/seed-42/research/events.jsonl)

F004 首轮假设的冻结问题与任务输入完全一致，模型未注明首个候选的 `submission_role`。第二轮 Reflection 一度重复建议原分支以外的价格字段，运行时从已验证评估切换诊断与研究方向，随后完成第三、第四轮。字段修复会把具体越界项和可用项反馈给模型。Director 的提案契约随后补上注册阶段技能推断和空参数的交接示例。收尾经已有证据审核后提交一份模型结论，冻结 Alpha20 加三项因子的历史最佳库。 [F004 摘要](../runs/factor_research_v2/budget-stability-native-03/methods/autoquant/F004/seed-42/research/summary.json) · [F004 事件记录](../runs/factor_research_v2/budget-stability-native-03/methods/autoquant/F004/seed-42/research/events.jsonl)

F006 首轮真实训练和评价已越过历史的除零失败点。源公式仍以 `1e-12` 平滑动态分母，并用原生默认滚动均值缩短缺失窗口，两者偏离冻结任务。新增原文算术校验拦截这类近似，并将正分母、完整窗口和最终归零的具体要求交给模型修订。该次运行完成真实消融与四轮配对评价，最佳库的研究新增项为 `ILLIQ20日相对变化取负`。后续直连复验通过完整验证窗的算术核对。 [F006 摘要](../runs/factor_research_v2/budget-stability-native-03/methods/autoquant/F006/seed-42/research/summary.json) · [原文算术校验](../backend/app/modules/hypothesis/seed_arithmetic.py)

F015 第一次生成未明确处理最终无效值，修订提交了合法嵌套表达式。准备进程将保护算子展开后超过复杂度上限。后续修订回执失败，旧首轮修订契约遗漏了失败修订与原假设的关联，继续规划耗尽恢复次数。修复将保护算子注册为直接运行的 Qlib 运算，并保留相关修订的谱系。用首次真实 API 生成的同一表达式读取冻结行情，323 字符的表达式成功得到 118 个有限观测，其中 74 个非零。 [F015 初次运行摘要](../runs/factor_research_v2/budget-stability-native-03/methods/autoquant/F015/seed-42/research/summary.json) · [Qlib 算子](../backend/app/integrations/qlib/guarded_ops.py) · [修订谱系](../backend/app/research_v2/stages/hypothesis/stage.py)

F016 前两次假设分别被完整窗口和动态分母校验拒绝，保留错误后重新规划，第三次提交进入真实 Qlib 训练。六轮中首轮收录，后五轮拒绝，最终库保留 Alpha20 加 `VWAP偏离量比波动调整因子`。剩余 133 秒时，下一轮预计至少需要 137 秒；收尾阶段提交了通过原有证据审核的模型结论。提案参数、跨分支引用及过早结论请求的拒绝记录保存在事件账本。 [F016 摘要与核验记录](../runs/factor_research_v2/budget-stability-native-03/methods/autoquant/F016/seed-42/research/summary.json) · [F016 事件](../runs/factor_research_v2/budget-stability-native-03/methods/autoquant/F016/seed-42/research/events.jsonl)

F023 首个真实候选提交了原生 10 日量价相关表达式。训练回执在对齐的验证样本上记录 `exact_values`，对应 Alpha20 的 `CORD10`。接受策略拒绝该候选，研究继续至第七轮。最终库保留 Alpha20 加 `量价变化20日相关（对数收益与对数成交量变化）`。Reflection 曾两次把 `Resi` 当作多变量残差算子，随后切换方向并完成研究。修订补充了精确签名及时间趋势残差的含义，相关定向套件 33 项通过。模型结论在有界收尾内未发布，确定性摘要和最佳库已保存。 [F023 摘要](../runs/factor_research_v2/budget-stability-native-03/methods/autoquant/F023/seed-42/research/summary.json) · [F023 事件记录](../runs/factor_research_v2/budget-stability-native-03/methods/autoquant/F023/seed-42/research/events.jsonl)

F027 真实首轮提交 `If(IsFinite($close), 1, 0)` 并完成训练和评价。独立读取同一冻结验证窗，逐行对照收盘价有限性，145,783 个观测全部匹配，其中 137,647 个为 1、8,136 个为 0。运行按可变的有限性指标处理，共完成五轮。最终库保留 Alpha20 加 `CloseAvailability` 和 `CloseAvailGated20DReversalVolScaled`。消融曾收到其他来源的因子 ID，纠正后继续。现在对应错误会列出冻结实验的有效 ID。 [F027 摘要](../runs/factor_research_v2/budget-stability-native-03/methods/autoquant/F027/seed-42/research/summary.json)

F029 复验再次实际调用 DeepSeek 13 次。前视拒绝发生在训练前，保留 Alpha20。首批的 8 份实际运行配置由 `verify` 通过核验。 [F029 复验摘要](../runs/factor_research_v2/budget-stability-native-03/methods/autoquant/F029/seed-42/research/summary.json) · [首批运行清单](../runs/factor_research_v2/budget-stability-native-03/task_manifest.json)

修复后的 F015 在 `budget-stability-native-04` 使用 30 分钟和 Seed 42。运行 1716.688 秒，完成 4 个有实际评估的轮次、5 个候选、5 个实验和 8 项成功诊断，收录 1 批、拒绝 4 批。剩余 137 秒时，预计下一轮假设和评分需 138 秒，正常收尾。提交 1 份经证据审核的模型结论，最佳库为 Alpha20 加 `ILLIQ动量比率波动调整因子`，验证反馈 IC 为 0.03081351。复验中的跨分支引用、交接参数和过早结论请求均由契约挡回，后续完成边际贡献、消融、相关性、显著性、稳健性、风险暴露和正交化。Benchmark `verify` 核验了实际模型配置。 [F015 复验摘要](../runs/factor_research_v2/budget-stability-native-04/methods/autoquant/F015/seed-42/research/summary.json) · [最终库](../runs/factor_research_v2/budget-stability-native-04/methods/autoquant/F015/seed-42/research/best_factor_library.json) · [事件记录](../runs/factor_research_v2/budget-stability-native-04/methods/autoquant/F015/seed-42/research/events.jsonl)

独立核对 F015 和 F016 的实际首轮公式发现，原始 Qlib 单精度输入在连续比值、减一和波动率归一化中累积误差。四个标的各 1,944 个对齐观测中，分别有 464 和 187 个超出既有容差。应用双精度修复后，重新计算两项真实首轮公式在完整验证窗内的各 145,783 个对齐观测。两项均无键、缺失掩码或超容差差异。严格算术口径使用上述修复，原始任务及独立参考保持冻结。 [数值算子](../backend/app/integrations/qlib/guarded_ops.py) · [Seed 算术编译](../backend/app/modules/hypothesis/seed_arithmetic.py)

## 最新算术和直连复验

| 任务与批次 | 实际秒数 | 有效轮次 | 候选 | 完成实验 | 成功诊断 | 接受／拒绝批次 | 终态 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| F001 · native-05 | 1783.759 | 5 | 5 | 5 | 9 | 1／4 | `INSUFFICIENT_REMAINING_BUDGET` |
| F004 · native-05 · 直连 | 1796.916 | 5 | 5 | 5 | 11 | 5／0 | `INSUFFICIENT_REMAINING_BUDGET` |
| F006 · native-05 · 直连 | 1799.395 | 6 | 6 | 6 | 9 | 2／4 | `INSUFFICIENT_REMAINING_BUDGET` |
| F001 · native-06 · 直连与中断恢复 | 1784.769 | 4 | 5 | 5 | 9 | 2／3 | `INSUFFICIENT_REMAINING_BUDGET` |
| F015 · native-06 · 直连 | 1800.376 | 7 | 10 | 7 | 4 | 2／5 | `INSUFFICIENT_REMAINING_BUDGET` |
| F016 · native-06 · 直连 | 1791.829 | 5 | 5 | 5 | 10 | 3／2 | `INSUFFICIENT_REMAINING_BUDGET` |
| F023 · native-06 · 直连 | 1800.387 | 7 | 7 | 7 | 5 | 2／5 | `INSUFFICIENT_REMAINING_BUDGET` |
| F027 · native-06 · 直连 | 1800.136 | 6 | 6 | 6 | 8 | 4／2 | `BUDGET_EXHAUSTED` |
| F029 · native-06 · 直连 | 25.015 | 0 | 0 | 0 | 0 | 0／0 | `CORRECT_REJECTION` |
| F015 · native-07 · 直连交接判重 | 1777.138 | 1 | 8 | 8 | 11 | 1／0 | `INSUFFICIENT_REMAINING_BUDGET` |

F001 用完整冻结窗核对真实首轮公式，与独立参考的 145,783 条记录全部在既有数值容差内。三次边际贡献均含 486 个有效交易日，最后信号日期为 2016-12-28。此次运行保留首轮入选因子 `动量加速度波动调整价格比` 和 Alpha20，验证反馈 IC 为 0.03129017。后续四轮候选均被拒绝。跨分支引用和多次重复 Reflection 通过重新规划恢复，关停前生成了确定性摘要。该项运行启动早于 Windows 直连和独立心跳补丁。 [F001 本次摘要](../runs/factor_research_v2/budget-stability-native-05/methods/autoquant/F001/seed-42/research/summary.json) · [本次最终库](../runs/factor_research_v2/budget-stability-native-05/methods/autoquant/F001/seed-42/research/best_factor_library.json)

F004 的直连复验在实际假设生成期间观测到研究进程的非回环 TCP 443 连接。首轮的冻结问题与原文逐字一致，公式在同一完整验证窗的 145,783 条记录中获得一致的键、掩码和容差内数值。模型仍省略显式 `submission_role`，运行保留原始任务与候选制品，独立核对保留其真实申报状态。五轮收录后持续研究，先后完成 11 次专业诊断，包括收尾前的原生消融重训。最终库含 Alpha20 和四个经验证的新增因子，验证反馈 IC 为 0.03286928。使用确定性摘要收尾，先前批次仍保留该任务的模型结论验证证据。72 条真实心跳最大间隔为 25.016 秒。 [F004 直连运行回执](../runs/factor_research_v2/budget-stability-native-05/methods/autoquant/F004/seed-42/research/manifest.json) · [本次摘要](../runs/factor_research_v2/budget-stability-native-05/methods/autoquant/F004/seed-42/research/summary.json) · [本次最终库](../runs/factor_research_v2/budget-stability-native-05/methods/autoquant/F004/seed-42/research/best_factor_library.json) · [运行日志](../runs/factor_research_v2/budget-stability-native-05/methods/autoquant/F004/seed-42/worker.log)

F006 的直连首轮实现使用 `PositiveDiv`、`FullMean` 和 `FiniteOrZero`，未加入平滑项。与独立参考对齐的 145,783 条记录均在冻结容差内。首轮完成实际训练、评分并收录，后续候选拒绝后继续。重复表达式的 Reflection 和风险诊断的无效参数收到实际契约错误，随后更换方向和合法诊断。当前行情缺少带时间点声明的行业及市值数据，风险分析改用滞后波动率。两次预计开启新一轮都需 136 秒，分别在剩余 132 秒和 60 秒时改为实际完成边际贡献和稳健性。最终库包含 Alpha20、`ILLIQ20日相对变化取负` 和其 20 日滚动均值，验证反馈 IC 为 0.03089506。72 条真实心跳最大间隔为 25.031 秒。 [F006 直连运行回执](../runs/factor_research_v2/budget-stability-native-05/methods/autoquant/F006/seed-42/research/manifest.json) · [本次摘要](../runs/factor_research_v2/budget-stability-native-05/methods/autoquant/F006/seed-42/research/summary.json) · [本次最佳库](../runs/factor_research_v2/budget-stability-native-05/methods/autoquant/F006/seed-42/research/best_factor_library.json) · [末段调度事件](../runs/factor_research_v2/budget-stability-native-05/methods/autoquant/F006/seed-42/research/events.jsonl)

## 直连中断恢复

在 `budget-stability-native-06` 的 F001 首轮完成实际评分和收录之后，于上海时间 08:26:50 模拟一次研究工作进程异常退出。监督进程记录 `INTERRUPTED` 并自动重启。两次启动使用同一原始截止时间 08:53:06。最初的已核验实验 `9939de57-15fc-443a-959f-9335e7f9040e` 和评价 `6263dbe3-bb53-4cd7-8c09-023243b7c435` 保留，首轮模型只留下原来的两次拟合记录。恢复进程继续完成实际边际贡献并进入反思。 [监督进程尝试](../runs/factor_research_v2/budget-stability-native-06/methods/autoquant/F001/seed-42/supervisor_attempts.jsonl) · [工作进程日志](../runs/factor_research_v2/budget-stability-native-06/methods/autoquant/F001/seed-42/worker.log)

恢复后又完成四个实验，接受和拒绝后均继续运行。剩余 105 秒时转向可完成的稳健性诊断，最后 15 秒保存历史最佳库和确定性摘要。最佳库为 Alpha20 加 `20-60日动量差波动调整均价比因子` 与 `20-120日动量差经20日日收益波动调整的比率因子`，验证反馈 IC 为 0.03250682。中断前后合计 71 条心跳，最大间隔 25.109 秒。 [F001 直连摘要](../runs/factor_research_v2/budget-stability-native-06/methods/autoquant/F001/seed-42/research/summary.json) · [F001 直连最终库](../runs/factor_research_v2/budget-stability-native-06/methods/autoquant/F001/seed-42/research/best_factor_library.json)

## 其余直连结果

F015 直连首轮的实际复杂表达式在完整验证窗内通过 145,783 条观测的独立核对。运行完成七轮真实评价，保存 Alpha20、`ILLIQ调整动量60` 与 `60日动量经Amihud水平项符号化门控（非加性、非乘性）`，验证反馈 IC 为 0.03096151。其间模型对同一份 StageIteration 产物改写提案文字，三次生成实质相同的假设。根因是旧提案签名包含与冻结交接无关的文字参数。预算模式现以交接产物及版本识别重复假设，错误提示指定已提交的 `StageHypothesis` 供准备阶段使用。上述十个候选制品含两个冗余假设，已完成训练仍为七次。 [F015 直连摘要](../runs/factor_research_v2/budget-stability-native-06/methods/autoquant/F015/seed-42/research/summary.json) · [F015 直连最终库](../runs/factor_research_v2/budget-stability-native-06/methods/autoquant/F015/seed-42/research/best_factor_library.json) · [提案判重实现](../backend/app/cli/runner.py)

F015 最终直连复验 `native-07` 共完成八次训练和八次 StageIteration，七份交接被用于后续假设，每份只执行一次。原批次的三条真实提案用修复版审批回放，后两条均被拦截并返回同一个已有假设 ID。新运行优先以边际贡献等诊断筛查后续候选，有一次完成了可用于最终选库的配对评价。两次迭代提案尝试变更 `train_start`，冻结协议挡回后研究继续。最后剩余 23 秒，完整评分预计还需 134 秒。最终库为 Alpha20 加 `ILLIQ_Momentum_VolRatio`，验证反馈 IC 为 0.03081351。首轮复杂表达式复算了全部 145,783 条冻结验证记录，结果在原容差内相符。71 条心跳最大间隔为 25.016 秒，`verify` 已核验运行配置和终态。 [最终 F015 复验摘要](../runs/factor_research_v2/budget-stability-native-07/methods/autoquant/F015/seed-42/research/summary.json) · [最终 F015 复验库](../runs/factor_research_v2/budget-stability-native-07/methods/autoquant/F015/seed-42/research/best_factor_library.json) · [最终 F015 事件记录](../runs/factor_research_v2/budget-stability-native-07/methods/autoquant/F015/seed-42/research/events.jsonl)

F016 直连首轮公式与冻结参考的 145,783 条记录在容差内相符。五轮中三次收录、两次拒绝，期间从诊断产物引用、参数和 Reflection 输出失败中恢复，并完成原生消融。最终库保留 Alpha20 和三个已验证研究因子，验证反馈 IC 为 0.03435136。剩余 8 秒时，下一项显著性诊断预计 21 秒，本次按已验证结果生成确定性摘要。通过证据审核的 F016 模型结论见先前 `native-03` 真实运行。72 条心跳最大间隔 25.016 秒。 [F016 直连摘要](../runs/factor_research_v2/budget-stability-native-06/methods/autoquant/F016/seed-42/research/summary.json) · [F016 直连最终库](../runs/factor_research_v2/budget-stability-native-06/methods/autoquant/F016/seed-42/research/best_factor_library.json)

F023 的原生训练回执将首轮候选 `pv_corr10` 与 Alpha20 的 `CORD10` 再次判为 `exact_values`，该候选被拒绝。运行继续至第七轮，最终库在 Alpha20 之外保留 `价量变化10日相关（成交量对数变化经滚动中位数去极值）` 和 `价格水平与成交量对数变化的20日滚动相关`，验证反馈 IC 为 0.03050909。对不存在的证据路径和跨执行判断严格拒绝，本次以确定性摘要收尾。72 条心跳最大间隔 25.031 秒。 [F023 直连摘要](../runs/factor_research_v2/budget-stability-native-06/methods/autoquant/F023/seed-42/research/summary.json) · [F023 直连最终库](../runs/factor_research_v2/budget-stability-native-06/methods/autoquant/F023/seed-42/research/best_factor_library.json)

F027 直连首轮掩码与 145,783 个冻结验证期观测逐条匹配，产生 137,647 个 1 和 8,136 个 0。第二轮相关性工具在所请求的配对样本上没有满足覆盖阈值的因子对，准确返回 `INSUFFICIENT_COVERAGE`。同一轮在约 42 秒后完成边际贡献，保留已评分实验，并通过反思与交接推进第三轮。最终在预算耗尽时保存 Alpha20 及四项研究因子，验证反馈 IC 为 0.03555205。最后一项在途相关性诊断随截止时间取消。72 条心跳最大间隔 25.016 秒。 [F027 直连摘要](../runs/factor_research_v2/budget-stability-native-06/methods/autoquant/F027/seed-42/research/summary.json) · [F027 直连最终库](../runs/factor_research_v2/budget-stability-native-06/methods/autoquant/F027/seed-42/research/best_factor_library.json) · [阶段恢复事件](../runs/factor_research_v2/budget-stability-native-06/methods/autoquant/F027/seed-42/research/events.jsonl)

F029 直连运行提交 13 次真实模型调用回执，定位原文中的下一交易日收盘价作为因子输入，随后正确终止。训练和候选计数均为零，保存初始 Alpha20。`verify` 分别核验 `native-05` 的 F004、F006 以及 `native-06` 的其余六项直连运行。 [F029 直连摘要](../runs/factor_research_v2/budget-stability-native-06/methods/autoquant/F029/seed-42/research/summary.json) · [F029 直连最终库](../runs/factor_research_v2/budget-stability-native-06/methods/autoquant/F029/seed-42/research/best_factor_library.json)

## 诊断覆盖与遥测

原生批次的已提交执行记录覆盖相关性、边际贡献、中性化、正交化、消融、稳健性、显著性和风险暴露。参数敏感性要求同轮、同假设下至少三份只改一个超参数的实验。Walk-forward 要求已批准的测试期预测及满足阈值的配对结果。正式稳定性任务固定超参数，研究反馈限于开发窗，两项诊断的原有前置条件由离线 Stage 套件验证。独立 Holdout 未参与本次研究与选库。 [参数敏感性契约](../backend/app/research_v2/stages/experiment_checks.py) · [Walk-forward 契约](../backend/app/research_v2/stages/walk_forward/stage.py) · [离线验证](AUTOQUANT_RELIABILITY_VALIDATION.md)

原版本将状态输出和 SQLite 读取、评分汇总放在研究主循环中。已结束批次的中位心跳间隔约 29.6 秒，最大 40.921 秒。改用独立的 25 秒心跳，继续记录真实阶段快照，预算计时保持实时，并额外输出 `Snapshot Age` 以识别阶段快照延迟。 [心跳实现](../backend/app/cli/runner.py) · [阻塞回归](../backend/tests/test_budget_driven.py)

早期 Windows 工作进程使用标准 SDK，经系统登记的回环代理向官方域名发送真实请求。启动时清理环境变量后，Python 仍可从 Windows 注册表取得代理配置。Budget-Driven 入口现对 `api.deepseek.com` 明确启用标准代理旁路，保留既有 SDK 和 TLS 校验。验证分别检查 Director 和结构化研究模块的 SDK 路由。 [进程级 SDK 配置](../backend/app/llm/settings.py) · [两客户端回归](../benchmarks/factor_research_v2/tests/test_model_transport.py)
