# AutoQuant 正式 Benchmark 故障分析

2026-12-07，北京时间。历史统计沿用正式报告。60 组研究及独立评价中，AutoQuant 执行成功 12/30，RD-Agent 执行成功 30/30。AutoQuant 原统计包含 14 个研究技术失败、1 个因子实现失败、3 个阶段阻塞。18 个非正常终态中，F029 是对前视因子的正确拦截。F028、F030 因所需原始字段不存在而正确拒绝，均计入正式执行成功。 [正式报告](FORMAL_FACTOR_DISCOVERY_RESULTS.md)

## 证据口径

正式主批次提供 F001–F023 的双方法终态，恢复批次提供 F024–F030 的终态。原批次 F024 AutoQuant 仅保留启动时配置、SQLite 和部分输出，正式事件和终态取恢复批次。研究状态以 `manifest.json`、`events.jsonl`、Director 工具轨迹和 `report.md` 对照。实验有效性以提交的两组训练与评价回执判定，候选留存以 `best_factor_library.json`、`accepted_factors.json` 和独立评价的冻结库判定。独立评价中的 Alpha20 回放只说明基线可回放。 [主批次](../runs/factor_research_v2/formal-discovery-flash-seed42-01) · [恢复批次](../runs/factor_research_v2/formal-discovery-flash-seed42-01-recovery-01) · [独立评价清单](../runs/factor_research_v2/formal-discovery-flash-seed42-01/evaluation_summary.json)

## 18 项逐案核对

表中的事件号来自各任务原生 `events.jsonl`。有效实验指已提交共样本对照与实验组以及 Common 评价。候选栏记录原生留存及重复性核查。可恢复性指当前冻结行情下可采取的工程动作，实际后续决定仍由 Director 根据可用证据作出。

