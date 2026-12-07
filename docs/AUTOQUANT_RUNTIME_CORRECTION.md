# AutoQuant Runtime 更正与离线验证

2026-12-07，北京时间。修复用于后续运行。正式和恢复批次的原生研究、独立评价、冻结库与成绩保留。逐案取证覆盖 18 个非正常终态。 [故障分析](FORMAL_BENCHMARK_FAILURE_ANALYSIS.md)

## 已实施的修复

| 缺陷 | 修复位置与行为 |
| --- | --- |
| 原生与裁切标签契约混用 | 训练输出持久化 `label_boundary_policy`。新回执按实际策略核对，旧回执使用冻结启动协议。诊断用交易日历同时求得批准的 Recorder 边界与本次评分边界。评分前核对源文件、两组键与标签、时间窗及可用指纹，原生尾日仅在诊断样本中剔除。验证专用与滚动重训仍按裁切契约运行。 [训练 worker](../backend/app/integrations/qlib/train_worker.py#L93) · [诊断预检](../backend/app/research_v2/stages/factor_diagnostics.py#L262) · [Recorder 评分](../backend/app/research_v2/stages/factor_diagnostic_worker.py#L24) |
| 局部失败被当作整项研究的终态 | Director 保留诊断失败的能力与原因，哪怕第二次结构化尝试误投其他能力。Headless 调度器在已有核验评估时按诊断和评估给出一次可追踪的恢复规划。它可修正参数、改用可运行的诊断，或依据保留证据反思或收尾。结论核验失败可从已提交评估重做一次规划，发布仍须通过证据核验。 [Director](../backend/app/research_v2/agent.py#L490) · [Headless 调度](../backend/app/cli/runner.py#L126) · [恢复记录](../backend/app/research_v2/runtime.py#L854) |
| 首轮冻结输入与 Director 技术解读冲突 | 首轮原文由调度器绑定，改写、候选公式或实现说明作为 `proposed_interpretation` 输入。未注册的参数和超出批准范围的研究设置仍由原契约校验。 [冻结输入](../backend/app/cli/policy.py#L103) · [假设阶段](../backend/app/research_v2/stages/hypothesis/stage.py#L72) |
| F006 常量除零及样本非有限值 | 共享表达式校验在白名单之后检查纯常量子表达式、`/` 和 `Div` 的已知零分母、无效数学定义域与非有限常量，假设阶段可按现有修正流程重新生成。依赖行情的无穷值在候选列预处理中保留为缺失，再使用既有缺失值处理。训练窗全缺失时返回 `INVALID_FACTOR_VALUES`。首轮允许一次带修订理由的重新规划，需重新准备和训练。 [算术检查](../backend/app/integrations/qlib/expressions.py#L34) · [候选预处理](../backend/app/integrations/qlib/processors.py#L7) · [实验错误映射](../backend/app/research_v2/stages/experiment/stage.py) |
| 以原始字符串作唯一重复检查 | AST 忽略空格与冗余括号，并统一原生算术运算符与对应调用。训练 worker 在批准验证区间的已对齐原始特征上比较有限掩码、数值和缩放关系，记录对应因子 ID。与冻结基线或同一批先前候选完全重复的批次不能晋升。线性缩放另记 `linear_scale`，高度相关或小扰动不构成精确重复的拒绝条件。接受仍按整组评价。 [表达式身份](../backend/app/integrations/qlib/expressions.py#L208) · [数值身份](../backend/app/integrations/qlib/factor_values.py#L13) · [接受流程](../backend/app/cli/result.py#L79) |
| Seed 的版本及提交身份缺失 | 任务原文绑定至 `seed_specification`。已提交假设的角色由显式 `submission_role` 声明，`factor_implementation` 记录原始实施 v1、后续修订、衍生候选和未定身份项。Reflection 的变体作为衍生提案留痕。每项实施保留假设产物 ID、因子 ID、表达式及完整规格 SHA-256。SQLite 的 `final_factor_library` 和 `factor_lineage.json` 绑定最终入选实验及实际版本。独立评分凭同会话已评价的 v1 实施匹配，中断批次可从只读 SQLite 恢复实施身份。 [Runtime 记录](../backend/app/research_v2/seed_lineage.py#L7) · [独立评分绑定](../benchmarks/factor_research_v2/evaluation.py#L102) |

### 故障后的状态

| 情况 | 运行行为 |
| --- | --- |
| 核心实验或数据／文件完整性失败 | 保持技术失败。保留此前已提交的有效实验及各自记录。 |
| 暂态 worker 异常 | 使用现有一次执行重试。失败回执及重试关系同时可查。 |
| 可修复候选表达式 | 静态拒绝在假设阶段返回具体问题。已提交的首轮候选后续出现全非有限值时可提议修订，修订与原假设关联。 |
| 诊断参数或引用无效 | Director 可依据参数契约重交，恢复机会按已验证评估与能力限次。 |
| 诊断所需行情或有效样本不足 | 保留失败或不可评分回执。独立诊断输出为 `insufficient` 时持久化失败质量，无法作为成功诊断证据。已有实验、评估以及其他有效诊断仍可用。 |
| 自主结论或滚动规则已停止 | 沿用既有终态。恢复只在相关错误路径触发。 |

## 离线回归

| 检查 | 修复前的基线 | 修复后的验证口径 |
| --- | --- | --- |
| 9 个标签尾部技术终态 | 九份源回执均被旧窗口比较拒绝 | 9/9 通过诊断重放。逐项核验已提交文件、两组原生 Recorder 与冻结日历。各项均在 486 个有效交易日上完成边际贡献计算，最后信号日为 2016-12-28 |
| F009、F016 | 同一标签错误，最终分别因错误参数和结论核验退出 | 重放源诊断，并用固定结构化回复检查第二次误投能力时是否保留第一项诊断失败的上下文 |
| 真正的数据和区间问题 | 日历、配置、样本和前视异常可能在同一规划层呈现 | 覆盖真实日历不足、错误 Recorder 日期、五日标签尾部及冻结指纹检查 |
| F006、F029 | F006 通过静态处理后在 worker 除零，F029 正确被拦截 | 对原生 F006 候选做静态回归，也检查动态无穷值进入缺失处理。用正式 F029 负 `Ref` 路径检查前视拦截 |
| F023–F026 | 两个空格差异的精确重复被收录，F025 为缩放，F026 为扰动 | 对齐验证期各 145,783 个日期与标的键。F023/F024 的有限掩码和数值精确相等，接受逻辑拒绝两个批次。F025 标为 2 倍线性缩放。F026 与 VSTD5 的 Pearson 相关约为 0.999999999999922，未标为精确重复或线性缩放 |
| Seed 与自主停止 | 无受契约保护的 Seed 实施身份 | 固定响应核查只匹配显式原始版本、修订和衍生谱系。与正常自主结束、可选诊断失败及核心完整性错误一起测试 |

回归用独立临时运行和固定响应。历史制品仅作输入，诊断重放只读取已提交的分组预测和标签。新增离线回归通过 27 项，Benchmark 测试套件通过 42 项。相关既有后端测试通过 30 项，1 项因环境缺少 `pyarrow` 跳过。复查 `formal_comparison.csv`、`paired_results.csv`、`evaluation_summary.json`、`common_results.json`、`holdout_results.json` 和 `statistical_summary.json` 的 SHA-256，与工作开始时相同。 [离线回归代码](../backend/tests/test_formal_failure_regressions.py) · [Benchmark 测试](../benchmarks/factor_research_v2/tests)

## 研究架构、评价协议和复验条件

- 研究流程继续由 Director 提议阶段。核心训练、评估、诊断、反思和后续实验的拓扑沿用现有注册阶段。新增的是故障后的编排、数值检查和版本回执。研究接受阈值、时间预算、模型配置、Walk-forward 的三窗停止规则及正式 Holdout 切分均沿用冻结协议。精确重复从接受入口拦截，Seed 提交识别优先读取带版本的明示身份，参考数值和独立评分容差沿用现有口径。
- 正式原生训练和早停的跨分段标签尾部行为保留。裁切只约束本次诊断取用的信号和标签。原生模型可能受早停以及原生切分边缘影响，正式成绩和新诊断均需按各自产生条件解读。若要改用严格逐段裁切训练模型，需要单独注册比较协议并重建成对基线。
- F015、F027 仍缺少经离线核验且忠实于原要求的候选。F016 的证据发布门槛继续适用，固定响应能验收恢复流程，真实模型是否产生合规结论仍待复验。历史未声明的 Seed 身份不回填。已归档的非有限值或失败生成文本可查，但首个结构化实施版本只绑定已提交的假设。
- 正式复验须建立独立的新批次目录，冻结代码版本、研究和独立评价数据指纹、原生模型及随机种子、研究预算和任务清单。在发起复验前确认候选谱系与诊断回执可导出，并对配对实验、Seed 身份和最终库分别核验。原有正式批次及其评价制品保持原样。
