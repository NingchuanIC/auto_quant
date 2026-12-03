# AutoQuant 当前架构与研究流程审计

审计日期 2026-12-01（Asia/Shanghai）。源码基线为 `feat/workflow-ui-optimization` 的 `5d2c408cf66c44dbfdda8807df89d7c4f2671c84`。本文以当前工作树的入口、实现、配置及安装环境中的 Qlib 源码为依据。下文的源码链接均相对于本报告，行号指该基线。历史设计文档及 demo 不作为当前实算能力的证据。

- **静态审计**覆盖入口、状态机、模型/数据契约、worker、指标、持久化与测试代码。
- **本次运行确认**包括导入并枚举 Python 阶段注册表、离线构造两条 Agent 路径的工具节点、检查本地配置解析和数据发现、在内存中调用配对 Rank IC 计算，以及只读检查已有 SQLite 和 Recorder 文件结构。SQLite 查询按字段白名单输出，历史用户内容、凭据、文件路径和 ID 已省略。
- **本次未执行**训练、回测、LLM 访问、写接口、服务启动或重启。历史产物证明记录存在，历史配置及指标应按各自运行时的数据和代码理解。

## 1. Project Overview

AutoQuant 是面向股票与期货日频信号的交互式研究工作台。现行页面可建立研究、与 Deep Agent 对话、审批结构化行动、查看研究 DAG 和证据、运行成对训练与评估、发起专项诊断、检查历史、保存因子、收尾或复核。股票有 Qlib 组合回测，期货有前瞻收益研究模拟。后端另保留固定图编排与对话 API，以及可注入的验证集研究能力注册表。

| 区域 | 当前内容和职责 |
|---|---|
| 根目录 | `.env.example` 为环境变量样例，`MANIFEST.json` 和 `scripts/release.py` 为发布打包入口，`.github/workflows/ci.yml` 定义检查。README、贡献和安全文档为说明。 |
| `frontend/` | React 18、TypeScript、Vite，Ant Design、Recharts、React Markdown/KaTeX；配置、lockfile、Vitest 测试。 `src/main.tsx` 载入 `ResearchWorkbench.tsx`；`researchApi.ts` 为 v2 API，`api.ts` 也封装旧 API、因子库与特征。 `ResearchCanvas.tsx`、`ResearchEvidence.tsx`、`ResearchRecovery.tsx`、`NewResearch.tsx`、`ExperimentRegister.tsx` 等负责研究视图。 `src/stages/` 对应逐阶段审批及结果 UI，有样例和测试。 `App.tsx`、`ChatWorkspace.tsx` 等旧 UI 源码仍存在，当前入口挂载 Workbench。 |
| `backend/app/main.py`、`templates/` | FastAPI 路由、生命周期、CORS、试用版来源/认证中间件、可选静态站点和登录页。 |
| `backend/app/research_v2/` | `api.py` 路由；`runtime.py` 审批、排队、执行、恢复、决策；`store.py` SQLite；`agent.py` Deep Agents；`contracts.py` Pydantic；`stages/` 注册式执行；`capabilities.py` 能力契约及兼容注册表；`analysis_worker.py` 独立分析。 `conclusion_*`、`criterion_*` 负责冻结证据、审核与发布；`rolling_training.py` 和 `walk_forward.py` 负责滚动重训；`report.py` 生成解读；`example_studies.py`、`workbench_demo.py` 为教学及演示。 |
| `backend/app/agent/`、`orchestration/` | 旧版 Deep Agent 工具、对话存储/互动契约与 LangGraph 固定研究图；仍由旧路由调用。 |
| `backend/app/modules/`、`contracts/` | hypothesis、preparation、implementation、validation、experiment、evaluation、reflection 的接口或实现；共享执行、产物及流程契约。 `implementation`、`validation` 中亦有 Mock/Future 接口，当前工作台的实算链使用已注册阶段及 Qlib 后端。 |
| `backend/app/integrations/qlib/` | 数据准备、表达式 AST 校验、特征目录和存储适配、标签与处理器、模型工厂、训练/回测 wrappers 和 workers、逐日 Rank IC。 |
| `backend/app/llm/`、`services/`、`core/` | DeepSeek HTTP 网关、provider 和领域 prompts；旧 ResearchService、FactorLibrary、ComputeQueue、Windows worker job、试用认证；环境路径和事件总线。 |
| `backend/scripts/`、`scripts/` | Tushare 导入、样本/期货池构建、质量扫描、账号/本地启动、环境诊断与发布。 `backend/tests/` 包含 API、注册阶段、准备/训练、表达式、统计、恢复与结论测试和行情目录 fixture；有显式 live/评测辅助脚本。 |
| `docs/`、`models/` | 说明、历史研究收尾报告、演示资源；跟踪的 `models/` 内容只有说明，实际拟合模型由 Recorder 写出。 |
| 本地工作树 | `.runtime/` 已有 DB、日志、各类历史运行目录和 `outputs/`；`.venv/`、`.dist/`、`.npm-cache/` 为现有本地环境/产物；`proposal/` 为审计开始前已有未跟踪内容。数据根目录可外置。 |

跟踪目录按职责归并如下。两套 Stage 子目录均以第 4 节列出的 17 个阶段为名，两套 Skill 子目录分别以第 3 节的 Skill 名为名。

```text
AutoQuant/
├── .github/workflows/
├── backend/
│   ├── app/
│   │   ├── agent/skills/<旧 Skill>/
│   │   ├── contracts/
│   │   ├── core/
│   │   ├── integrations/qlib/models/
│   │   ├── llm/{prompts,providers}/
│   │   ├── modules/{hypothesis,preparation,implementation,validation,experiment,evaluation,reflection}/
│   │   ├── orchestration/
│   │   ├── research_v2/{skills/<现行 Skill>,stages/<阶段>}/
│   │   ├── services/
│   │   └── templates/
│   ├── scripts/
│   └── tests/fixtures/{stock,futures}/features/
├── docs/research-evaluation/
├── frontend/
│   ├── src/{assets,stages/<阶段>}/
│   └── tests/
├── models/
└── scripts/
```

