# AutoQuant 与 R&D-Factor 自主基准对齐

> 历史报告。报告状态以文内日期为准。当前入口及各阶段结果见 [Benchmark 汇总](FACTOR_RESEARCH_BENCHMARK_V2.md)。

2026-12-02（Asia/Shanghai）

正式启动入口已通过 **OFFLINE VERIFIED**，可配置 Key 做短预算真实 Smoke Test。**REAL DATA VERIFIED** 仍指固定社区数据上的静态 B0–B4。正式自主实验、远端响应模型、实际费用和独立 Holdout 的成绩保持 PENDING。本次未调用付费模型，未启动六小时实验。 [启动验收收据](../.runtime/rd-agent-final-alignment/offline_execution_verified.json)

## R&D-Factor 的原生入口与研究输入

固定 Microsoft RD-Agent v0.7.0，提交 `4ccd7fcdf65d1041fc356f277cc2610762724bc8`。CLI 的 `fin_factor` 进入 `factor.main`，默认无恢复路径，按 `FactorBasePropSetting` 创建 `FactorRDLoop`。配置接入 `QlibFactorScenario`、`QlibFactorHypothesisGen`、`QlibFactorHypothesis2Experiment`、`QlibFactorCoSTEER`、`QlibFactorRunner` 和因子反馈生成器。论文中的 R&D-Agent(Q) 同时优化模型。这里使用固定 LightGBM 的 R&D-Factor。 [固定源码](https://github.com/microsoft/RD-Agent/tree/4ccd7fcdf65d1041fc356f277cc2610762724bc8) · [论文](https://arxiv.org/html/2505.15155)

| 原生阶段 | 固定源码行为 |
| --- | --- |
| 初始化 | 场景加载因子任务说明和公开数据描述。新建空 `Trace.hist`。初始假设尚未生成。 |
| 假设 | `QlibFactorHypothesisGen.prepare_context` 首轮提供无历史的标记、假设格式、任务约束及先从简易因子探索的原生建议。后续读取完整轨迹和最近一轮反馈，保留失败记录。 |
| 方案 | `QlibFactorHypothesis2Experiment` 根据假设、场景、历史任务和输出格式生成任务。原生 Prompt 要求每次 1–5 个，转换器遍历 JSON 中所有因子键，未硬性截断。按既有因子名排重。 |
| 初始因子 | 转换器将无新增因子的基准实验放在 `based_experiments` 首位。Runner 首次使用 `conf_baseline.yaml`，其中 `FilterCol` 选择 Alpha20。后续 `conf_combined_factors.yaml` 显式拼接相同 20 个公式和生成矩阵。 |
| 实现与计算 | CoSTEER 按任务生成和调试 Python。原版 `FactorFBWorkspace.execute` 用宿主机子进程执行，正式适配接入隔离沙箱。Runner 只收集通过实现反馈的可运行因子，进行相关去重和矩阵拼接，再调用 Qlib。 |
| 反馈 | 成功候选向反馈生成器提交真实结果，模型输出 `Replace Best Result` 决策。可跳过的失败亦进入轨迹。模型反馈拒绝和技术失败的计数口径不同。 |
| SOTA | `Trace.get_sota_hypothesis_and_experiment` 从近到远取最近一次正向决策。Runner 的实际生成矩阵已历经筛选，冻结需以该实验真实用到的矩阵列和对应实现为准。 |
| 循环与截止 | `LoopBase` 负责投递、执行、序列化每步检查点以及步骤边界的截止检查。正式适配在构造运行时前启动计时，禁止 API 失败加时，外部监督负责处理中断和运行中容器。 |

关键实现见 [入口](https://github.com/microsoft/RD-Agent/blob/4ccd7fcdf65d1041fc356f277cc2610762724bc8/rdagent/app/qlib_rd_loop/factor.py) · [构建与反馈](https://github.com/microsoft/RD-Agent/blob/4ccd7fcdf65d1041fc356f277cc2610762724bc8/rdagent/components/workflow/rd_loop.py) · [假设和转换](https://github.com/microsoft/RD-Agent/blob/4ccd7fcdf65d1041fc356f277cc2610762724bc8/rdagent/scenarios/qlib/proposal/factor_proposal.py) · [Runner](https://github.com/microsoft/RD-Agent/blob/4ccd7fcdf65d1041fc356f277cc2610762724bc8/rdagent/scenarios/qlib/developer/factor_runner.py) · [轨迹和 SOTA](https://github.com/microsoft/RD-Agent/blob/4ccd7fcdf65d1041fc356f277cc2610762724bc8/rdagent/core/proposal.py)

## AutoQuant 的自主研究与因子库

无 `--hypothesis` 的 `benchmark --profile rd_agent_factor` 默认打印计划。明确执行后，初始 Session 仅收到通用研究目标、冻结的市场和评价背景、初始因子库、字段、预算和空研究历史。Director 仍负责决定假设及后续阶段，继续使用现有 ResearchRuntime、Skills、诊断、对照和 Reflection。`research` 继续要求用户提供具体问题。

每个 Session 单独给出结论。自主入口在接受、拒绝或可恢复的任务中止后继续创建 Session，继承累计因子库和本次运行的研究历史。历史记录包含已研究的假设、候选决定、诊断和失败原因，也通过分页工具供 Director 查阅。独立运行使用不同 SQLite、日志、工作目录和因子库。同一技术错误连续出现三次会结束运行并保留已落盘记录。

对照锁定初始 Alpha20 加此前接受的候选。AutoQuant 以候选批次整体检验，要求 Native IC 非负且严格高于冻结对照。最高的预算内已接受实验 Native IC 决定最终因子库，同分保留较早记录。拒绝与技术失败分别保留。每批最多五个候选，继承现有 Qlib 表达式检查及过去窗口约束。明确标的切换操作在自主研究中禁用。RD-Agent 搜索空间包含 Python，1–5 项保留原生 Prompt 约束。 [研究运行器](../backend/app/cli/runner.py) · [冻结授权](../backend/app/cli/policy.py) · [选择规则](../backend/app/cli/result.py)

## 数据、预算与 Holdout

原始固定 Release `2026-12-01`，完整指纹 `b90bb52b2c5d9ab2eec1d47b21f91096c52f3968ead2e02baf5f6de6275468cb`，CSI300 评价范围指纹 `8a56dc5f1c1543ac782ee9d777439f78b895416eee1d28567d49918d252697b1`。保留已审计的 `qlib_native_compatible`。研究视图保留从 2007-10-08 开始的预热数据，截止 2020-08-04，包含两日标签尾部。实测 3,123 个交易日、27,947 个原生文件，SHA-256 为 `daa82732be10ef51ab0d970bc0b802a535e7888323637f9df424be1edec5c3bc`。派生时重定位二进制日历偏移、裁剪成员日期，保留范围内原始观测值。七个物理字段中的 `change` 供交易所使用，候选字段为 OHLC、volume、factor。 [之前的真实数据报告](./RD_AGENT_BENCHMARK_READINESS.md) · [研究视图清单](../.runtime/rd-agent-final-alignment/research-stock/qlib_cn/dataset_manifest.json)

AutoQuant 容器仅挂载应用、协议、研究视图和本次运行的输出目录。RD-Agent 可信 Qlib 容器仅挂载同一研究视图和本次工作目录，给生成 Python 的沙箱仅提供六字段 HDF、候选源码和独立临时输出。候选容器关闭网络、有只读根文件系统、无宿主凭据或 Docker socket。输出从隔离的解析容器规范为唯一键数值矩阵。完整快照和独立评价记录没有挂载给研究容器。

RD-Agent 的 WSL 投影从受限视图重算出 1,945,459 行正式输入和 46,020 行调试输入。独立程序逐值核验另一份投影的 11,948,874 个观测，并用样本键、字段顺序、类型及全部数值确认两份投影一致。 [WSL 投影清单](../.runtime/rd-agent-final-alignment/factor-input/projection.json) · [跨路径逐值核验](../.runtime/rd-agent-final-alignment/projection-equivalence.json)

启动时从固定归档复算来源文件指纹，直接复算容器将挂载的研究视图及两份 HDF 的文件指纹，并核对已审计的 CSI300 评价范围和两个实际镜像 ID。Windows 和 WSL 的复算结果一致。 [WSL 预检](../.runtime/rd-agent-final-alignment/preflight-verified.json) · [Windows 指纹复核](../.runtime/rd-agent-final-alignment/preflight-windows-fingerprints.json)

预算从数据与配置预检结束、研究运行时初始化之前开始。调试、模型等待、嵌入、训练、排队和重试都计时。截止后停止启动新工作并先发送中断信号，短暂等待落盘，再回收运行标识对应的容器和进程组。只有截止前提交的结果可入选。运行预设四个相同 CPU 核心，LightGBM 20 线程，Qlib 单加载进程，方法顺序运行。AutoQuant 5 GiB 单容器，RD-Agent 由 1 GiB 宿主协调与 4 GiB 单工作容器构成，二者内存分配与启动开销不同。宿主探针实测 `taskset`、cgroup 内存上限和禁用 swap 已生效。 [宿主资源收据](../.runtime/rd-agent-final-alignment/rd-host-cgroup-smoke.json) · 预算监督（已归档入口） · 隔离入口（已归档入口） · 正式计划（已归档入口）

预注册独立窗口为 2023–2024，回放由独立进程读取已冻结因子实现和完整数据，输出位于研究运行树之外。原研究矩阵不能用于未来 Holdout。AutoQuant 重新执行表达式，RD-Agent 把同一 Python 实现重新放进无网络沙箱并切换到独立的完整时间投影。Holdout 命令另做该窗口的 strict 审计。生成 Python 的时点正确性仍需对冻结因子做前缀不变性复核。 隔离回放（已归档入口）

真实数据的只读 Holdout 预检确认 2023-01-03 至 2024-12-31 有 484 个交易日，标签尾部为 2025-01-02、2025-01-03，两日各有 315／316 个期末标的的收盘价。Strict 仍阻断该窗口，412 条有收盘价的交易所记录缺少 `$change`，均为对应 `all.txt` 上市区间首日。原来的 2017–2020 兼容例外不覆盖此范围，保留全部原始数据和警告。未计算 Holdout 分数。 [独立窗口只读审计](../.runtime/rd-agent-final-alignment/holdout-strict-readiness.json)

## Native、Common 与导出

Native 结果描述研究端实际使用的反馈。RD-Agent 的初次和后续模板处理器不同，后续还应用 0.99 相关去重、合并行缺失筛选和原生 Replace Best Result。AutoQuant 通过冻结的 A/B 对照与原生 Recorder 指标作决定。双方只在结果冻结后，通过同一个 Qlib 0.9.7、LightGBM 4.7.0、CSI300、Alpha20 加新增列的 Common 流程训练和评价。统一样本按日期和标的键对齐，保留标签及缺失特征，组合指标为净超额收益，按 238 日及 `sum` 口径计算。Controlled Feedback 暂未实现。替换 RD-Agent Runner 的合并、缺失和反馈路径会同时改变研究输入与原生选择行为，因此本轮衡量完整系统的差异。

独立导出目录保存 `best_factor_library.json`、`generated_factors.csv` 和 `factor_metadata.json`。AutoQuant 保留具体表达式、字段和实验来源。RD-Agent 导出预算内最后提交的正向 SOTA、实际矩阵、相应 Python 实现及文件指纹。Alpha20 保留为基线定义，生成矩阵禁止同名。无已接受新增因子时按 Alpha20 单独评价。Common 比较以 ARR 为主指标，IC、Rank IC、IR、MDD、ICIR、Rank ICIR 和 CR 为次指标。预注册配对种子 42–46，保留每次结果、均值、样本标准差及逐种子配对差。 导出脚本（已归档入口） · 重复聚合（已归档入口）

两侧的 `progress.csv` 记录各自 Native 曲线。AutoQuant 按实际 `MODEL_FIT_STARTED` 事件统计拟合，成对实验可计两次。RD-Agent 另存 Qlib 提交和原生日志，尚未将每次实际 LightGBM 拟合与反馈轮次完整汇总。Native CSV 中没有可确认值的拟合数或累计成本留空。统一 Common 检查点曲线留待有真实冻结结果后复评。同一静态 seed 42 的分数沿用现有 Recorder，正式用 43–46 时需运行相应 seed 的 Alpha20 静态对照。

## LLM 与离线结果

统一聊天模型 `deepseek-flash`，API 根 `https://api.deepseek.com`，温度 0.2、最多 8192 输出 Token、关闭 thinking。AutoQuant Director 和结论走 Anthropic-compatible Messages，领域阶段走 Chat Completions。RD-Agent 走 LiteLLM OpenAI-compatible 传输。DeepSeek 官方列出的映射为 DeepSeek-V4.1-Flash-1017。真实响应中的版本和参数接受情况、全部传输重试和账单仍需有 Key 的小规模 Smoke Test。RD-Agent 额外使用本地 BGE。正式 WSL 环境实测两个 384 维单位向量，ONNX Runtime 1.23.2，冷启动加推理 0.892 秒，进程 RSS 增量约 227 MiB。此嵌入模型与上游默认嵌入模型不同。 [DeepSeek 官方模型表](https://api-docs.deepseek.com/quick_start/pricing/) · [WSL 本地推理收据](../.runtime/rd-agent-final-alignment/bge-wsl-smoke.json)

Headless、官方 Qlib 合成夹具和模拟 DeepSeek 回归为 59 项通过、1 项跳过。新对齐测试为 5 项通过，覆盖裁剪、独立窗口冻结、截止后导出拒绝、种子配对和失败轮次的 Native 曲线。Mock Director 在无人工假设的运行完成接受、拒绝与第三个 Session 续研，并在预算耗尽时关闭 Runtime。容器离线测试验证 AutoQuant 的受限快照只读、看不到完整快照和独立评价记录，实测 CPU set `0-3` 与 5 GiB 上限。监督器的截止和 Ctrl+C 测试均未留下带运行标识的容器。RD-Agent 的候选沙箱离线产出唯一键矩阵，确认无网络、无完整行情和 Docker socket。原生 Qlib Docker 适配器以相同 CPU set 和 4 GiB 上限读取了受限视图中的四个基准指数交易日。 [无人工假设 CLI 收据](../.runtime/rd-agent-final-alignment/autoquant-cli-plan.json) · [AutoQuant 和截止收据](../.runtime/rd-agent-final-alignment/isolation-probe/isolation.json) · [候选代码探针](../.runtime/rd-agent-final-alignment/rd-factor-sandbox-smoke/work/factor.py) · [RD-Agent 容器实测](../.runtime/rd-agent-final-alignment/rd-native-container-smoke-retry.log)

相同 SHA-256 的冻结 Python 实现已在两套不同的合成行情上由隔离容器分别重算，得到各自预期值。该测试没有使用真实 Holdout 或真实 Agent 产出的因子。 [独立重算夹具收据](../.runtime/rd-agent-final-alignment/frozen-replay-fixture/receipt.json)

静态 Common Alpha20、Alpha158、Alpha360 的净超额 ARR 分别为 4.7159%、10.8695% 和 6.3863%。本轮复用原 Recorder。正式结果保持 PENDING。 [静态基准](../runs/rd-agent-static-2026-12-01/summary.json)

## 实验入口

以下命令从 WSL Ubuntu-FOC 的仓库根执行。默认计划不启动模型。

```bash
python3 scripts/formal_factor_benchmark.py preflight
python3 scripts/formal_factor_benchmark.py autoquant --run-name aq-42 --seed 42 --budget-hours 6
bash scripts/rd_agent_benchmark_wsl.sh rd-42 --plan 42 6
```

真实小规模 Smoke Test 使用独立运行名及短预算，并显式附加 `--execute`。在各自的进程环境配置相同账户的 `DEEPSEEK_API_KEY` 和 `LITELLM_CHAT_OPENAI_API_KEY`。五组正式实验沿用入口和冻结的种子，每次更换运行名。导出与 Common 评价均在研究结束后运行。Windows 可用同样参数调用下列入口，添加 `-Execute` 才会启动。

```powershell
./scripts/autoquant_factor_benchmark.ps1 -RunName aq-smoke-42 -Seed 42 -BudgetHours 0.1
./scripts/rd_agent_benchmark.ps1 -RunName rd-smoke-42 -Seed 42 -BudgetHours 0.1
```

```powershell
$env:PYTHONPATH = 'backend'
$env:PYTHONHASHSEED = '42'
.venv/Scripts/python.exe scripts/export_factor_benchmark.py autoquant runs/autoquant-native/aq-42/research runs/frozen/aq-42
.venv/Scripts/python.exe scripts/replay_benchmark_holdout.py runs/frozen/aq-42 runs/independent/aq-42 --seed 42
.venv/Scripts/python.exe scripts/benchmark_results.py runs/common --agent-repeats
```

RD-Agent 导出使用其独立 WSL Python 环境，`PYTHONPATH` 指向固定 RD-Agent 工作副本。Common 从 `backend` 的 AutoQuant 虚拟环境调用已验证的 `python -m app.cli evaluate --official-pipeline --profile rd_agent_common`，用 `--factor-set alpha20_plus_generated --features <CSV> --factor-metadata <JSON>`，显式提供对应模型种子、快照来源版本和 `qlib_native_compatible`。纯 Alpha20 用 `--factor-set rd_agent_alpha20`。Holdout 重算需给回放命令加 `--execute`，之后单独评价用 `--holdout`，与 Common 反馈窗口分开保存。

## 状态与消融

| 维度 | RD-Agent | AutoQuant | 状态 |
| --- | --- | --- | --- |
| Dataset | 研究视图与六字段 HDF | 同一研究视图 | OFFLINE VERIFIED |
| Initial Factors | 原生 Alpha20 | 冻结同一组表达式 | REAL DATA VERIFIED |
| Initial Research Input | 场景、模板、自带探索建议、空轨迹 | 通用目标、固定数据和环境、空历史 | IMPLEMENTED |
| Autonomous Hypothesis | 原生生成器 | 无人工假设启动并调用现有阶段 | MOCK VERIFIED，真实模型 PENDING |
| Continuous Research | 原生循环、反馈与检查点 | 跨 Session 续研 | MOCK VERIFIED，真实模型 PENDING |
| LLM | OpenAI-compatible 与本地 BGE | Messages 与 Chat Completions | REAL LLM VERIFIED 为 PENDING |
| Resource Budget | 拆分的宿主和 Docker 上限 | 单容器上限及截止监督 | 容器限额、截止和中断 OFFLINE VERIFIED |
| Native Feedback | 版本、处理器与去重沿用原生 | 原生对照与反馈 | 已披露差异 |
| Common Evaluation | 导出后使用固定 Common | 同一 evaluator 和样本规则 | 静态 REAL DATA VERIFIED |
| Factor Export | 源码、矩阵与 SOTA 检查点 | 表达式与最佳实验 | IMPLEMENTED |
| Holdout Isolation | 无网络候选容器，独立回放 | 限定数据挂载，独立回放 | 容器隔离已离线验证，正式评价受 strict 阻断 |
| Repeated Experiments | 五个预注册种子 | 同一组及配对统计 | PENDING |

Reflection、Control 和 Skills 的消融配置仍为 PENDING。现有 Stage 依赖真实 Reflection 产物，配对数据服务于原生接受门槛，Skill 还参与 Stage 绑定。没有把缺失产物或提前终止当作消融结果。

## 修改清单

- 自主入口、阶段授权、跨 Session 记忆和日志在 `backend/app/cli/{__main__,config,runner,policy,artifacts}.py` 与 `backend/app/research_v2/agent.py`。Common 新增独立窗口接线于 `backend/app/cli/official_qlib.py`。
- 启动和隔离在 `formal_factor_benchmark.py`、`benchmark_supervisor.py`、`check_benchmark_isolation.py`、`rd_agent_factor_sandbox.py`、WSL 启动脚本及两个 PowerShell 入口。配置新增 `Dockerfile.autoquant` 并冻结 `autoquant_factor.yaml` 与 `formal_plan.yaml`。
- 数据及导出在 `benchmark_research_view.py`、`prepare_rd_agent_factors.py`、`export_factor_benchmark.py`、`replay_benchmark_holdout.py` 和 `benchmark_results.py`。
- 新增 `test_benchmark_final_alignment.py`，自主测试扩展 `test_headless_cli.py`。RD-Agent 兼容补丁记录传输、截止、候选执行隔离和固定模板投递。 [RD-Agent 补丁](../benchmarks/factor_research_v2/rd-agent-overlay.patch)