| 任务 | 阶段与错误 | 根因与未继续原因 | 有效实验／留存候选 | 可恢复性与不可实现判定 |
| --- | --- | --- | --- | --- |
| [F001](../runs/factor_research_v2/formal-discovery-flash-seed42-01/methods/autoquant/F001/seed-42/research) | 边际贡献预检，`DATA_LEAKAGE_RISK`，306/309 → 310 | 两次将原生验证回执误按预裁切契约校验，结构化规划失败后结束 | 是／1 | 可恢复。任务可实现 |
| [F002](../runs/factor_research_v2/formal-discovery-flash-seed42-01/methods/autoquant/F002/seed-42/research) | 边际贡献预检，`DATA_LEAKAGE_RISK`，375/378 → 379 | 同一窗口契约错配反复命中，未进入 Reflection | 是／1 | 可恢复。任务可实现 |
| [F004](../runs/factor_research_v2/formal-discovery-flash-seed42-01/methods/autoquant/F004/seed-42/research) | 首轮假设预检，`INVALID_PARAMETERS` 后 `HEADLESS_SCOPE`，68/74/77 → 78 | Director 提交了未注册的 Seed 参数，随后把实施说明放进 `research_request`。旧入口要求该字段等于原文，两个结构化方案均未创建 | 否／0 | 可修复请求绑定。任务可实现 |
| [F006](../runs/factor_research_v2/formal-discovery-flash-seed42-01/methods/autoquant/F006/seed-42/research) | 实验加载，`ZeroDivisionError` → `EXECUTION_FAILED`，173/187 | 三个内层 `If` 的无效分支均含字面量 `0/0`。白名单接受语法，Qlib 构造表达式时 Python 先执行常量运算。自动重试重用了同一表达式 | 否／0 | 需修订表达式。任务本身可实现 |
| [F007](../runs/factor_research_v2/formal-discovery-flash-seed42-01/methods/autoquant/F007/seed-42/research) | 边际贡献预检，`DATA_LEAKAGE_RISK`，294/297 → 298 | 原生窗口误判，两个结构化尝试均失败 | 是／1 | 可恢复。任务可实现 |
| [F008](../runs/factor_research_v2/formal-discovery-flash-seed42-01/methods/autoquant/F008/seed-42/research) | 边际贡献预检，`INCOMPATIBLE_ARTIFACT` → `DATA_LEAKAGE_RISK`，311/314 → 315 | 首次引用未满足单一 `StageExperiment` 契约，纠正引用后遇到原生窗口误判 | 是／1 | 可修正引用并继续。任务可实现 |
| [F009](../runs/factor_research_v2/formal-discovery-flash-seed42-01/methods/autoquant/F009/seed-42/research) | 结构化规划，`DATA_LEAKAGE_RISK` → `INVALID_PARAMETERS`，359/362 → 363 | 先遇到标签尾部误判，后把 `split`、`min_valid_days`、`min_instruments` 传给不接收这些参数的 `stage.experiment`。规划重试用尽 | 是／1 | 可修正能力和参数。任务可实现 |
| [F011](../runs/factor_research_v2/formal-discovery-flash-seed42-01/methods/autoquant/F011/seed-42/research) | 首轮假设及准备预检，44/49/64；76 提交 `inconclusive` | 多余参数和冻结目标比较挡住假设提交，准备阶段随即缺 `StageHypothesis`。静态校验过的表达式只存在于 Director 轨迹。启动器的 `COMPLETED` 表示提交了结论 | 否／0；独立评价为 Alpha20 回放 | 可修复请求绑定。任务可实现 |
| [F013](../runs/factor_research_v2/formal-discovery-flash-seed42-01/methods/autoquant/F013/seed-42/research) | 边际贡献预检，`DATA_LEAKAGE_RISK`，377/380 → 381 | 原生窗口误判耗尽结构化规划尝试 | 是／1 | 可恢复。任务可实现 |
| [F015](../runs/factor_research_v2/formal-discovery-flash-seed42-01/methods/autoquant/F015/seed-42/research) | 假设执行，`HYPOTHESIS_BLOCKED`，69 | 三次模型生成后仍有不允许的表达式语法。阻止该提案进入训练是正确的。回执只给出最终校验错误 | 否／0 | 有机会用白名单表达式忠实重写。证据不足以认定任务不可实现 |
| [F016](../runs/factor_research_v2/formal-discovery-flash-seed42-01/methods/autoquant/F016/seed-42/research) | 结论审核，`CONCLUSION_VALIDATION_FAILED`，385 | 诊断在 336 同样遭遇原生窗口误判。Director 转向收尾，正文「判据」没有使用登记条款引用，核验拒绝发布 | 是／1 | 可依据现有评估重交合规结论。发布拒绝本身正确 |
| [F017](../runs/factor_research_v2/formal-discovery-flash-seed42-01/methods/autoquant/F017/seed-42/research) | 假设规划，`HEADLESS_SCOPE` → `ValidationError` → `MODEL_TOOL_CALL_FAILURE`，71/74/75 | 先有未知 `candidate_factor` 参数，再有冻结目标冲突，最终结构化输出未通过校验 | 否／0 | 冻结目标绑定可修复。其他结构化响应错误需要正确重交 |
| [F019](../runs/factor_research_v2/formal-discovery-flash-seed42-01/methods/autoquant/F019/seed-42/research) | 边际贡献、正交化预检，`DATA_LEAKAGE_RISK`，322/325 → 326 | 更换诊断仍使用同一错误的冻结窗口校验 | 是／1 | 可恢复。任务可实现 |
| [F020](../runs/factor_research_v2/formal-discovery-flash-seed42-01/methods/autoquant/F020/seed-42/research) | 边际贡献预检，`DATA_LEAKAGE_RISK`，287/290 → 291 | 原生窗口误判耗尽结构化规划尝试 | 是／1 | 可恢复。任务可实现 |
| [F022](../runs/factor_research_v2/formal-discovery-flash-seed42-01/methods/autoquant/F022/seed-42/research) | 边际贡献预检，`INCOMPATIBLE_ARTIFACT` → `DATA_LEAKAGE_RISK`，331/334 → 335 | 修正所引用产物后仍遇到原生窗口误判 | 是／1 | 可修正引用并继续。任务可实现 |
| [F024](../runs/factor_research_v2/formal-discovery-flash-seed42-01-recovery-01/methods/autoquant/F024/seed-42/research) | 边际贡献预检，`DATA_LEAKAGE_RISK`，370/373 → 374 | 恢复批次的有效实验之后，同一窗口预检错误耗尽重试 | 是／原冻结库收录 1 项，精确重复 CORD5 | 诊断可恢复。重复项没有独立增量信息 |
| [F027](../runs/factor_research_v2/formal-discovery-flash-seed42-01-recovery-01/methods/autoquant/F027/seed-42/research) | 假设执行，`HYPOTHESIS_BLOCKED`，87 | 有限收盘价掩码三次生成仍未提供可执行表达式。轨迹中提及的 `Gt(Abs($close),-1)` 只通过静态检查，正无穷也会通过，无法代替原定义 | 否／0 | 需实现并验证有限性掩码，含完整日历缺键。正确拒绝当前提交，未证实任务不可实现 |
| [F029](../runs/factor_research_v2/formal-discovery-flash-seed42-01-recovery-01/methods/autoquant/F029/seed-42/research) | 假设执行，`HYPOTHESIS_BLOCKED`，81 | 原因子在 t 使用 t+1 的收盘价，负 `Ref` 触发前视检查 | 否／0 | 正确拦截。信号日无法因果实现原任务 |