后端核心依赖 FastAPI/Uvicorn、Pydantic 2、LangGraph、Deep Agents、LangChain Anthropic、HTTPX、python-dotenv，量化依赖 PyQLib 0.9.7、LightGBM、XGBoost、PyTorch、Pandas/NumPy。Qlib 使用 MLflow local file store。数据工具额外依赖 Tushare/PyArrow。 `scripts/start.ps1` 选择现有 Python，进入 `backend`，在 `127.0.0.1:8000` 默认端口启动 `app.main:app` 单 worker。开发前端在 `frontend` 执行 `npm run dev`，Vite 将 `/api` 转发至后端，可由 `API_PROXY_TARGET` 覆盖。构建后，存在 `QUANT_FRONTEND_DIST/index.html` 或默认 `frontend/dist/index.html` 时由 FastAPI 同源托管。另有 Windows 试用启动脚本及账号模式。[后端依赖](../backend/requirements.txt) · [数据依赖](../backend/requirements-data.txt) · [前端 manifest](../frontend/package.json) · [启动脚本](../scripts/start.ps1#L1) · [Vite](../frontend/vite.config.ts#L4) · [FastAPI 装配](../backend/app/main.py#L491) · [试用启动](../backend/scripts/start_trial.ps1)

**实现程度。** 已有交互与后台多轮研究、成对实验、测试回测、若干开发期诊断、因子库和结构化证据。全程无人工运行受澄清、失败、数据/凭据、审批和 Agent 行为约束。当前没有面向用户的 Research CLI、研究总时长或 token 预算、统一自动选优/收录政策、与 RD-Agent 共用的既定物料或打分协议。

## 2. System Architecture

```mermaid
flowchart LR
    UI["React Workbench<br/>frontend/src/main.tsx · ResearchWorkbench.tsx"]
    UIRegistry["审批卡和结果注册表<br/>frontend/src/stages/registry.ts"]
    HTTP["HTTP JSON + SSE<br/>backend/app/main.py · research_v2/api.py"]
    RT["ResearchRuntime · ComputeQueue<br/>research_v2/runtime.py · services/compute_queue.py"]
    AG["Deep Agent · 当前会话工具<br/>research_v2/agent.py"]
    ST["Stage registry 与阶段契约<br/>research_v2/stages/"]
    DS["本地 Qlib 日历、标的池、特征<br/>core/config.py · integrations/qlib/feature_store.py"]
    Q["训练 / 组合评估 / 诊断子进程<br/>train_worker.py · evaluation_worker.py · analysis_worker.py"]
    LLM["DeepSeek<br/>ChatAnthropic / LLMGateway"]
    SQL["会话与事件 SQLite<br/>research_v2/store.py"]
    F["因子库 SQLite<br/>services/factor_library.py"]
    FILE["MLflow Recorder + 曲线 JSON<br/>.runtime/outputs"]
    OLD["旧 API · 对话 / 固定 LangGraph<br/>agent/ · services/research.py · orchestration/graph.py"]
    ALT["可注入兼容能力集<br/>research_v2/capabilities.py default_registry"]
    UIRegistry --> UI
    UI <-->|"REST 与事件游标"| HTTP
    HTTP --> RT
    HTTP --> OLD
    RT <--> AG
    AG --> LLM
    RT --> ST
    ALT -.->|"显式注入"| RT
    RT <--> SQL
    AG -.->|"由 Runtime 作用域读取"| SQL
    ST --> Q
    ST --> LLM
    ST <--> F
    OLD --> Q
    OLD --> LLM
    Q --> DS
    Q --> FILE
    ST --> FILE
```

- **Frontend。** Hash 路由选择首页/会话和其他视图。 `Workspace` 操作 API、拉取 snapshot，用 SSE cursor 接收变化并以定时刷新补偿。UI 从 Node、Proposal、Execution、Artifact 和 Evidence 派生流程、审批和图表状态。阶段 UI 注册表导入后端 `stage.json`。可选教学/Workbench demo 有独立 payload/路由；展示的演示结果应由 demo 标记识别。[入口](../frontend/src/main.tsx#L1) · [Workspace](../frontend/src/ResearchWorkbench.tsx#L147) · [API](../frontend/src/researchApi.ts#L128) · [画布](../frontend/src/ResearchCanvas.tsx#L142) · [前端 registry](../frontend/src/stages/registry.ts) · [demo](../backend/app/research_v2/workbench_demo.py)
- **Backend。** `main.v2_runtime()` 按账号或本地默认创建 Runtime。启动恢复排队任务，关闭取消运行任务。默认注册表由 `registered_stage_registry()` 扫描每个 `*/stage.json`、导入同目录 `stage.py` 并注册 `module.stage`。 `define_stage()` 把描述、输入/输出 schema、前置检查、executor、timeout 等包装为 `Capability`。当下的 `registered_stages.py` 是兼容导出；`default_registry()` 是可注入的不同能力集合。 `/api/runs`、`/api/chat` 可进入旧编排和对话。[主入口](../backend/app/main.py#L491) · [Runtime](../backend/app/research_v2/runtime.py#L91) · [注册器](../backend/app/research_v2/stages/__init__.py#L1) · [阶段定义](../backend/app/research_v2/stages/definition.py#L7) · [兼容能力](../backend/app/research_v2/capabilities.py#L517) · [旧入口](../backend/app/main.py#L415)
- **研究、实验与评估。** 研究引擎的可复用边界是 `ResearchRuntime + SessionStore + Registry`，以提案、依赖和结果驱动 DAG。实验执行由阶段和共享 Qlib wrapper 构成。评估由 `QlibEvaluationBackend` 和分析/诊断方法构成，可直接消费训练产物。Worker 通过 stdin/stdout JSON 协议返回结果和部分进度，不依赖 UI。[运行核心](../backend/app/research_v2/runtime.py#L459) · [实验](../backend/app/integrations/qlib/experiment.py#L16) · [评估](../backend/app/integrations/qlib/evaluation.py#L12) · [分析入口](../backend/app/research_v2/analysis_worker.py)
- **持久化。** 会话里的对象、事件、证据和用户审批存在 SQLite，模型/预测/信号与组合细节在 MLflow Recorder，日度曲线另有 JSON。因子表是账号尺度数据。试用版按账号隔离会话与因子表，行情和 Recorder 输出根目录由全局配置共享。旧路径另有会话 DB、研究 JSON 和内存事件总线。[配置](../backend/app/core/config.py#L12) · [Store](../backend/app/research_v2/store.py#L214) · [试用路径](../backend/app/main.py#L58) · [旧服务](../backend/app/services/research.py#L20)

## 3. Agent Architecture

### 3.1 初始化、模型和上下文

`ResearchRuntime.create_session()` 可接受带 `hypothesis` 的首条输入，事务落库后启动 turn；兼容的 `title` 建会话等待 `send()`。 `_run_turn()` 调 `run_agent()`，由 `plan_research()` 每 turn 构造 `create_deep_agent(name='research_director')`。Deep Agents 构建在 LangChain Agent/LangGraph 上。注册阶段版由 `prompt-v2.md`、`REGISTERED_STAGES_PROMPT`、当前审批策略组合，另有 `finalize_stage_decision()` 将无 tool action 的文字回复再尝试转换成结构化行动、收尾或明确等待。首条输入还可触发并发标题生成，标题调用有 25 秒约束。[建会话](../backend/app/research_v2/runtime.py#L171) · [Agent prompt](../backend/app/research_v2/agent.py#L29) · [prompt 文件](../backend/app/research_v2/prompt-v2.md) · [turn 构造](../backend/app/research_v2/agent.py#L330) · [决策补充](../backend/app/research_v2/agent.py#L428)

| LLM 路径 | 当前设置 |
|---|---|
| v2 决策、标题、收尾 | `ChatAnthropic` 指向 DeepSeek Anthropic-compatible endpoint，`QUANT_RESEARCH_MODEL` 默认 `deepseek-flash`，禁用 thinking，单次输出上限 8192，timeout 120s、SDK `max_retries=3`。默认本地实例可用 `DEEPSEEK_API_KEY` 或请求提供 key；试用实例无共享 server key。常规建会话和用户消息若无服务端 key，需随请求提供 key；已记住的会话 key 可供后台阶段使用。 |
| 假设/反思/报告 | `LLMGateway → DeepSeekProvider → HTTPX` 调 DeepSeek chat completions，调用者默认指定 `deepseek-flash`，JSON object、thinking enabled、high reasoning、max_tokens 60000，provider 三次尝试、单 client timeout 360s。阶段和 schema 重试还有各自上限。请求契约有 `temperature`，现 provider 的实际 body 未发送它。 |
| 旧对话 Agent | `app/agent/runtime.py::build_agent` 也使用 Deep Agents 和 DeepSeek Anthropic endpoint，模型名固定 `deepseek-flash`，另外启用旧对话的 thinking 协议及显式权限。 |

[决策模型](../backend/app/research_v2/agent.py#L316) · [领域 provider](../backend/app/llm/providers/deepseek.py#L34) · [假设 Prompt](../backend/app/llm/prompts/hypothesis_factors_full_ops.txt) · [设置 Prompt](../backend/app/llm/prompts/experiment_settings.txt) · [报告 Skill 拼接](../backend/app/research_v2/report.py#L59) · [旧 Agent](../backend/app/agent/runtime.py#L398)

每 turn 读最多 17 条消息、排除当前 turn 后取末 16 条，每条最多 4,000 字符，前置研究偏好并追加本轮输入。回合内部由 SDK 维护 tool-call pairing。跨轮的事实层由 SQLite 的会话原始问题、偏好、计划、摘要、历史事件、DAG、产物、证据和结论提供。Agent 在本会话作用域内主动取证，因子库是共享可选知识源；当前 v2 工具没有跨会话自动提取历史研究经验的接口，也未发现向量库或跨会话学习。旧 `ConversationStore.agent_context` 存对话消息图，旧工具可查询当前账号的历史研究。[上下文](../backend/app/research_v2/agent.py#L372) · [摘要与观察](../backend/app/research_v2/runtime.py#L439) · [持久化](../backend/app/research_v2/store.py#L214) · [旧对话](../backend/app/agent/conversation.py#L17)

LLM 依据 prompt、Skill 文档、当前证据和 capability schema 选择行动；运行时依据显式 schema、输入来源、审批策略与上限执行或等待。每 turn 最多 10 次模型、20 次工具、128 graph steps，外层 turn 为 240s。结束回合的情况包括有效提案、可发布结论、等待说明、超限、错误或取消。结束整个研究与结束一个 turn 有独立状态语义，详见第 9、11 节。符合自动审批条件的连续成功阶段会主动启动观察 turn；需要澄清、重复操作或失败时可能暂停，手动模式需要批准。HTTP 浏览器会话只是外部接入方式，持久研究 Session 是 Runtime 状态边界。[回合上限](../backend/app/research_v2/agent.py#L29) · [自动审查](../backend/app/research_v2/runtime.py#L382) · [观察调度](../backend/app/research_v2/runtime.py#L830)

### 3.2 当前 v2 Agent 可见 Tools

以下名称与 schema 来自 `build_agent`。显式工具和文件工具组成白名单，DomainErrors 将领域错误转换成工具回复。文件 backend 以 `research_v2/skills/` 为虚拟根，应用禁写、隐藏其余 SDK tools。扩展实际通过注册 Stage 和 Skill Markdown 生效。仓库内的其他具名 Python 函数或 worker 不会因此直接成为 Agent 的 tool。[工具实现](../backend/app/research_v2/agent.py#L125) · [可见性与权限](../backend/app/research_v2/agent.py#L252)

| Tool | 输入 → 输出 |
|---|---|
| `get_session_state` | 无 → 会话策略、计划、最近执行、引用目录等会话状态。 |
| `list_research_nodes` | `offset=0` → 分页研究节点。 |
| `get_artifact`、`get_evidence` | 对应 ID → 该会话单项公开产物或证据。 |
| `get_research_history` | `after=0` → 后续事件记录。 |
| `get_execution_result`、`get_action_status` | execution ID 或 proposal ID → 对应执行结果/状态或提案及执行关联。 |
| `list_available_capabilities` | 可选 capability ID → 当前市场的阶段目录或详细描述、schema 和依赖。 |
| `inspect_local_dataset` | 无 → 日历覆盖、标的池、特征、可选标签和训练默认值。 |
| `inspect_baseline_factors` | `query=''` → 当前市场可用的基础/库因子匹配列表。 |
| `validate_factor_expression` | `FactorInput` → 表达式结构及字段预检结果。 |
| `validate_action_inputs` | `ProposalDraft` → 预检 receipt 或结构化错误。 |
| `update_research_plan` | `summary,next_question,open_questions[]` → 计划更新确认，执行结束后由 Runtime 落库。 |
| `propose_research_action` | `ProposalDraft` → 预检/引用确认；由 Runtime 之后写入提案并决定审批。 |
| `conclude_research` | `ResearchConclusion` → 已提交审核标志；之后才可能发布结论。 |
| `ls`、`read_file`、`glob`、`grep` | 目录、文件及范围、glob、搜索表达式 → Skill 虚拟目录列表、文本、匹配路径、文本命中。 |

当前 v2 的七项 Skill 均以 `backend/app/research_v2/skills/<name>/SKILL.md` 提供。共同输入是研究问题和相关产物；输出由 Agent/Stage 产生，Skill 本身是只读指引、没有独立函数返回值。提案 `skill` 与 `stage.json` 的绑定在 Runtime 验证，读取 Skill 事件可记录名称。[Skills](../backend/app/research_v2/skills) · [Skill 绑定与输入验证](../backend/app/research_v2/runtime.py#L196) · [读取活动](../backend/app/research_v2/agent.py#L86)

| Skill | 指引对应的输入 → 作业结果 |
|---|---|
| `research-methodology` | 目标、证据、缺口 → 下一问题、研究设计或收尾判断。 |
| `factor-research` | 假设、目录、因子定义 → Qlib 表达式、可计算性或相关性等诊断设计。 |
| `experiment-design` | 因子、数据集和比较问题 → 对照、切分、标签及模型设置。 |
| `model-and-signal-analysis` | 模型或预测、标签 → 信号覆盖、IC、增量、消融或拟合诊断。 |
| `backtest-and-robustness` | 预测、回测和固定方案 → 组合、风险、分窗或滚动稳健性。 |
| `backtest-report` | 已提交的两组指标 → 可追溯的当轮证据解读。 |
| `evidence-based-reflection` | 假设及已核验结果 → 证据评议、限制和可能的后续假设。 |

### 3.3 仍接线的旧 Agent Tools / Skills

旧接口由 `/api/chat/conversations` 调用。下表以主要参数和返回对象描述，工具的授权、revision、公开输出及显式用户意图检查见 `build_agent`。多数工具以 JSON 字符串返回。文件工具同为 `ls/read_file/glob/grep`，读取旧 Skill 根目录。旧 Agent 构造使用 `GeneralPurposeSubagentProfile(enabled=False)`。[旧工具](../backend/app/agent/runtime.py#L27) · [旧装配](../backend/app/agent/runtime.py#L398)

| Tool | 主要输入 → 输出 |
|---|---|
| `research_status`、`research_diagnostics`、`training_events` | run ID → 状态及可用交互、阻塞详情、最近训练事件。 |
| `research_history`、`research_iteration`、`factor_history` | 无 / run ID+轮次 / 因子名 → 账号近期运行、轮次详情、同名相关研究。 |
| `available_features`、`analyze_hypothesis` | 市场 / 研究要求+市场 → 字段列表 / LLM 假设结果。 |
| `factor_library`、`add_manual_factor`、`delete_manual_factor` | 市场与查询 / 因子定义及元数据 / 市场+因子 ID → 列表、创建或删除结果。 |
| `save_research_factor` | run ID、轮次、factor ID → 入库 ID。 |
| `experiment_schema`、`validate_experiment_settings` | 市场 / JSON 配置 → 默认值与 schema / 结构校验后的设置。 |
| `current_experiment_draft`、`propose_experiment_settings`、`update_baseline_selection` | run ID，后两者有 revision 与 patch 或 add/remove ID → 草稿、更新设置或 ID 选择。 |
| `create_research`、`decide_research` | 请求与市场 / run ID、决定、revision、反馈 → 创建或审批结果。 |
| `enable_auto_iterations`、`disable_auto_iterations` | run ID 和可选目标轮次 / run ID → 启停及对应目标。 |
| `confirm_experiment_settings`、`stop_training` | run ID、revision 和可选配置 / run ID → 确认或停止请求结果。 |
| `validate_factor_expression` | 表达式、市场 → 结构校验结果。 |

旧 Skills 也是只读指引，各项输入与产出由旧 Agent 相应工具承接。 `research-history` 查询历史运行/因子，`research-navigation` 从当前状态解释可执行操作，`research-diagnostics` 从运行状态和事件解释阻塞，`training-control` 从训练事件选择检查或停止，`hypothesis-analysis` 将研究描述转成可讨论假设，`factor-explanation` 从表达式解释含义，`experiment-configuration` 从设置与市场生成可验证草稿，`result-interpretation` 从真实指标生成解读，`auto-iteration` 从用户授权和目标推进有限轮研究。[旧 Skills](../backend/app/agent/skills) · [旧对话执行](../backend/app/agent/chat_service.py#L37)

本次用不发请求的模型对象离线构造两条工具图。安装的 Deep Agents 0.7.41 中，v2 ToolNode 共有 19 项，旧 ToolNode 有 28 项，名称均与上表一致。运行环境另确认 PyQLib 0.9.7、LangGraph 1.2.24。这些是审计环境版本，历史 Recorder 可能使用不同环境。

## 4. Research Workflow

实线表示当前注册阶段的依赖与名义顺序，Agent 每次读到结果后重新提议，审批后才进入执行。诊断可以与常规回测链分支，部分结果可直接支撑报告与结论。节点表示一轮内的具体动作，轮次由已批准的交接递增。

```mermaid
flowchart TD
    U["用户输入<br/>create_session / send"]
    A["Agent 读取会话、数据目录和证据<br/>agent.py: run_agent / plan_research"]
    P["ProposalDraft · preflight · version/digest<br/>runtime.py: _proposal"]
    C{"自动审批条件或人工批准"}
    W["等待、拒绝、编辑或澄清<br/>保留提案历史"]
    D["Runtime 执行：检查输入版本，启动 Stage<br/>runtime.py: _execute"]
    H["StageHypothesis<br/>LLMHypothesis 生成可执行 Qlib 表达式"]
    S["StagePreparation<br/>冻结对照和设置，检查数据与表达式"]
    T["StageExperiment<br/>A 基线 / B 基线加新因子"]
    E["StageEvaluation<br/>测试期信号及股票回测 / 期货模拟"]
    X["可选诊断与消融<br/>主要使用开发或验证样本"]
    WF["异常测试表现触发 Walk-forward<br/>开发期三窗重训"]
    R["StageReport / StageReflection<br/>证据汇总、评议、生成变体"]
    I["StageIteration<br/>交接下一轮假设与配置"]
    O["产物、证据、执行事件<br/>SQLite + Recorder"]
    F["失败或取消<br/>收据、重试或等待"]
    Q["研究结论<br/>冻结证据、独立审阅后发布"]
    L["显式保存当前已完成反思对应的候选因子"]
    U --> A --> P --> C
    C -->|批准| D
    C -->|待确认或拒绝| W
    W -->|反馈或新消息| A
    D --> H --> S --> T --> E
    T --> X
    E --> X
    E --> WF
    E --> R
    X --> R
    WF -->|停止规则未命中或证据不足| R
    WF -->|满足停止规则| Q
    R --> I --> H
    R --> L
    R --> Q
    A -->|主动收尾| Q
    D -->|阶段成功| O
    D -->|异常或取消| F
    O -->|观察 turn| A
```

| 阶段 | 实际实现与调用 |
|---|---|
| 1. Research Hypothesis Generation | 已实现。 `agent.py::run_agent → propose_research_action` 提议 `stage.hypothesis`，首轮输入保留用户原意和澄清，后续由 `StageIteration` 带入具体变体。 `stages/hypothesis/stage.py::run_hypothesis → LLMHypothesis.execute` 产出研究假设、假定与数据需求。 |
| 2. Factor Generation | 已实现于同一个 LLM 假设阶段。 `ParsedHypothesis → HypothesisOutput.factor_specifications/formulas`，输出结构、前瞻引用、公式映射、字段及收益方向可触发拒绝或重试。 |
| 3. Factor Implementation | 表达式实现已接线。 `checked_hypothesis → validate_expression → compile_expression → QlibDataLoader`。当前注册链没有独立代码生成阶段，任意 Python 实现及自定义 Qlib 算子运行器未接线。 |
| 4. Factor Validation | 已实现局部验证。 `preparation_preflight → run_preparation → analysis_worker → QlibPreparationBackend._prepare` 检查数据、依赖、标签与小样本因子可算性；诊断 Stage 可另测相关性、残差与增量。独立抽样 `factor.validate` 属兼容注册表。 |
| 5. Experiment Design | 已实现。假设自然语言设置、市场默认、上轮交接、当前提案 settings 汇入准备契约，提案记录保持条件、改动、成功/失败准则及预检。 |
| 6. Control Group Construction | 已实现。 `preparation_preflight → FactorLibrary.resolve` 解析 1–200 个不同 ID，保存定义快照；训练读取冻结 A，并在共享原始载入后删除候选列。 |
| 7. Treatment Group Construction | 已实现。 `train_worker.main` 用同一 A 再加当轮候选列构造 B。消融时对照为全套减一个指定新增因子，实验为全套。 |
| 8. Model Training | 已实现。 `experiment_preflight → run_experiment → QlibExperimentBackend.execute → train_worker.main`，A/B 两个 recorder 顺序训练。默认注册路径保存验证与测试预测。 |
| 9. Signal Analysis | 已实现。 `evaluation_worker` 的 Qlib `SigAnaRecord` 或期货日度计算，在测试预测上产出 IC、Rank IC。专项诊断用保存的验证预测，部分阶段支持同方案测试评议。 |
| 10. Portfolio Backtesting | 股票已实现。 `run_evaluation → QlibEvaluationBackend.execute → evaluation_worker.main → PortAnaRecord`。期货执行 `future_simulation`，交易层未实现。 |
| 11. Evaluation | 已实现。组合与信号指标入 `StageEvaluation`，按需加 `StageReport`、诊断报告、证据与交互式比较。 |
| 12. Reflection | 已实现，可选。 `reflection_preflight → run_reflection → LLMReflection.execute` 第一段评议，第二段按需生成开发期可检验变体。 |
| 13. Factor Acceptance / Rejection | 具备提案的审批/拒绝和研究结论，缺少自动因子接受/拒绝状态及统一门槛。Walk-forward 停止针对研究方案的诊断。 |
| 14. Factor Library Update | 已实现显式更新。 `save_stage_factor()` 从已核验反思指向的该轮假设取因子，经用户保存操作写库；常规训练和结论不自动晋升因子。 |
| 15. Next Research Iteration | 已实现有条件迭代。 `handoff_from_reflection → run_iteration → hypothesis_preflight` 携带变体、配置和轮次。成功执行通过 `_terminal → _observe → _maybe_observe` 重新唤起 Agent，无固定的必经诊断环。 |

[假设与首轮限制](../backend/app/research_v2/stages/hypothesis/stage.py#L31) · [LLM 假设](../backend/app/modules/hypothesis/llm.py#L77) · [准备](../backend/app/research_v2/stages/preparation/stage.py#L23) · [实验](../backend/app/research_v2/stages/experiment/stage.py#L11) · [评估](../backend/app/research_v2/stages/evaluation/stage.py#L12) · [反思](../backend/app/research_v2/stages/reflection/stage.py#L35) · [交接](../backend/app/research_v2/stages/iteration/stage.py#L9) · [观察调度](../backend/app/research_v2/runtime.py#L408)

实际发现 17 个注册 Stage。上表中的主链有 `hypothesis/preparation/experiment/evaluation/report/reflection/iteration`，其余是 `factor_correlation/neutralization/orthogonalization/marginal_contribution/ablation/parameter_sensitivity/robustness/statistical_significance/risk_exposure/walk_forward`。后十项度量在第 8 节逐项列出。当前 registry 没有 `stage.measurement`，已有 `StageMeasurement` 的证据与读取、收尾兼容逻辑仍在。由 `default_registry()` 注入时，可运行 `factor.construct/validate`、`model.train`、`signal.evaluate/robustness/regime_analysis`、`model.overfitting_diagnostics`、`portfolio.backtest`、`research.generate_report`、`factor.save`、`research.end_branch`。旧 `ResearchService` 继续走 `build_graph()` 的固定 Hypothesis → Preparation → Experiment → Evaluation → Reflection 图。[注册器](../backend/app/research_v2/stages/__init__.py#L7) · [兼容能力](../backend/app/research_v2/capabilities.py#L517) · [历史 Measurement](../backend/app/research_v2/conclusion_evidence.py#L45) · [旧编排](../backend/app/orchestration/graph.py#L19)

## 5. Factor System

- **定义与创建。** `FactorSpecification` 持有 `factor_id, factor_name, hypothesis, description, required_fields, lookback_window, frequency, expected_direction, implementation_type, qlib_expression` 等元数据。初次研究时 LLM 可组合目录已有字段和许可算子生成库中不存在的表达式。它也可基于本轮已使用字段创建下一轮结构不同的表达式。人工在因子库添加表达式；兼容 `FactorInput` 另以简化 schema 接受 name、expression、hypothesis、description 等。当前训练只接受 `QLIB_EXPRESSION`。[因子契约](../backend/app/integrations/qlib/contracts.py#L10) · [兼容契约](../backend/app/research_v2/contracts.py#L144) · [反思生成](../backend/app/modules/reflection/llm.py#L236)
- **表达式支持。** `validate_expression` 先把 `$field` 替换为可解析的 AST 名称并查动态 catalog，再限制表达式和参数。允许数值常量、单项正负、`+ - * / ** & |`、单个比较、`Abs/Sign/Log/Not`、`Power/Add/Sub/Mul/Div/Greater/Less/Gt/Ge/Lt/Le/Eq/Ne/And/Or`、`Ref/Mean/Sum/Std/Var/Skew/Kurt/Max/IdxMax/Min/IdxMin/Med/Mad/Rank/Count/Delta/Slope/Rsquare/Resi/WMA/EMA`、`Corr/Cov/If/Quantile/Rolling/ChangeInstrument/Mask`。回看 1–1000 个交易日，EMA 有 `0<alpha<1` 的浮点例外，Quantile 参数在 0–1。 `Greater/Less` 是逐点取较大/较小值，`Rank` 是滚动时序算子。语法不允许访问属性、任意调用、无窗口的截面 Rank、负/零 Ref 窗及不兼容的 `TResample`。 `compile_expression` 将表达式对象的一元负号改写为 `Mul(-1,...)`。因子表达式上限 4,000 字符，兼容构造 tool 的 `FactorInput.expression` 上限 1,000。[语法白名单及编译](../backend/app/integrations/qlib/expressions.py#L13)
- **内置库。** 代码生成 20 个 Alpha158 派生量价因子。 `KMID,KLEN,KMID2,KUP,KUP2,KLOW,KLOW2,KSFT,KSFT2,OPEN0,HIGH0,LOW0` 加 `ROC{5,10,20,60}`、`MA{5,10,20,60}`。ROC 当前公式为 `Ref($close,n)/$close`，MA 为 `Mean($close,n)/$close`。ID 为 `base:<name>`，对股票/期货共享，因子库查询时拼入，不占 SQLite 行。[内置定义](../backend/app/services/factor_library.py#L30)
- **唯一性与去重。** 假设关联公式与因子 ID，`checked_hypothesis` 要求同一输出中 ID 唯一且公式一一对应，阶段产物另有 UUID。手工和研究库条目用 UUID，研究保存按 `session:stage-hypothesis:factor` 之类来源键幂等，旧入口用其 run/轮次来源。 `FactorLibrary.resolve` 拒绝重复 baseline ID。库没有按表达式、名称、等价 AST 或相关性作全局去重，A 中的等价表达式与 B 的候选可重复。[去重约束](../backend/app/services/factor_library.py#L65) · [阶段校验](../backend/app/research_v2/stages/common.py#L32) · [入库键](../backend/app/research_v2/stages/factors.py#L6)
- **计算与有效性。** 样本检查读取本地 Qlib 特征，训练按组构造 DatasetH，诊断可按冻结表达式重读同一市场及窗口。Preparation 会检查注册字段、可用文件、覆盖和抽样有限值。兼容的 `factor.validate` 明确返回有限行、总行、有效标的、交易日等；当前注册的相关性、正交化、中性化及消融进一步提供可核对的统计，未形成强制上线 gate。应用层没有跨研究的持久因子值缓存或按因子 hash 自动回填结果，Qlib 自身内部缓存取决于导入配置及进程。[准备执行](../backend/app/integrations/qlib/preparation.py#L159) · [校验 worker](../backend/app/research_v2/analysis_worker.py#L27) · [训练载入](../backend/app/integrations/qlib/train_worker.py#L97)
- **入库与继承。** `FactorLibrary` SQLite 保存 manual/research 定义及可选 specification，阶段保存要求 verified `StageReflection`，取该反思关联的原轮假设因子，未检查策略是否改善或结论是否 supported。下一轮经 `StageIteration` 带入新的候选及原实验设置，同样 baseline ID 优先复用此前快照。上一轮新增因子不会因此成为下一轮基线。被拒绝的提案、反馈、已生成因子或反思可在原研究记录中留下，未运行的提案无后续候选，未发现专门的拒绝因子库/黑名单或跨研究自动避让。[现行保存](../backend/app/research_v2/stages/factors.py#L6) · [反思交接](../backend/app/research_v2/stages/common.py#L50) · [对照继承](../backend/app/research_v2/stages/preparation/stage.py#L43)

## 6. Experiment Engine

**创建和冻结。** `ProposalDraft` 有 capability/skill、研究问题、rationale、证据/父节点/输入产物引用、参数、保持条件、改动、成功/失败标准和限制。 `ResearchRuntime._proposal` 解析真实 ID，保存 `input_versions`、能力版本、`preflight.stage_input`、谱系、预期输出、`version/digest`。审批检验版本与摘要、固化 A 因子及参数，创建 Node/Execution。 `_execute` 再验证冻结输入、阶段和文件，提交类型化输出及 evidence 或失败。模型、因子定义、切分与账号资源条件都有契约，主链本地行情文件没有随实验制作一份完整快照。[提案契约](../backend/app/research_v2/contracts.py#L77) · [冻结与排队](../backend/app/research_v2/runtime.py#L239) · [审批](../backend/app/research_v2/runtime.py#L325) · [执行](../backend/app/research_v2/runtime.py#L459)

实验数据结构为 `ExperimentInput(preparation: PreparationOutput, factor_specifications, data_config, experiment_config, run_id, iteration_id, research_validation_only, rank_ic_source)`。运行时读取 `preparation.settings`、`factor_specifications`，兼容 schema 中默认的 `data_config / experiment_config` 没有接到该 worker 的通用自定义 task 执行。 `ExperimentOutput` 包含 recorder/model/config/prediction/label 引用、状态、`training_metadata` 和两个 `group_results`，结果中含两组 recorder、`best_iteration` 与 `best_metrics`。A/B 共享加载到的原始日期、标的与候选所需字段，A 在预处理前删列。按训练区间分别拟合预处理，训练 worker 核对两组标签指纹，评估入口核对预测索引。主路径不按 B 有效值删除 A 的日期，后续模型使用填补特征。[实验契约](../backend/app/modules/experiment/contracts.py#L6) · [共享数据装载及训练](../backend/app/integrations/qlib/train_worker.py#L61) · [评估索引检查](../backend/app/integrations/qlib/evaluation_worker.py#L101)

### 6.1 已有实跑记录的配置投影

以下来自本地 SQLite 一条非 demo、`quality=verified` 的 `StageExperiment`。只展示获批输入的非敏感字段，省略用户内容、候选表达式、完整因子列表、ID 及未选模型的参数。20 个基线条目均为 `base:`，两组 recorder 均记录 best_iteration=1。配置投影供查阅，完整 worker 输入仍需要上述契约里的剩余字段。

```json
{
  "research_validation_only": false,
  "preparation": {
    "settings": {
      "asset_type": "stock",
      "market": "test250",
      "instrument_limit": null,
      "model": "LightGBM",
      "label_horizon_days": 1,
      "train_start": "2017-09-25",
      "train_end": "2018-06-29",
      "valid_start": "2018-07-02",
      "valid_end": "2018-09-28",
      "test_start": "2018-10-08",
      "test_end": "2019-04-26",
      "max_depth": 8,
      "num_leaves": 210,
      "learning_rate": 0.2,
      "num_boost_round": 1000,
      "early_stopping_rounds": 50
    }
  }
}
```

### 6.2 调度、缓存和失败

训练与组合评估用 `asyncio.create_subprocess_exec` 起独立 Python，子进程用一行 JSON stdin，stdout 以 NDJSON 发送进度、结果和错误。准备和诊断走 `analysis_worker`。CPU 型 Stage 进 `ComputeQueue`，默认 1 个 slot，同一常规 Runtime 的 `QUANT_COMPUTE_SLOTS` 可增加并发，试用账号共享单 slot；同一训练的 A/B 顺序运行。LLM/轻量阶段 `worker=False`，通常在后端进程的 async task 执行。消融与滚动重训另起训练 worker。应用保存模型、预测和结果，可用实际产物独立评估，重复训练/回测没有配置命中复用缓存；自动审批遇到相同阶段、输入版本及参数可退回人工。模型种子固定见第 7 节。[训练进程](../backend/app/integrations/qlib/experiment.py#L30) · [评估进程](../backend/app/integrations/qlib/evaluation.py#L25) · [分析进程](../backend/app/research_v2/capabilities.py#L229) · [调度](../backend/app/services/compute_queue.py#L8)

训练 2,400s、评估 600s、消融 4,200s、Walk-forward 7,500s，多数其他注册阶段 600s。Timeout 从进入执行后的受限段计，队列等待及研究总时长不受同一上限。取消会退出任务并 kill/await 运行子进程或移除等待任务。输出无效、数据异常、失败、超时与取消有结构化错误，已失败的注册阶段不会自动触发下一阶段。可重试错误生成新的待批提案，记录 `retry_of`；重启恢复排队项，运行中的训练/评估标记失败后从头重跑，模型权重/迭代进度续训未实现。旧路径可停止运行中的训练，旧历史 JSON 不恢复活 LangGraph checkpoint。[定义默认](../backend/app/research_v2/stages/definition.py#L7) · [取消和重试](../backend/app/research_v2/runtime.py#L598) · [启动恢复](../backend/app/research_v2/runtime.py#L107) · [旧服务](../backend/app/services/research.py#L48)

可脱离 Agent 和 Web UI 调用 `QlibExperimentBackend.execute(ExperimentInput, ExecutionContext)`，也可用内部 stdin 协议直接启动训练模块。两者仍依赖本地行情、准备结果、MLflow 输出路径和合法 ID/配置，公开应用级研究 CLI 尚未提供。具体入口见第 12 节。

## 7. Data & Qlib Pipeline

### 7.1 数据源和窗口

| 项目 | 代码默认、配置文件和运行时来源 |
|---|---|
| 路径优先级与格式 | `core/config.py` 加载项目 `.env`，已有环境变量优先；相对路径从 repo root 解析。默认 `datasets/stock`、`datasets/futures`，由 `QUANT_DATASETS_ROOT / QUANT_STOCK_DATA_ROOT / QUANT_FUTURE_DATA_ROOT` 覆盖。日历 `qlib_cn/calendars/day.txt`、池 `qlib_cn/instruments/<pool>.txt`、字段注册及说明 `features/catalog.json, FEATURES.md`、字段优先 `features/<field>.day/<instrument>.bin`。Qlib 多处以 `region='cn', kernels=1` 初始化。 |
| 股票来源 | 样本安装脚本支持固定下载/本地压缩包并验证 SHA-256，预设样本覆盖 2017-07-03 至 2019-04-26。Tushare Pro 脚本可从日线、复权、每日基本面、指数、成分等来源构建另一个股票目录，CLI 默认请求起止 2025-08-01 至 2026-11-24，输出写 manifest 和 catalog。早期 `import_tushare_daily_basic.py` 可补日频基本面，`build_stock_pool.py` 从已有质量缓存重建固定样本。应用研究执行直接读本地行情。 |
| 股票池 | `test250` 默认，另有 `csi300, csi500, all`；实际候选以安装的池和日历文件为准。运行参数 `instrument_limit` 可取 1–3000 或 null。设置上限时取 `D.list_instruments(..., as_list=True)` 前 N，转成固定列表；常规流程选择包含预测区间，滚动选择止于各窗训练末尾。 |
| 期货来源与池 | 使用外置 Qlib 日频文件。 `build_future_pool.py` 从 `contracts.parquet`、交易所日历及普通合约日频 Parquet 读取上一交易日持仓量，按交易所产品组选择下一日的主力，排除过到期日，落 `main_dev.txt`、选择 CSV 和 manifest。产品组 IF/IC、M/I、SR/TA、RB/CU、SC、SI，包含中金所、大商所、郑商所、上期所、能源中心及广期所。这里只确认 pool builder 的上游文件要求，原始行情实际供应和接入版本取决于外部目录。支持 `main_dev`，不允许固定股票式标的上限。 |
| 股票回退切分 | Train 2017-09-25–2018-06-29，Validation 2018-07-02–2018-09-28，Test 2018-10-08–2019-04-26。若有 `test250_manifest.json` 完整 defaults，优先用该文件日期；否则日历不覆盖原默认且至少 90 天时预留 `min(60, n//5)` 热身，按剩余交易日累计 60% 和 82% 划界。Tushare 导入的 manifest 自身采用其 54%/82% 划界计算，并留最后一日给 executor。 |
| 期货回退切分 | Train 2008-01-01–2014-12-31，Validation 2015-01-01–2016-12-31，Test 2017-01-01–2020-08-01；最终依可用行情、获批 settings 和交易日历。 |
| 动态字段/预处理 | catalog 决定可引用字段，UI/目录只列有 `.bin` 的字段。Qlib `RobustZScoreNorm` 在训练期拟合每列 median 和 `1.4826 × MAD`（带数值稳定项），默认裁到 [-3,3]；`Fillna` 默认补 0；`DropnaLabel` 对 learn handler 去缺标签。A/B 从同样的 raw loader 读入，A 删列。Tushare 安装代码以首个有效复权因子作基准、转成交量为股/金额为元，字段有量价、估值/流通、换手及行业编码。 |
| Label 与防越界 | 固定 `Ref($close,-(1+h))/Ref($close,-1)-1`，语义为 t+1 到 t+1+h 收盘收益。股票 h=1/5，期货 h=1，默认 h=1。各分区保留最后 `h+1` 日供标签退出，最后可用信号日为 `calendar[-(h+2)]`。切分须有序互斥，评估标签表达式与训练 metadata 交叉校验。 |
| 数据版本 | 校验型能力或诊断对日历/catalog/标的池的内容和特征文件名、大小、mtime 做指纹；Qlib 标签按排序索引、值和标签表达式做 fingerprint，文件产物有 SHA-256。固定 ZIP 有源码常量 hash。常规 StageExperiment/StageEvaluation 没有保存每一行情文件的不可变版本，也没有统一数据快照引用或包级运行 manifest。 |

[配置](../backend/app/core/config.py#L12) · [字段优先存储](../backend/app/integrations/qlib/feature_store.py#L6) · [样本安装器](../scripts/install_stock_sample.py#L16) · [Tushare 导入](../backend/scripts/import_tushare_stock_1y.py#L177) · [旧样本池](../backend/scripts/build_stock_pool.py#L12) · [期货池](../backend/scripts/build_future_pool.py#L16) · [默认切分](../backend/app/modules/preparation/settings.py#L7) · [契约](../backend/app/modules/preparation/contracts.py#L11) · [标签](../backend/app/integrations/qlib/labels.py#L7) · [预处理接线](../backend/app/integrations/qlib/train_worker.py#L97) · [数据指纹](../backend/app/research_v2/capabilities.py#L56)

**泄漏边界。** AST 检查保护特征的负向 Ref，日期 purge、训练期拟合处理器和共享标签保护模型内部切分。启用普通非滚动 `instrument_limit` 时名单可利用实际预测区间的池覆盖；样本安装/构建中的完整窗口筛选引入未来可用性先验。Tushare 指数池采用末段权重快照和当前在市股票，脚本将映射行业值写入多个交易日。若据这些输入做 point-in-time 成分、退市股票或行业中性结论，会引入存活/回填偏差。 `test_exposure` 记录同会话重叠窗口，当前编排仍让 Agent 看见获批测试回测与评议。隔离细节见第 8、9 节。[股票池采样](../scripts/install_stock_sample.py#L43) · [权重与在市过滤](../backend/scripts/import_tushare_stock_1y.py#L208) · [行业及完整覆盖处理](../backend/scripts/import_tushare_stock_1y.py#L315) · [窗口披露](../backend/app/research_v2/runtime.py#L408)

本次运行环境两种资产的配置解析到各自默认数据路径，未发现对应目录/日历，`inspect_dataset()` 返回两类资产的空可用池。历史 SQLite 可读的股票结果属于此前运行，不能判定现有服务进程是否另带环境变量、外部账户配置或其他数据根。源码中的日期和标的是协议或导入默认值。

### 7.2 Model

| 模型 | 默认超参数和训练方式 |
|---|---|
| LightGBM（默认） | Qlib `LGBModel(loss='mse')`，depth 8、leaves 210、lr 0.2、最多 1000 rounds、早停 50、4 threads、seed 42。记录最佳 boosting iteration 及当时 train/valid 损失。 |
| XGBoost | Qlib `XGBModel(objective='reg:squarederror')`，共用 depth、lr、boost rounds、早停，4 threads、seed 42；XGBoost best_iteration 转成从 1 计数。 |
| LinearModel | `ols` 默认，可选 `nnls/ridge/lasso`，alpha 默认 0，默认无截距，`include_valid=False`。OLS/NNLS 禁止非零 alpha。评估需要时另记 train/valid MSE，best_iteration 设 0，无随机种子入口。 |
| MLP | Qlib `DNNModelPytorch`，CPU、seed=42，单隐层 256，lr 0.001，max_steps 300，batch 2000，早停 50，每 20 steps 评估，优化器 gd（可选 adam），weight decay 0，带 ReduceLROnPlateau。按 best_step 对应 loss。 |

模型由 `PreparationSettings.model` 选择，用户和 Agent 可通过自然语言配置解析及获批的准备参数调整，A/B 同一套设置。常规模型早停使用 Validation，滚动的非线性模型使用当轮训练窗内部早停，外部评分窗独立于该早停。模型选择调度器、全局 AutoML、可覆盖随机种子及全栈确定性开关未发现。 `stage.parameter_sensitivity` 比较已训练的可比单参数变体。[参数](../backend/app/modules/preparation/contracts.py#L11) · [模型训练](../backend/app/integrations/qlib/train_worker.py#L132) · [线性与 MLP](../backend/app/integrations/qlib/models/__init__.py#L5) · [敏感性](../backend/app/research_v2/stages/experiment_checks.py#L200)

### 7.3 Portfolio

| 参数 | 股票 | 期货 |
|---|---|---|
| 模拟 / 策略 | Qlib `TopkDropoutStrategy` + `SimulatorExecutor` | 每信号日按预测选前 `ceil(0.2 × n)` 个合约，对可用 t+1→t+2 收盘收益等权平均 |
| TopK / Dropout | TopK=50、n_drop=5；日频，成员少于或等于 50 时组合可能难以区分 | 20%（至少一个），无 dropout；按信号日期归属 |
| 资金 / Benchmark | 初始 100,000,000；csi500 为 SH000905，其他为 SH000300 | 无资金撮合和基准 |
| 费用 / 价格 | open 0.0005、close 0.0015、min_cost 5，成交 close | 无费用，前瞻标签价差 |
| 约束 | Qlib Exchange，阈值 0.095，Exchange 以 `$change` 计算各方向限制，以缺失报价等判停；当前 Qlib TopK 策略默认 `forbid_all_trade_at_limit=True`，任一方向处于限制即跳过，默认以此前一步的 signal、`risk_degree=0.95` 分配，`only_tradable=False`。应用未指定成交量上限、冲击/市场参与率模型或逐股限幅；交易单位继承 CN Qlib 默认与行情支持。 | 无保证金、乘数、逐日结算、换月撮合、到期或流动约束；缺标签会从平均中排除。 |

股票 worker 把预测中标的集合传给 exchange，两组对齐，配置测试开始/结束日；若批准的结束日到达日历尾部则裁至倒数第二个交易日。预测区间还依标签 purge，组合报告日与 IC 有效日不必相同。用户可改日期/市场等间接参数，当前 `EvaluationInput.strategy_config, backtest_config, benchmark` 字段没有转发到主 worker 替换这些硬编码设置。五日预测在日频策略内仍逐日换仓。[评估配置](../backend/app/integrations/qlib/evaluation_worker.py#L65) · [期货模拟](../backend/app/integrations/qlib/evaluation_worker.py#L18) · [评估封装](../backend/app/integrations/qlib/evaluation.py#L25) · [Qlib 限幅实现](../.venv/Lib/site-packages/qlib/backtest/exchange.py#L273) · [Qlib 信号与策略默认](../.venv/Lib/site-packages/qlib/contrib/strategy/signal_strategy.py#L80)

## 8. Current Evaluation System

### 8.1 现行股票指标

数据来自已完成的两组 Recorder。 `run_evaluation()` 以 `isolate_recorder=True` 调评估，股票路径把两组 pred/label 各复制入新的 analysis Recorder，再运行 `SigAnaRecord`、`PortAnaRecord`。评估输出在 `StageEvaluation.content.groups[].metrics` 和对应 evidence。顶层 `signal_analysis_results / portfolio_analysis_results / benchmark_comparison` 在该 wrapper 返回空字典，调用方应读取 `groups`。组合日频序列由 `charts/<run>/<iteration>.json` 保存。以下公式用 (N) 表示实际报告交易日数，用 (r_t = gross_t - cost_t)、(b_t = benchmark_t)。 `gross/cost/bench` 的缺值按 worker 填 0，非有限输出映射为 JSON null。[阶段入口](../backend/app/research_v2/stages/evaluation/stage.py#L12) · [产物与输出契约](../backend/app/integrations/qlib/evaluation.py#L25) · [日度和汇总](../backend/app/integrations/qlib/evaluation_worker.py#L65)

| 指标字段 | 计算口径 | 样本、频率与输出 |
|---|---|---|
| `cumulative_return` | `NAV_N − 1`，`NAV_t = ∏(1+r_t)` | 设置的 Test 组合窗口，逐日复利，汇总 JSON。 |
| `benchmark_cumulative_return` | `∏(1+b_t) − 1` | 同一报告日期的 Qlib benchmark，逐日复利。 |
| `annualized_return`（ARR、页面年化收益） | Qlib `risk_analysis(r, freq='day', mode='product')` 的 `NAV_N^(238/N) − 1`，为扣交易成本后的绝对年化组合收益。 | Test 日度净收益，汇总 JSON。本机安装的 PyQLib 实现按 238 年化，函数 docstring 写 252，实际代码为准。 |
| `max_drawdown` | `min_t(NAV_t/max(1, NAV_1...NAV_t) − 1)`，为非正比例值。 | Test 日度净 NAV，并纳入初始 NAV=1；保存日度和汇总。 |
| `risk_adjusted_return` | Qlib product 模式的 information_ratio，`(NAV_N^(1/N)−1) / sd(log(1+r)) × sqrt(238)`，标准差 ddof=1。 | Test 日度净收益，公式不减基准收益或无风险利率。页面显示收益风险比。 |
| `excess_information_ratio` | Qlib sum 模式 IR。`mean(r−b) / sd(r−b) × sqrt(238)`，ddof=1。 | Test 日度净超额收益，汇总 JSON。 |
| `ic`、`rank_ic` | 先按 signal date 将预测与前瞻 label 对齐，做股票截面 Pearson 与 Spearman，然后对各自有效日等权平均。常数或有效样本不足的截面产生缺值。 | Label purge 后的 Test 信号区间， `SigAnaRecord → calc_ic`，逐日 `ic.pkl / ric.pkl` 和汇总 JSON。 |
| `icir`、`rank_icir` | 日度 IC 或 Rank IC 的均值除以其样本标准差，未乘年化因子。非有限或分母不可用时为 null。 | 同一信号区间，汇总 JSON。名称与超额 IR 区别见上。 |
| `average_turnover`、`total_cost` | Qlib report 的日度 turnover 算术均值，及日度成本率算术和。 | Test 组合日，换手序列和两项汇总指标。 `total_cost` 是率的和。 |
| `days` | Qlib 组合报告行数。 | Test 组合日数。它与有效 IC 天数可能不同。 |
| 曲线字段 | `date, daily_return=r_t, cumulative_return=NAV_t−1, benchmark_return=BMNAV_t−1, relative_return=NAV_t−BMNAV_t, drawdown, turnover`。 | 每组合日一条 JSON，按 control 和 experiment 分组。相对曲线是累计净值之差，若需超额日收益应从原报告计算 (r_t-b_t)。 |

[App 指标公式](../backend/app/integrations/qlib/evaluation_worker.py#L101) · [安装的 Qlib risk_analysis](../.venv/Lib/site-packages/qlib/contrib/evaluate.py#L27) · [Qlib calc_ic](../.venv/Lib/site-packages/qlib/contrib/eva/alpha.py#L160) · [Qlib signal/portfolio records](../.venv/Lib/site-packages/qlib/workflow/record_temp.py#L296)

**Recorder 内的扩展指标。** `SigAnaRecord` 记录 IC/ICIR/Rank IC/Rank ICIR，`ana_long_short` 默认关闭。 `PortAnaRecord` 另按测试回测日计算 `return−bench` 与 `return−bench−cost` 两套 Qlib sum 风险表，包含日度 mean/std、`mean×238` 的算术年化、IR、累计和路径的最大回撤；产出 `port_analysis_1day.pkl` 并记录 MLflow metrics。这些年化超额量及回撤口径与应用层 ARR/MDD 不同。默认日频 indicators 汇总还记录 Qlib `ffr`（成交完成率）、`pa`（成交价优势）、`pos`（正价差率），来自撮合指标，`indicator_analysis` 默认 mean，具体用 Qlib 日度均值权重，保存 pickle/MLflow；应用 API 的汇总 `groups[].metrics` 不收这三项。[Qlib 当日信号](../.venv/Lib/site-packages/qlib/workflow/record_temp.py#L296) · [Qlib 组合产物](../.venv/Lib/site-packages/qlib/workflow/record_temp.py#L475) · [指标准则](../.venv/Lib/site-packages/qlib/contrib/evaluate.py#L97)

### 8.2 期货指标

`future_simulation()` 在 Test 逐信号日按预测取前 20% 合约后对可用标签等权均值，丢弃无收益日。累计收益是 `∏(1+r_t)−1`，ARR 是 `NAV_N^(252/N)−1`（NAV>0），MDD 含初始净值 1，收益风险比为 `mean(r)/sd(r)×sqrt(252)`，本实现成本为零且不进行撮合。以同日可用预测及 label 做 Pearson、Spearman，再对有效日求均值与无年化的均值/标准差。 `days` 为有收益的信号日，基准回报、超额 IR、换手、成本为空或字段不提供。输出为两组 JSON、日序列；期货路径在股票 recorder 隔离及 Qlib 组合/信号生产之前返回，未写同组的股票型信号/组合 pickle。[期货指标](../backend/app/integrations/qlib/evaluation_worker.py#L18) · [期货警告及默认模型](../backend/app/integrations/qlib/evaluation.py#L67)

### 8.3 因子与增量评估

主训练/回测任务比较 A/B 的同样指标，`Evaluation.tsx` 的差值逐项取 B−A，有限值才展示，百分比型当百分点。报告由 LLM 决定解释重点，后端只允许实际指标键、校验唯一性并填入两组原始数值。 `IterationSummary` 摘录实验组 Rank IC、累计收益、最大回撤与评估文字。训练损失从模型的 train/validation history 取最佳迭代，使用底层 MSE/L2、RMSE 等模型相应口径，或线性/MLP 的 MSE；准备小样本计数按状态统计。仅当前可选诊断产物包含更细的共享样本和增量指标。[前端比较](../frontend/src/Evaluation.tsx#L8) · [报告数值绑定](../backend/app/research_v2/report.py#L59) · [轮次摘要](../backend/app/research_v2/iteration_summary.py#L14) · [best_metrics](../backend/app/integrations/qlib/train_worker.py#L165)

原生训练 Recorder 另保存 LightGBM 按 boosting iteration 的 train/valid 损失曲线。MLP 每步记 `train_loss`，评估步记录 `val_loss`、`val_metric`，并记录 learning rate 和 best step。 `val_metric` 调 PyQLib `-ICLoss`，按日期用标准化预测与标签的点积求均值，跳过不足 50 项或接近常数的截面。早停用验证损失，原生 IC 指标独立于后续评估的 Pandas Rank IC。历史股票样例以存档累计收益与 137 个报告日按 238 重新年化，所得 0.42186951 与存档 ARR 一致。[LightGBM Recorder](../.venv/Lib/site-packages/qlib/contrib/model/gbdt.py#L65) · [MLP Recorder](../.venv/Lib/site-packages/qlib/contrib/model/pytorch_nn.py#L254) · [原生 ICLoss](../.venv/Lib/site-packages/qlib/contrib/meta/data_selection/utils.py#L12)

| 实际入口/指标 | 数据区间、计算频率、公式与输出 |
|---|---|
| `stage.factor_correlation` | 冻结候选、A 因子与 Qlib 标签，在共享日频截面内逐日算候选–对照 Spearman，按日等权得到数值相关性；各因子的每日截面 Pearson IC 序列之间再算时序 Pearson；按平均秩及每端 `floor(n/5)` 构造上下组标签等权收益差，两个因子 spread 序列之间算 Pearson。报告配对数、覆盖/排除、三类相关性及 gaps。 |
| `stage.orthogonalization`、`stage.neutralization` | 截面把候选去均值后对 A 列（正交化）或风险列（中性化）最小二乘残差化。风险可用滞后 20 日实现波动率，或股票行业虚拟变量与 log 总市值，视实际字段可用性。输出原/残差信号的日等权 Pearson IC/Spearman、两者的差、样本覆盖、原/余最大绝对暴露及解释方差 `1−‖resid‖²/‖centered‖²` 的日均。用有效项、秩及残差暴露门槛处理退化，结果作为诊断。 |
| `stage.marginal_contribution` | 同实验 A/B 验证期预测及共同标签，每日 Pearson IC、Spearman Rank IC，再对共同合格日等权平均，取 B−A，附可用日数、样本宽度和剔除原因。 |
| `stage.ablation` | 从冻结原实验指定唯一新增因子。全量 vs 仅除该因子各重训一次，验证集特征与标签一致时按前述公式比较配对 IC/Rank IC；另有 recorder refs 和调参与源实验关联。 |
| `stage.parameter_sensitivity` | 多份已完成的同假设实验，校验其 baseline、候选、标签、日期、池、模型等一致，仅允许批准的单参数变化。所有取值在同日期标的与标签上计算 A/B 均值及 delta，再报相对于参考变体的 Rank IC 增量差与范围。 |
| `stage.robustness` | 在已批准窗口按交易日均分成三个连续子窗，每窗 purge 标签尾部，用同一双组模型的预测计算分窗 IC、Rank IC、B−A、覆盖及正增量窗数。 |
| `stage.statistical_significance` | 对共同样本的日度 B−A Rank IC 取均值，给 Bartlett/Newey–West HAC 标准误、双侧 95% CI、normal approximation p 值、带宽、状态和日序列。带宽 `max(h−1,floor(4(n/100)^(2/9)))`，以交易日 gap 配对滞后。至少 30 日、达到审批日数且覆盖 ≥80%，时序方差退化时证据不足。单次检验，无多重比较校正。 |
| `stage.risk_exposure` | 共同行情与预测截面中，连续风险因子按 Pearson corr，行业按相关比 η=`sqrt(组间平方和/总平方和)`。保存 A/B 有符号均值、绝对值均值及差、覆盖。 |
| `stage.walk_forward` | 由冻结的测试评估触发，扩展训练窗逐一重训，评分窗取原 Validation 的三个不重叠区间。每窗输出训练/评分的共同有效日、低广度及不可评分日、均值 A/B Rank IC、均值增量和停止命中，以及实际窗口/recorder。每日并列平均秩后 Pearson 得到 Spearman，评分均值日等权。 |
| 兼容 `factor.validate` | 抽样落在指定 pool/窗口，Qlib 计算表达式，以有限值过滤并报有限行/总行、标的数、交易日、Qlib 版本，无因子收益门槛。 |
| 兼容 `signal.evaluate / robustness / regime_analysis` | 使用验证预测和共同 label，每日 Pearson/Spearman，日均及 ddof=1 的 ICIR/Rank ICIR，记录 `shared_rows/days/rank_ic_delta`。稳健性按观测日分半；regime 以池等权日收益的滞后一日 rolling 样本标准差、依验证窗内分位数分层，分层重复同指标。 |
| 兼容 `model.overfitting_diagnostics` | 读取已保存的两组 fit loss，按可成对的 train/valid 损失键记录验证减训练的差，无阈值拒绝。兼容 `portfolio.backtest` 将 Validation 当作组合窗口，仍调用股票/期货 worker。 |
| 开发期 `basic_check` / 历史 `StageMeasurement` | `basic_check()` 提供训练/验证 Rank IC 日均增量和样本、退化、高增量/高回报阈值诊断，当前无同名注册 Stage。`measurement_statistics.py` 与结论逻辑仍读取历史测量的分组均值、价差与 HAC 区间等记录，当前注册表没有该测量 producer。 |

注册诊断通常返回 `StageReport` 内容及结构化证据。默认 `split='validation'`；可选测试诊断需同轮同假设的训练与评估及固定覆盖门槛，输出标明 `sample_purpose='assessment_only'`。边际贡献、消融及参数敏感性仅 Validation。缺失结果保留 gaps 或 null，`complete / partial / insufficient` 等状态由契约与计算决定。当前没有常规产出的 AUC、分类准确率、净 alpha/t-stat 统一评分，也没有 Project/RD-Agent 跨系统指标汇总。[诊断样本契约](../backend/app/research_v2/stages/factor_diagnostics.py#L30) · [因子诊断公式](../backend/app/research_v2/stages/factor_diagnostic_worker.py#L72) · [预测诊断契约](../backend/app/research_v2/stages/experiment_checks.py#L25) · [增量、HAC 与暴露公式](../backend/app/research_v2/stages/experiment_check_worker.py#L25) · [逐日 Rank IC](../backend/app/integrations/qlib/daily_rank_ic.py#L9) · [兼容评估 worker](../backend/app/research_v2/analysis_worker.py#L70) · [历史测量契约](../backend/app/research_v2/measurement_statistics.py#L17)

### 8.4 Agent 指标、样本使用和独立入口

- **Agent 指标。** 可读 turn/execution 的起止、状态、工具调用事件、部分 provider token usage、领域 LLM latency 与进度。实现没有面向研究的 task-success rate、候选接受率、模型调用总成本、总 token 或总训练次数的存储字段，也没有跨运行的固定 judge。可从日志重建部分统计，成功/失败事件只反映应用执行状态。 Hypothesis translation 有单独测试/开发评测脚本，使用其测试用例和定义的对照校验，不是组合回测或研究闭环评分。[模型活动](../backend/app/research_v2/agent.py#L389) · [领域 LLM 指标](../backend/app/llm/gateway.py#L34) · [翻译评测脚本](../backend/tests/evaluate_hypothesis_translation.py#L112)
- **测试可见性。** 当前 `stage.experiment` 调常规训练的 `research_validation_only=False` 且保存验证预测。 `stage.evaluation` 用获批 Test 计算结果，Director 可读这些 artifact/evidence，据此评议、收尾或触发 Walk-forward；Runtime 记录 first/overlap，同一 Test 重复审批仍可触达。注册 `LLMReflection(isolate_holdout=True)` 的第一段评议可看 Test，第二段生成变体明确剔除回测 groups 和评议摘要，只收验证诊断及原始因子。隔离对该次领域调用有效，Director 本身的历史输入、前置报告、测试曝光和人工输入均可能让 Test 信息影响后续选择；可注入 `model.train` 兼容路径才声明保留 Test 并对开发窗口执行 `respect_holdout`。旧 LangGraph 反思默认接回测结果且两步没有相同隔离。 [注册实验](../backend/app/research_v2/stages/experiment/stage.py#L11) · [测试披露](../backend/app/research_v2/runtime.py#L408) · [反思载荷](../backend/app/modules/reflection/llm.py#L149) · [保留测试能力](../backend/app/research_v2/capabilities.py#L277) · [旧反思路由](../backend/app/modules/reflection/router.py#L8)
- **独立入口。** `QlibEvaluationBackend.execute(EvaluationInput, ExecutionContext)`、`evaluation_worker.main()` 和诊断 worker 可独立于 Agent/UI 运行。依赖合法两组的本地预测/标签 recorder 与适用行情，内部 worker 接 stdin；`run_evaluation` 额外要求 Runtime 谱系。现有共享 wrapper 提供计算级独立性，项目未提供评测命令接收任意外部预测、预先未知评测集、评分清单或跨 Agent 归一输出。[独立 wrapper](../backend/app/integrations/qlib/evaluation.py#L12) · [worker 入口](../backend/app/integrations/qlib/evaluation_worker.py#L65) · [诊断入口](../backend/app/research_v2/analysis_worker.py)

## 9. Research Decision Mechanism

| 决策层 | 决定者和约束 |
|---|---|
| 提案是否执行 | 手动审批或 `ResearchRuntime._auto_review_reason/_approve_pending`。 `Decision(version,digest,feedback,deepseek_api_key)` 为接口请求，approve/reject/edit 各有路由。自动模式遇到 `confirmation_reason`、其他在跑动作或事件回合重复方案可等待用户。版本变化拒绝过期审批。 |
| 是否接受候选因子 | 只有研究结论、评议、显式保存与提案审批。已接线的保存以核验反思和可执行因子存在为必要条件，未强制使用任何 IC/ARR、收益、显著性、相关性门槛。指标冲突由报告/反思/最终判断解释。也没有 best-so-far 实验或因子排名。 |
| 是否提出下一轮 | Director 依据已核验事实或失败信息选择。 `RegisteredReflectionInput.mode` 可指定 `assessment_only/propose_followup`，省略时由 LLM 通过 `ReflectionChoice.disposition` 判断。 `ReflectionOutput` 含 evidence_summary、hypothesis_assessment、rationale、limitations、decision、下一假设及因子。 `ASSESSMENT_ONLY` 无可交接候选，`PROPOSE_FOLLOWUP` 支持交接。 |
| 是否结束研究 | 常规为 Agent 给 `ResearchConclusion`，随后冻结和验证。异常为 Walk-forward 的确定性 stop；自动轮数上限只约束新提案。结束一个 turn 或完成一个阶段可以继续收到新的用户输入。 |
| 提案失败后的影响 | 失败/拒绝原因、可能已有的候选和输入留在研究谱系及事件，可供本会话读取；未见在库中标记候选被永久淘汰或将其自动排除在以后研究之外。旧图的 `REJECT` 是 run 失败，`ACCEPT` 到反思阶段可继续一轮，也不等于因子入库。 |

[审批与运转](../backend/app/research_v2/runtime.py#L279) · [决策 schema](../backend/app/research_v2/contracts.py#L102) · [ReflectionOutput](../backend/app/modules/reflection/contracts.py#L47) · [反思 prompt](../backend/app/modules/reflection/llm.py#L154) · [旧决策](../backend/app/orchestration/graph.py#L79)

**结构化结论。** `StageDecision` 接受 `action | conclusion | 说明`，不接受同回合同时 action 和 conclusion。 `ResearchConclusion` 的核心字段为 `outcome ∈ {supported, contradicted, mixed, inconclusive}, answer, stop_reason, evidence_refs[], limitations[]`，可按历史测量加入 `measurement_basis`。支持/矛盾/混合均需证据 refs。 `review_frozen_conclusion()` 冻结问题、已批方案和观测，通过独立模型步骤绑定准则与证据，审核文本立场，Runtime 校验证据与提交 SHA-256 和发布记录。支持识别部分显式标量门槛、AND/OR 和证据路径，并验证三态 `met/not_met/undetermined`；没有可证数值时保留未知，部分语言条件仍由模型判断。回测指标互相冲突时，结论可为 `mixed`，不存在把多个指标强行合成排序分数的通用决策器。[结论契约](../backend/app/research_v2/contracts.py#L102) · [冻结与审核](../backend/app/research_v2/conclusion_review.py#L62) · [准则判定](../backend/app/research_v2/criterion_logic.py#L43) · [发布校验](../backend/app/research_v2/runtime.py#L933)

**确定性停止规则。** 测试回测的 B Rank IC ≥0.08 且 B−A ≥0.08，或 B 累计收益 ≥50% 且 B−A ≥10 个百分点，才允许 `stage.walk_forward`。三个开发期窗均有效、至少两个满足 train ΔRank IC ≥0.02 且评分 ΔRank IC ≤0.005，系统自动生成聚合报告、写 `status='stopped'`、取消其余未完成动作。有效日和共同标的默认门槛为每窗口每期 10 日、每日至少 5 个标的，可随审批改变。普通结构化结论走 `research.concluded` 且主要落 `session.conclusion`，新的行动审批可以重新开启，自动诊断 stop 走 `session.updated` 并有 `stop_report_id`。对普通结论的复核只接受冻结证据和新结论版本。[触发门槛](../backend/app/research_v2/stages/walk_forward/stage.py#L98) · [重训和判定](../backend/app/research_v2/walk_forward.py#L15) · [停止事务](../backend/app/research_v2/runtime.py#L559) · [结论复核](../backend/app/research_v2/runtime.py#L699)

## 10. Logging & Experiment Artifacts

### 10.1 保存内容与可读方式

| 内容 | 当前的位置、格式和边界 |
|---|---|
| 用户输入与 Agent 消息 | v2 SQLite `session.brief/research_preferences`、`message`、`turn`、`agent.message`。也记录被处理的观察 turn。旧路径 `conversations.sqlite3` 的 messages/turns/agent_context 等与 research JSON 的 user_request。 |
| 研究假设和候选因子 | v2 结构化 proposal 预检输入、`StageHypothesis/StageIteration/StageReflection` artifact/evidence、Qlib dataset_config；入库另在 factor DB。 |
| LLM 请求/响应 | 领域 gateway 保存事件、模型、耗时、token 数及失败。v2 Agent 可记部分 `model_response` 元数据和 usage，收尾审阅含若干 checkpoint、schema 化输入摘要、提交及审核；最终对话与业务输出落库。没有对每次请求完整保存系统提示、prompt、原始 provider body、所有消息和完整 token 日志。旧对话可存 reasoning、工具记录、序列化上下文，`/api/runs/<id>/llm-interactions` 读取旧事件。 |
| Tools 和 Skills | v2 `agent.activity` 中记 tool name、状态、提案所需/解析出的部分引用、部分结构化错误、读取到的 skill 名。没有每个 tool 的完整输入输出或逐项 Skill 执行 trace。旧对话的 `messages.tools`、`turn_events` 及上下文额外保留部分工具详情。 |
| 实验配置 | `records.kind='proposal'` 的 digest/版本/preflight 以及 StageExperiment 元数据，原生 Recorder `dataset_config.pkl`、训练 `group_results`、label fingerprint、segments、能力版本、Qlib 版本及部分参与执行的源码 SHA-256。参数需结合冻结上游产物还原。 |
| 模型训练结果 | `model.pkl`、`group_results[][best_iteration,best_metrics]`、执行进度/训练日志。日志含部分训练信息和进度，部分完整训练曲线仅由 Qlib Recorder 保存，应用未提供跨模型统一的训练步指标和重跑计量。 |
| 预测与标签 | 每组 Recorder `pred.pkl,label.pkl`，常规注册训练另 `validation_pred.pkl,validation_label.pkl`；取决于已保存执行版本及模式。滚动训练可存 `daily_rank_ic.json`。 |
| 组合收益与指标 | 股回测的 `sig_analysis/ic.pkl` 与 `sig_analysis/ric.pkl` 和 `portfolio_analysis/` 的报告、仓位、组合风险及成交细节，另有 charts JSON、SQLite group 汇总和 evidence。期货主要为 charts 与汇总。 `StageReport` 包含各专项统计。 |
| Reflection、批准与拒绝 | `StageReflection`、`StageIteration`、`approval` records、proposal 状态与反馈、`research.concluded` 等事件、session 结论/停止与多版本审阅收据。无自动因子接纳记录。 |
| 错误、重试与运行时间 | Execution/turn 的 started/finished/状态/结构化错误，跟踪重试的 `retry_of` 和 checkpoint；日志有有限的 stdout 摘要。时间可由 timestamps 相减，领域 LLM 有 latency_ms；没有统一的研究 wall-clock 汇总、token budget 或 API 费用字段。 |

[SQLite Schema](../backend/app/research_v2/store.py#L214) · [事件适配](../backend/app/research_v2/runtime.py#L73) · [文件与来源](../backend/app/research_v2/runtime.py#L541) · [Agent 活动](../backend/app/research_v2/agent.py#L86) · [收尾审查](../backend/app/research_v2/conclusion_review.py#L112) · [LLM gateway](../backend/app/llm/gateway.py#L17) · [旧研究历史](../backend/app/services/research.py#L65) · [旧对话](../backend/app/agent/conversation.py#L17)

### 10.2 已有目录与脱敏记录

下树中 SQLite、空的旧 `research/`、三个输出子树与各类 pickle 基名均由本次只读查看确认；`<id>` 隐去真实标识。评估 recorder、训练 recorder 分层示意，`measurements/` 是本机已有历史目录。

```text
.runtime/
├── research-v2.sqlite3
├── factor_sandbox.sqlite3
├── research/
├── <服务>.stdout.log / <服务>.stderr.log
└── outputs/
    ├── charts/<run-id>/iteration-<n>.json
    ├── measurements/<run-id>/daily.json
    └── mlruns/<experiment-id>/<recorder-id>/
        ├── meta.yaml
        ├── metrics/ · params/ · tags/
        └── artifacts/
            ├── model.pkl · dataset_config.pkl
            ├── pred.pkl · label.pkl
            ├── validation_pred.pkl · validation_label.pkl
            ├── sig_analysis/ic.pkl · ric.pkl
            └── portfolio_analysis/
                ├── report_normal_1day.pkl · positions_normal_1day.pkl
                └── port_analysis_1day.pkl · indicator_analysis_1day.pkl · indicators_normal_1day*.pkl
```

历史非 demo 记录投影，数值四舍五入，字段重新排列。两组在这一轮结果相同，该例展示实际数据结构与历史指标，不作为模型优劣证据。

```json
{
  "type": "StageEvaluation",
  "quality": "verified",
  "test_exposure": "first_observation",
  "benchmark": "SH000300",
  "test_window": ["2018-10-08", "2019-04-26"],
  "groups": [
    {"group": "control", "metrics": {"days": 137, "cumulative_return": 0.22459, "annualized_return": 0.42187, "rank_ic": 0.015584, "max_drawdown": -0.113582}},
    {"group": "experiment", "metrics": {"days": 137, "cumulative_return": 0.22459, "annualized_return": 0.42187, "rank_ic": 0.015584, "max_drawdown": -0.113582}}
  ]
}
```

**留存与可复现性。** 未见按时间清理的语言模型或实算产物保留策略。SQLite 会话可归档；删除会写 tombstone，并移除自身及关联 demo 的 SQLite records/events。当前删除代码未清理对应 Recorder、charts 或已入库因子。旧服务留存依文件和进程。JSON、SQLite、Recorder 可脱离 UI 读取，模型、仓位和预测 pickle 应通过对应 Qlib 环境及可信文件路径读取。本次并未反序列化私有的模型/预测 pickle。旧对话对特定 key 形态有日志遮盖；v2 的独立 key 字段走 SecretStr/进程内字典，浏览器按账号暂存 sessionStorage。自由文本与日志本身仍可能含敏感数据，不能将日志目录当成已系统匿名化。现有历史配置支持手工重放相当部分计算，缺少冻结行情、完整依赖环境、provider 原始交互及一键重跑入口，难以期望逐比特端到端重现。[删除与归档](../backend/app/research_v2/runtime.py#L629) · [旧文本遮盖](../backend/app/agent/conversation.py#L8) · [前端 key 生命周期](../frontend/src/ResearchWorkbench.tsx#L535) · [key 与执行生命周期](../backend/app/research_v2/runtime.py#L133)

## 11. Runtime & Resource Management

| 维度 | 当前行为 |
|---|---|
| Agent 生命周期 | 创建会话或发送消息，建持久 turn 和进程内 task，每次重建 graph。单会话一次活跃 turn，并以 request ID 幂等防重复消息。阶段结束后可由未消费 observation 启动新 turn；自动策略通常等待现有执行结束。 |
| 连续多轮 | 非试用 v2 `CreateSession` 未显式传策略、且直接给 hypothesis 时默认 auto、3 轮；title 兼容路径默认 manual。显式 auto 可设 1–100 轮或 null，试用 auto 上限 5，null 归为 5。上限用于新提案的逻辑迭代号，已有提案、每轮节点数和尝试数另算，不会自动写成功结论。旧 workflow 有自己的最大轮数与 `auto_targets`。 |
| 时间与 token/cost | 有回合 timeout、每能力执行 timeout、每次调用和回合模型/工具限额；没有整个研究的 wall-clock/compute 或 token 预算。usage 与 latency 部分持久化，无统一计费/币种/成本会计。 |
| Cumulative Training Count 与耗时 | 每个 experiment 两组训练记录，Walk-forward 扩展到三个窗口的成对重训，ablation 重训一对。可用 recorder、execution timestamp 及 log 推断成功次数和延时；没有统一的完整计数或研究总 elapsed，取消／失败可能产生部分 recorder。 |
| 任务取消和子进程 | v2 `cancel_turn` 和 `cancel` 分开；排队可直接移除，执行 task 取消后由 wrapper kill 并等待。Windows 试用通过 job object 在服务退出时回收已挂入的子进程，试用多进程有实例锁。 |
| 并发与隔离 | Runtime 内 worker slot 可配，试用跨账号共享队列，只有 SQLite scoped transaction 和应用调度约束；没有集群队列或跨服务器选主。当前启动脚本用单 Uvicorn worker。研究记录按 session_id 分区，试用按账号分 DB，因子库按账号或本地实例共享，行情、Recorder 根目录、正常本地的 server key 按运行设置共享。 |
| Checkpoint 与重启 | v2 排队项可重调度，执行中的模型或评估标中断。已落库 artifacts/observations 可供新 turn 使用，符合条件可恢复 planning 或冻结 closeout 的证据/审核检查点；恢复取决于对账、证据 hash、状态和可用 key。LLM 活调用和训练内部进度不能续接。旧图用内存 checkpointer 和 JSON 快照做历史读取。 |

[回合和恢复](../backend/app/research_v2/runtime.py#L107) · [轮数策略](../backend/app/research_v2/contracts.py#L20) · [规划恢复](../backend/app/research_v2/runtime.py#L745) · [队列](../backend/app/services/compute_queue.py#L8) · [Windows Job](../backend/app/services/worker_job.py) · [账户 Runtime](../backend/app/main.py#L491) · [旧图](../backend/app/orchestration/graph.py#L21)

## 12. CLI Readiness

**入口与交互。** 当前有启动、数据导入、发布、环境检查、试用用户和测试辅助 CLI。 `backend/tests/live_registered_stages.py` 已能在隔离状态目录中用 FastAPI TestClient 跑一轮实测，需 `getpass`、本地数据并在脚本内逐项审批，面向开发验证，目标与记录格式写在脚本内。它证明不需要浏览器或前端，但仍通过 FastAPI 应用。应用侧无发布的 Research CLI。 `ResearchRuntime` 直接接收 Pydantic 请求并调用 Python 异步工作流，因此直接接入 runtime 不必启动 FastAPI 或网络监听。HTTP 客户端路径可用 snapshot 与事件轮询，SSE 是可选订阅，未发现研究 WebSocket 实现。试用 HTTP 依现有 cookie 与来源约束，进程内 Python 调用依自己的 store、目录和 key。研究 Session 是必要的数据界面，Web Session 不是计算依赖。[live harness](../backend/tests/live_registered_stages.py#L21) · [API](../backend/app/research_v2/api.py#L46) · [Python Runtime](../backend/app/research_v2/runtime.py#L91)

**可复用入口。**

| 目标 | 最贴近的现有函数或类 | 接入边界 |
|---|---|---|
| Agent Research CLI | `ResearchRuntime(SessionStore, FactorLibrary, ...)` 的 `create_session, send, approve, retry, cancel, close` 与 `SessionStore.snapshot` | 用同一事件循环承载后台任务，创建/恢复后读 snapshot/event，按需完成审批。 `run_agent` 是单 turn 的导出，可用于注入或单测。只调 `run_agent` 无完整多轮治理。 |
| HTTP headless 客户端 | `router_for` 对应的 `POST /api/research/sessions`、messages、proposal approve/reject/edit、executions 与 GET snapshot | 保留现有审批和校验。API 公共路由读待批 proposal，创建 proposal 通常由 Agent 或重试生成，当前没有开放通用“直接提交任意 Stage 执行”端点。 |
| Benchmark Runner | `preparation_preflight` 对冻结设定的约定、`QlibExperimentBackend.execute`、`ExperimentInput` 与 `train_worker.main` | 对照、候选、模型和窗口能明确注入，支持统一 A/B，需由调用方组织数据指纹、输出隔离、运行预算与试验矩阵。用 Runtime 策略可比较 Agent 轨迹，用 worker 直跑可评测固定规格。 |
| Independent Evaluator | `QlibEvaluationBackend.execute`、`EvaluationInput`、`evaluation_worker.main`，以及 `analysis_worker.analyze/measure`、`experiment_check_worker.hac_test` | 包含已经使用的指标与 Recorder 合约；需提供合法预测、标签与行情。使用聚合结果或用户自备预测都要先满足其输入契约。 `LLMReflection` 与 `report.generate_report` 属可选解读。 |

[研究接口](../backend/app/research_v2/api.py#L56) · [审批](../backend/app/research_v2/runtime.py#L368) · [快照](../backend/app/research_v2/store.py#L292) · [实验接线](../backend/app/research_v2/stages/experiment/stage.py#L27) · [评估接线](../backend/app/research_v2/stages/evaluation/stage.py#L23)

**可订阅的阶段和结果。** `GET /api/research/sessions/<id>/events?after=…` 和 `/stream?after=…` 支持持久游标，SSE 支持 `Last-Event-ID`、heartbeat 和删除通知；有按 execution 的 events 路由。主要事件包括 `session.created/updated`、`agent.started/activity/message/completed/failed/checkpoint_resumed`、`proposal.created/updated/approved/rejected/review_requested/superseded`、`node.created`、`execution.started/progress/log/completed/failed/canceled`、`artifact.committed`、`research.concluded/reopened`。阶段信息由 node capability、related IDs 与 snapshot 合并。开始可取 `session.created` 加首用户 turn，标准成功结论取 `research.concluded`，特殊停止看 `session.updated(status='stopped')`。等待、失败、取消或达到迭代上限没有通用同名研究结束事件。旧 flow 事件另有 `RUN_STARTED/RUN_COMPLETED/RUN_FAILED` 等。[SSE 与游标](../backend/app/research_v2/api.py#L195) · [事件表](../backend/app/research_v2/store.py#L174) · [执行终态](../backend/app/research_v2/runtime.py#L408) · [旧开始事件](../backend/app/services/research.py#L88)

最终可通过 snapshot 的 `session.conclusion` 和结论版本、`stop_report_id` 或对应事件取得研究决策。获得候选需沿 DAG 读取已完成的 `StageHypothesis.factor_specifications`，`StageReflection.next_factor_specifications` 是尚待验证的后续方案。显式保存可取得因子库 ID，公共 API 也可以读取 factor JSON。当前没有唯一 `winning_factor`、统一最终因子文件或单一结束返回对象。审批输入与版本、人工澄清、候选入库是调用方需处理的外部交互；浏览器组件负责收集和呈现。[结论写入](../backend/app/research_v2/runtime.py#L933) · [因子保存](../backend/app/research_v2/stages/factors.py#L6) · [阶段产物接口](../backend/app/research_v2/api.py#L171)

## 13. Benchmark & Reproducibility Readiness

Status 评估面向当前可运行的源码接口，以及作为固定实验协议的能力。历史记录和 fixture 仅证明各自覆盖点。本审计没有连接 RD-Agent 或改动评估协议。

| Capability | Status | Implementation | Limitation |
|---|---|---|---|
| Fixed Dataset | PARTIAL | 安装脚本固定 ZIP SHA-256；本地目录可配置；部分研究能力存 dataset fingerprint。 | 常规 Stage 只读可变数据根，缺整市场快照、全量内容寻址和统一 ID；本机审计进程无可用行情池。 |
| Configurable Data Split | IMPLEMENTED | `PreparationSettings` 与准备阶段设置合并及排序、覆盖校验。 | 仅单组日期区间的标准配置，专项 rolling 有单独规则。 |
| Fixed Factor Library | IMPLEMENTED | 内置 20 项、`baseline_factor_ids`、每轮冻结完整 baseline 定义。 | 只保证该配置下的集合，可配置变更；无跨项目因子 ID/同义去重规范。 |
| Fixed Model Parameters | IMPLEMENTED | 两组用同一获批 settings、worker 冻结模型配置和 Recorder。 | 部分第三方默认继承依赖环境，主链未冻结全部软件版本，模型选择可受 Agent 影响。 |
| Random Seed | PARTIAL | LightGBM、XGBoost、MLP 固定 42。 | 无公开 seed 参数、全栈种子清单或运行间完全确定性验证。 |
| Independent Research Runs | IMPLEMENTED | session ID、独立 SQLite 记录、分 recorder 以及可配置的状态/输出根。 | 默认同进程使用共享行情、账号库、队列和 Recorder 根；硬隔离需显式配置。 |
| Research Time Budget | NOT IMPLEMENTED | 单回合/单能力 timeout，另有逻辑轮数上限。 | 无 session wall-clock budget 或跨阶段运行上限。 |
| Token Budget | NOT IMPLEMENTED | 每次响应 token 上限、回合工具/模型次数和部分 usage。 | 无跨调用累计与达预算停止。 |
| Experiment Registry | IMPLEMENTED | `SessionStore.experiment_register`、每个 session 的 DAG/执行/SQLite 与 Qlib Recorder。 | 首页以研究会话为注册视图，缺按标准实验 ID 跨会话聚合的 benchmark registry。 |
| Best-so-far Tracking | NOT IMPLEMENTED | 轮次摘要与模型内部最佳 iteration。 | 无历史最优实验、标准 Pareto/评分或回滚自动管理。 |
| Factor Export | PARTIAL | artifact JSON、FactorLibrary API/SQLite、显式保存。 | 无专用导出包、CLI、版本化因子清单和迁移契约。 |
| Independent Evaluation | PARTIAL | 可直接调用 Qlib backend/worker 和信号诊断函数。 | 缺从统一输入独立运行的 benchmark/evaluator 用户入口与可移植结果包。 |
| Holdout Evaluation | PARTIAL | 真 Test 切分与标签 purge、曝光披露；兼容 registry 有验证集模式及保留窗。 | 主线可反复查看 Test 并以它触发评议，未提供隐藏的一次性盲测，也无完全隔离的 tuning freeze。 |
| Ablation Configuration | IMPLEMENTED | `stage.ablation` 冻结原训练配置，指定一个新增 factor ID，配对重训 Validation。 | 仅删单因子，当前无批量自动矩阵、顺序归因或自动多重检验。 |
| Experiment Reproduction | PARTIAL | 冻结输入、谱系、配置、库快照、部分 provenance、标签与模型文件、重试记录。 | 缺完整数据和环境快照、全量 LLM 交互与确定性复现命令，历史精确重跑未验证。 |

[数据与验证](../backend/app/research_v2/capabilities.py#L56) · [固定设置](../backend/app/modules/preparation/contracts.py#L11) · [产物提交](../backend/app/research_v2/runtime.py#L541) · [实验注册](../backend/app/research_v2/store.py#L249) · [消融](../backend/app/research_v2/stages/ablation/stage.py)

## 14. Final Summary

### A. Existing Capabilities

- 可复用的完整组件包括异步研究 Runtime、阶段注册器与 Pydantic 合约、证据 DAG、SQLite 与事件流、A/B 对照快照、Qlib 训练和股票组合模拟、期货收益模拟、独立预测诊断及单因子消融。
- 冻结输入、阶段血缘、文件校验和、独立 Recorder、研究结论审阅和会话观察恢复可支持下游研究 Runner 和分析。

### B. Missing Capabilities

- 公开且可非交互执行整项研究的 CLI、明确单一的完成结果、研究级时间/token/成本预算、跨运行统一实验 manifest、策略级可配置组合协议和外部预测评估公用接口。
- 自动接纳/拒绝与最优因子跟踪、可移植因子导出、严格盲测、固定数据/环境全量冻结与可重放决策轨迹。

### C. Architectural Coupling

- 顶层接入虽与 React 解耦，但研究启动、人工确认、观察 loop 与收尾都需要同一套 SessionStore/Runtime 语义，`run_agent` 单独运行只提供一个 turn。
- Stage 依赖审批 digest、上游 artifact IDs、市场/日期冻结设置及进程全局路径。Qlib 模型与独立评估仍依赖本地 Recorder、pickle 和匹配行情。注册 Stage 名称与前端 stage JSON 是明确的 UI 契约。
- 当前报告/反思和 Director 使用评估结果。严格单次盲测需要可独立于 Director 的数据访问与评估生命周期。

### D. Potential Entry Points

- **CLI 编排**用 `ResearchRuntime.create_session/send/approve`、`SessionStore.snapshot` 与 `Records.events`。
- **Benchmark Runner**用 `QlibExperimentBackend.execute` 接 `ExperimentInput`，保留 `StagePreparation` 快照校验、训练成对规则和输出隔离。
- **Independent Evaluator**用 `QlibEvaluationBackend.execute` 或内部 `evaluation_worker.main`，按研究目的结合 `analysis_worker.measure`、注册诊断及 `walk_forward.score`。

### E. Technical Risks

- 同一 Test 在重复研究中可能曝光。记录重叠窗口提高可追溯性，无法提供真正盲测。选择能力或选择市场数据时还需明确注册主路径和验证集兼容路径的实际差异。
- 股票池存在完整未来窗口选择、成分权重快照回填、个别特征 point-in-time 不明等风险。静态样本、短区间、五日标签重叠和选择性检查会影响外推。
- 股票 ARR/IR 的 238 年化与期货的 252、原生 Qlib 风险表与应用 JSON 有口径差异。忽略成本字段、把累计曲线差当复利超额或把期货近似组合当实盘结果，会产生比较偏差。
- Qlib 后端用共享行情/输出根。已落库的审批和部分文件不能保障运行环境、数据或 LLM 输出完整重现，失败或取消时可能留下 Recorder。
- 缺预算和统一停止语义让无人工批跑容易以 idle、blocked、pending review 或有证据无结论等状态停住。若只看 UI “已结束”或最后一条聊天消息，难以区分成功收尾与系统停止。

### F. Uncertainties

- 现有服务进程的环境变量、外置行情的实际内容/供应、生产凭据和授权、实际研究窗口的覆盖及 Qlib 数据质量均未通过本次审计确认。当前审计进程的默认根没有行情，历史 Test250 使用哪一份完整行情版本也未还原。
- 未以真实 API 访问检验 DeepSeek tool calling、provider 兼容、失败恢复或 token/cost 完整性。
- 未重跑训练、组合回测、Walk-forward、消融或多进程并发压力场景。现有历史文件、测试实现、契约和轻量计算能够定位路径和判定条件，不能验证所有运行时边界、全量确定性或跨 Agent benchmark 的可比性。
- Python 轻量核验发现 17 个现行 Stage、11 个兼容能力；合成共同样本得到 A Rank IC=1、B=−1、差值−2，两尾日输出 `label_boundary_purged`。该结果只核对指标与切分函数，不依赖任何本地行情或 LLM。
