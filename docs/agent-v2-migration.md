# AutoAgent V2 阶段编排

```mermaid
flowchart LR
    UI["React · 流程 / 阶段内容 / 对话"] --> API["FastAPI · 会话 API"]
    API --> Agent["Deep Agent · DeepSeek"]
    Agent -->|预检、提案| Runtime["Research Runtime · 已注册阶段"]
    UI -->|版本化审批| Runtime
    Runtime -->|调用原模块| Stage["阶段契约 · DeepSeek / Qlib"]
    Stage -->|校验、哈希、提交| Runtime
    Runtime -->|结果观察| Agent
    Runtime --> DB["SQLite · 节点 / 审批 / 产物 / 事件"]
    DB -->|权威快照和 SSE| UI
```

## 阶段契约

| 注册项 | 原模块契约 | 前置产物 |
|---|---|---|
| `stage.hypothesis` | `HypothesisInput` → `HypothesisOutput` | 首轮使用首条假设。下一轮引用交接或反思，并直接沿用其 Qlib 表达式。 |
| `stage.measurement` | `MeasurementInput` → `MeasurementOutput` | 一份已核准的假设或准备产物。按批准的原始因子、收益标签和样本直接计算所选统计量，保存每日记录、样本覆盖和区间估计。 |
| `stage.preparation` | `PreparationInput` → `PreparationOutput` | 一份研究假设。审批时可以调整原实验设置和基准因子。 |
| `stage.experiment` | `ExperimentInput` → `ExperimentOutput` | 一份就绪的实验准备。两组使用同一获批设置。 |
| `stage.evaluation` | `EvaluationInput` → `EvaluationOutput` | 一份完成的实验。使用该次实验的测试预测和原评估指标。 |
| `stage.diagnostic` | `DiagnosticInput` → `DiagnosticOutput` | 完成的双组训练，可附同源评估。按证据选择训练与验证损失差或验证期分段 Rank IC。两种诊断可分别提出。 |
| `stage.report` | `ReportInput` → `ReportOutput` | 已完成的评估。报告的指标数值来自原评估。 |
| `stage.reflection` | `ReflectionInput` → `ReflectionOutput` | 同一分支上的评估和假设，可附报告和诊断。也可使用原假设与同源验证期测量，或使用原假设、训练产物及同源验证诊断。 |
| `stage.iteration` | `IterationHandoff` → `IterationHandoff` | 已给出下一轮假设及有效 Qlib 表达式的反思。以独立节点标记收尾。 |

用户提交首条假设后，DeepSeek 生成会话名称。Agent 可以查阅会话、技能、已注册能力、产物和证据，并提出一个阶段。若模型仅以文字描述待办操作，系统要求它给出结构化动作或明确回复无需执行。没有审批时，提案不会创建执行节点。

模型可通过 `conclude_research` 或结构化决策提交结论、停止理由、证据引用和局限。结论存入会话和事件流。随后批准新的研究工作会重开研究并保留历史收尾事件。普通问答、等待审批和规划失败在台账中分别展示。

原假设与同源验证测量可以作为派生假设的输入。反思可仅评议已有结果，也可提出后续研究。只有包含可执行新假设的反思才能进入迭代。测试期测量可用于评议，生成下一方案时使用验证证据。

新实验默认自主审批，最多 3 轮。用户可调整上限，或在非试用环境选择按证据收敛。人工审批允许在执行前修改参数和基准因子。运行中通过 `PATCH /api/research/sessions/{id}/policy` 调整后续审批方式。已提交的审批继续绑定原版本，现有待审批项仍由用户处理。每次更改策略都会写入会话事件。

Runtime 根据注册表、输入产物及版本构建模块输入。审批绑定版本、摘要、输入和冻结的基准因子。结果提交前再次核对契约和相关 Recorder 文件。训练保存两组验证预测和标签供分窗诊断。历史训练缺少这些文件时，仍可使用已记录的配对损失。失败或取消会中止该次执行。下一代候选使用原始因子、经济解释及验证诊断，测试表现用于独立评估。

## 页面与恢复

首页可启动单项或批量实验，按状态筛选实验台账。详情页按轮次展示实际提案与节点。选中阶段即可核对配置、对照组与实验组指标、样本范围、产物和审批来源。研究助手提供解释和修订入口。窄屏优先展示当前实验。

SQLite 持久化提案、审批、节点、产物、证据、对话和事件。重试创建新提案并保留原记录。进程重启后可恢复仍在排队的执行，运行中断记录标记为失败。服务端未配置 Key 时，新的联网回合需要从会话请求重新获得凭据。浏览器重连按事件游标恢复。旧版 `/api/runs` 和 `/api/chat` 仍供程序调用。

## 验证

在仓库根目录运行以下联测。脚本通过隐藏输入读取 DeepSeek Key，使用隔离的研究状态和本地行情。脚本批准模型实际提交的提案，逐项验证原输入、原输出和两组评估曲线。资产和日期范围固定，阶段由模型选择。

```powershell
.\.venv\Scripts\python.exe backend/tests/live_registered_stages.py D:/quant-data
```

常规后端回归与前端测试命令见 [项目说明](../README.md#验证与协作)。可设置 `QUANT_V2_SMOKE_DATASET` 运行额外的真实股票及期货 Qlib 回归。该行情目录包含 `stock` 和 `futures` 子目录。