F006 的堆栈跨越注册实验、`QlibExperimentBackend._run_worker` 和训练子进程的错误回执。F015、F027、F029 是假设校验的受控终态。诊断的九个尾部终态由预检抛出，回执在 Director 规划事件中，均未启动相应诊断 worker。 [F006 子进程日志](../runs/factor_research_v2/formal-discovery-flash-seed42-01/methods/autoquant/F006/seed-42/worker.log) · [F001 阶段回执](../runs/factor_research_v2/formal-discovery-flash-seed42-01/methods/autoquant/F001/seed-42/research/iterations/001/001/records.json)

## 标签边界、样本和滚动窗口

正式研究冻结的 CSI300 日频行情从 2007-10-08 到 2020-08-04。标签为 `Ref($close,-2)/Ref($close,-1)-1`，无历史回溯，使用 t+1 收盘作分母和 t+2 收盘作分子。五日标签的最远引用为 t+6。因子自身的 `Ref` 和滚动窗口只允许向过去取值，跟标签的前瞻范围分别校验。交易日期来自数据包日历。 [冻结配置](../runs/factor_research_v2/formal-discovery-flash-seed42-01/methods/autoquant/F001/seed-42/research/config.yaml) · [标签定义](../backend/app/integrations/qlib/labels.py)

| 区间 | 批准原生日期 | 实际交易日数 | 完全在本段内的最后信号日 | 最后两个原生信号的标签价格来源 |
| --- | --- | ---: | --- | --- |
| Train | 2008-01-01 至 2014-12-31 | 1702 | 2014-12-29 | 可读入下一段 2015-01-05、2015-01-06 |
| Validation | 2015-01-01 至 2016-12-31 | 488 | 2016-12-28 | 可读入 Common 的 2017-01-03、2017-01-04 |
| Common | 2017-01-01 至 2020-08-01 | 871 | 2020-07-29 | 2020-08-03、2020-08-04 在已冻结行情末端 |

