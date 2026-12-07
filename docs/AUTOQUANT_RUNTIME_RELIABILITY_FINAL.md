# AutoQuant Runtime Reliability

## 代码与研究正确性

预算驱动模式在调度与 Runtime 两层实施。预算尚可进行有效操作时，运行时拒绝研究结论，不允许 Walk-forward 的局部停止把任务置为终态。阶段输入、评估结果、错误与恢复记录写入原有 SQLite 事件账本。准备阶段冻结当前对照库，已评价的候选使用原有 IC 阈值；历史最佳的已验证组合单独冻结。 [预算调度](../backend/app/cli/runner.py) · [Runtime](../backend/app/research_v2/runtime.py) · [接受与最佳库](../backend/app/cli/result.py)

Director 使用真实能力契约校验参数与引用；领域客户端根据 HTTP、超时、空响应、无效 JSON 和截断进行有限处理。Reflection 直接收到失败表达式的字段和参数错误，以验证期证据产生新的候选。标签与时间窗核验仍由诊断阶段执行。 [模型调度](../backend/app/research_v2/agent.py) · [客户端](../backend/app/llm/providers/deepseek.py) · [正式诊断契约](../backend/app/research_v2/stages/factor_diagnostics.py)

运行结果以 SQLite 已提交结果为准。中断恢复使用原截止时间并区分已完成与未提交的阶段。提交最终报告仍通过原证据校验，报告失败时可以从已提交实验和最佳库生成确定性摘要。 [会话存储](../backend/app/research_v2/store.py) · [摘要与最终库](../backend/app/cli/artifacts.py)

## 实测故障与修复位置

| 故障与根因 | 实施修复 | 复验证据 |
| --- | --- | --- |
| Reflection 重复提交缺窗口 `Rank`、错误 `Resi` 参数或越界价格字段 | 将拒绝原因、实际字段和算子契约反馈给新一轮生成，并拒绝已研究过的表达式 | [Reflection 实现](../backend/app/modules/reflection/llm.py) · [真实回执](BUDGET_DRIVEN_LIVE_STABILITY_TEST.md) |
| 首轮复合算术被宏展开超过长度，失败修订失去原假设谱系。单精度在连续比值中累积误差 | 使用 Qlib 正分母、完整窗口和有限性原生运算，严格源公式先提升精度，保留失败修订的提交关系 | [Qlib 算子](../backend/app/integrations/qlib/guarded_ops.py) · [假设谱系](../backend/app/research_v2/stages/hypothesis/stage.py) |
| 同一交接产生重复假设。提案文字变化曾绕过防重 | 以冻结交接 ID 和版本匹配同一假设，并向模型返回仍可用的制品 ID | [审批与恢复](../backend/app/cli/runner.py) · [真实提案回放](AUTOQUANT_RELIABILITY_VALIDATION.md) |
| Next Stage 的高成本导致提前停止，期间已有实验仍可供诊断 | 尝试可在剩余时间内做完的验证诊断，将重训纳入时间估算 | [预算估算](../backend/app/cli/budget_mode.py) · [F006 直连事件](../runs/factor_research_v2/budget-stability-native-05/methods/autoquant/F006/seed-42/research/events.jsonl) |
| 监督进程曾把工作进程缺少终态摘要的退出当作终态。主循环同步落盘也曾拖延心跳 | 无终态时用原始截止时间自动恢复一次，保持原训练制品。状态心跳在独立线程发送 | [监督进程](../benchmarks/factor_research_v2/runner.py) · [F001 中断回执](../runs/factor_research_v2/budget-stability-native-06/methods/autoquant/F001/seed-42/supervisor_attempts.jsonl) |

## 验收记录

八项正式任务均通过原生 Conda 直连真实 DeepSeek，且各自的模式、预算、模型、终态和冻结配置均通过 Benchmark `verify`。七个合法任务在预算耗尽或剩余时间不足时保存最佳库，每个任务至少有一次直连运行完成 4–7 个有实际配对评价的轮次。F023 拒绝与 Alpha20 精确重复的候选后完成七轮。F027 从实际相关性覆盖不足中恢复，在预算耗尽时保存最佳库。F029 经 13 次真实模型调用后在训练前拦截原文前视要求。 [真实运行和逐项制品](BUDGET_DRIVEN_LIVE_STABILITY_TEST.md)

F015 最终判重专项复验使用七份不同迭代交接，每份只生成一次后续假设。八次训练中有一次完成正式配对评价并据此选库。其上一轮直连复验有七轮正式评价，早期真实模型批次也提交过通过证据核验的结论。F016 直连复验以证据摘要收尾，先前真实模型批次成功发布通过证据审核的结论。 [逐轮制品和两种收尾结果](BUDGET_DRIVEN_LIVE_STABILITY_TEST.md)

F001 最新复验实际生成的首轮表达式与冻结参考在完整验证窗内相符，共比较 145,783 条记录。F015、F016 各复算 145,783 条记录，确认双精度编译修复前的舍入失配，修复后未见超容差差异。 [算术与历史回归](AUTOQUANT_RELIABILITY_VALIDATION.md)

最新原生 Conda 的后端与 Benchmark 套件 555 项通过，4 项条件跳过。试用模式的两项测试单独开启后通过。另两项工作站 smoke test 需要本次环境缺少的股票和期货测试数据。前端 70 项通过。归档正式实验的 54 个独立评价库已通过 `verify`，六份已登记结果文件的指纹逐一相符。 [全部离线测试与历史结果指纹](AUTOQUANT_RELIABILITY_VALIDATION.md)

## 传输与进度复验

原生 SDK 会继承 Windows 注册表的系统代理。Budget-Driven 入口明确为官方域名启用 SDK 代理旁路，现有 TLS 校验保持生效。已完成的早期 API 运行保留作研究复验证据。直连复验批次分别保存模型和传输回执。心跳独立于可能暂时阻塞的研究调度，每 25 秒输出已观测的真实状态。 [逐批传输与心跳核验](BUDGET_DRIVEN_LIVE_STABILITY_TEST.md) · [Windows Conda 启动和恢复命令](BUDGET_DRIVEN_RESEARCH_MODE.md)

## 验证边界

真实运行覆盖结构化提案、非法产物引用、参数错误和可恢复阶段失败。429、5xx、读取和连接超时、空响应、无效 JSON 与截断的传输分支在离线测试中验证。真机回执没有记录这些由服务端或传输层触发的故障。 [客户端实现](../backend/app/llm/providers/deepseek.py) · [传输回归](../backend/tests/test_deepseek.py)

冻结训练协议限制了参数敏感性和 Walk-forward 的真实触发条件，对应阶段由离线契约套件覆盖。行业及市值暴露诊断需要时点完整的字段，本次行情可运行滞后波动率风险诊断。独立 Holdout 留在研究流程之外。 [具体诊断覆盖](BUDGET_DRIVEN_LIVE_STABILITY_TEST.md)
