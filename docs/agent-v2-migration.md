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
| `stage.preparation` | `PreparationInput` → `PreparationOutput` | 一份研究假设。审批时可以调整原实验设置和基准因子。 |
| `stage.experiment` | `ExperimentInput` → `ExperimentOutput` | 一份就绪的实验准备。两组使用同一获批设置。 |
| `stage.evaluation` | `EvaluationInput` → `EvaluationOutput` | 一份完成的实验。使用该次实验的验证期预测和原评估指标。 |
| `stage.report` | `ReportInput` → `ReportOutput` | 已完成的评估。报告的指标和实际日期范围来自该评估。 |
| `stage.reflection` | `ReflectionInput` → `ReflectionOutput` | 同一分支上的评估和假设，可附本轮报告。 |
| `stage.iteration` | `IterationHandoff` → `IterationHandoff` | 已给出下一轮假设及有效 Qlib 表达式的反思。以独立节点标记收尾。 |

用户提交首条假设后，DeepSeek 生成会话名称。Agent 可以查阅会话、技能、已注册能力、产物和证据，并提出一个阶段。若模型仅以文字描述待办操作，系统要求它给出结构化动作或明确回复无需执行。没有审批时，提案不会创建执行节点。

人工审批由用户逐项处理。自动审批按创建时设置的轮次上限运行，后台为通过校验的推荐项记录自动批准。遇到无法推荐的关键决策，Agent 可在对话里询问，用户回答后重新提交提案。待审批页按记录顺序展示已处理的历史，当前待审批项位于底部。迭代交接是可选节点，开启下一轮时另建研究假设节点。

Runtime 根据注册表、输入产物及版本构建原模块输入。审批绑定版本、摘要、原模块输入及冻结的基准因子。结果提交前再次核对契约和相关 Recorder 文件。实验执行和评估使用原 Qlib 实现，评估从独立的 Recorder 读取实验预测和标签的副本。研究假设与反思调用原 DeepSeek 模块。完成、失败或取消的事件交回 Agent，由 Agent 根据已获批的结果选择下一步，也可以停在当前阶段。

## 页面与恢复

研究页左侧展示流程，中间复用原阶段组件，右侧展示对话、证据和审批。实验准备使用原配置表单，实验执行显示两组训练日志，评估读取原指标与曲线，反思保留将当前因子保存到因子库的入口。首页可按标题或首条假设筛选。因子库和可用字段入口位于首页的创建区下方。

SQLite 持久化提案、审批、节点、产物、证据、对话和事件。重试创建新提案并保留原记录。进程重启后可恢复仍在排队的执行，运行中断记录标记为失败。服务端未配置 Key 时，新的联网回合需要从会话请求重新获得凭据。浏览器重连按事件游标恢复。旧版 `/api/runs` 和 `/api/chat` 仍供程序调用。

## 验证

在仓库根目录运行以下联测。脚本通过隐藏输入读取 DeepSeek Key，使用隔离的研究状态和本地行情。脚本批准模型实际提交的提案，逐项验证原输入、原输出和两组评估曲线。资产和日期范围固定，阶段由模型选择。

```powershell
.\.venv\Scripts\python.exe backend/tests/live_registered_stages.py D:/quant-data
```

常规后端回归与前端测试命令见 [项目说明](../README.md#验证与协作)。可设置 `QUANT_V2_SMOKE_DATASET` 运行额外的真实股票及期货 Qlib 回归。该行情目录包含 `stock` 和 `futures` 子目录。