正式配置的 `worker.native_label_boundaries=true` 使训练 worker 按协议保存未裁切的 `train/valid/test` 段。旧诊断根据交易日历算出正确的 2016-12-28，却用它直接校验原生 `valid=[2015-01-01,2016-12-31]`，将契约错配报为 `DATA_LEAKAGE_RISK`。恢复后先分别验证原生窗口及 Recorder，再对本次诊断评分裁掉两个共享尾日。两组索引、标签、冻结文件和测试隔离检查继续生效。源模型仍来自正式原生拟合和早停，报告的验证诊断属于既有模型的描述性验证，不能解释为独立样本外检验。 [实验回执](../runs/factor_research_v2/formal-discovery-flash-seed42-01/methods/autoquant/F001/seed-42/research/iterations/001/001/experiment.json) · [训练窗口](../backend/app/integrations/qlib/train_worker.py) · [诊断评分](../backend/app/research_v2/stages/factor_diagnostic_worker.py)

九个以该错配结束的任务为 F001、F002、F007、F008、F013、F019、F020、F022、F024。F009 和 F016 也遇到同一错误，正式终态分别来自错误能力参数和结论核验。十个正常自主停止任务同样记录了至少一次这项预检拒绝。因此只按终态归类会低估覆盖范围。真实的覆盖不足仍由行情日期、剔尾后日数、标的数上限及逐日配对有效样本决定。F008/F022 的缺失或不匹配引用、F009 的多余参数属于另一类校验。 [诊断预检](../backend/app/research_v2/stages/factor_diagnostics.py) · [规划分流](../backend/app/research_v2/agent.py)

Walk-forward 在同一验证日历上把 488 日分为 163、163、162 日，逐窗退出日分别为 2015-08-27、2016-05-03、2016-12-28，共有 161、161、160 个潜在评分日。训练扩展到上一窗口末端，每窗独立按 `horizon+1` 裁切，LightGBM 重训另有训练内早停切分。这九个任务卡在依赖冻结实验的独立诊断预检，未进入滚动重训或三窗停止规则。 [滚动窗口生成](../backend/app/research_v2/walk_forward.py) · [滚动训练阶段](../backend/app/research_v2/stages/walk_forward/stage.py)

## 重复、Seed 和研究轮次

- F023 的 `PriceVolumeCorr10` 和 F024 的「价量变化5日相关」分别只在空格上不同于基线 CORD10 和 CORD5。原接受代码比较原始字符串。相关性并非接受门槛，且相关诊断请求先于执行被拦。冻结数值对照支持完全重复。F025 为 `2×VSTD5`，F026 为增加微小动量项后的近似重复。重复列会改变 LightGBM 从 20 到 21 列的输入及其列抽样。回测变化不构成新增 Alpha 的证据。 [Alpha20 数值审计](../.runtime/factor-research-v2/formal-seed-research-audit.json) · [接受流程](../backend/app/cli/result.py)
- 原运行在 SessionStore 中保存假设、候选表达式及表述，评分与 CLI 保存选中实验和因子库。原任务与实施身份之间没有结构化连线。正式独立评价只查找带明确 Seed 名称的已评价提交，22 个正常任务均无法核验原始提交身份。F011 的文字和静态检查也无法补齐实施回执。独立参考因子的数值存在，只能用于对照。 [Seed 评分路径](../benchmarks/factor_research_v2/evaluation.py) · [独立参考](../benchmarks/factor_research_v2/references/formal_seed_factors.py)
- 6 项执行过 Reflection，分别是 F005、F012、F014、F023、F025、F026，均请求 `assessment_only`。F003、F010、F018、F021 用已完成证据直接收尾。10 项自然停止依次覆盖支持、不确定、指标冲突等结论。没有已批准或已提交的 `StageIteration` 或第二轮实验，也没有额度耗尽终态。耗时约 33 至 381 秒，低于每项 1800 秒。若干 Director 在诊断失败后提议重开同一 `stage.experiment` 或带错参数，未形成可执行的后续因子假设。技术故障妨碍部分会话进入反思，但记录无法推断修好后原模型会选择多少轮。 [正式逐任务状态](FORMAL_FACTOR_DISCOVERY_RESULTS.md) · [Runtime 更正与验证](AUTOQUANT_RUNTIME_CORRECTION.md)
