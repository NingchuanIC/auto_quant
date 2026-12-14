# AutoQuant Headless Research CLI

Headless CLI 直接在一个 asyncio 事件循环中启动现有 ResearchRuntime。Research Director、注册 Stage、原有证据和审批检查、结论审查及 Qlib workers 均继续使用。CLI 通过 SQLite 游标读取事件。运行目录中的数据库、因子库及 Recorder 与 Web 实例分开。

## 启动与恢复

在项目根目录使用现有虚拟环境。命令从 `backend` 目录运行。凭据沿用进程环境中的 `DEEPSEEK_API_KEY` 或项目已配置的 `.env`，请勿放入 CLI 参数、研究文本或 YAML。

```powershell
Set-Location backend
& ../.venv/Scripts/python.exe -m app.cli research --hypothesis "研究成交量与短期价格反转的关系" --market csi300 --max-iterations 3 --budget-hours 1 --run-name volume_reversal
& ../.venv/Scripts/python.exe -m app.cli research --config ../research.yaml
& ../.venv/Scripts/python.exe -m app.cli research --resume runs/volume_reversal
& ../.venv/Scripts/python.exe -m app.cli evaluate --run runs/volume_reversal
& ../.venv/Scripts/python.exe -m app.cli evaluate --run runs/volume_reversal --retrain
```

`--output-dir` 指定整次运行的目录。否则使用当前目录的 `runs/<run-name>`；写入前会检查目录不存在。 `--resume` 使用原命令和目录，拒绝覆盖配置。暂停期间计入原预算。恢复校验数据、源代码、运行依赖、模型标识以及提示和 Skills 指纹。已完成或预算用尽的运行可以用 `evaluate` 复核。

下面的示例可保存为项目根目录的 `research.yaml`。普通研究的 YAML 可用 `dataset_root`、`market`、`hypothesis`、`max_iterations`、`budget_hours`、`seed`、`settings`、`portfolio`、`allowed_fields`、`allowed_stages`、`acceptance` 和 `factor_policy`。相对数据路径以 YAML 目录为基准。未显式指定切分时沿用数据集默认值。 `settings` 的值使用现有 `PreparationSettings` 字段。

```yaml
hypothesis: 研究成交量平滑是否改善反转信号
dataset_root: datasets/stock
market: csi300
max_iterations: 3
budget_hours: 1
seed: 42
factor_policy: fixed_baseline
acceptance:
  metric: Rank IC
  minimum: 0
  min_delta: 0.002
```

执行状态、因子决策及 LLM 原始结论分别落盘。运行状态对应退出码 `COMPLETED=0`、`ERROR=1`、`BLOCKED=2`、`BUDGET_EXHAUSTED=3`、`CANCELLED=130`。只有已完成且经核验的成对实验和评估可入选。默认接纳标准要求预设指标达到最低绝对值，且 B−A 严格超过增量门槛。多因子批次整体入选，一次评估不能证明各因子单独有效。缺失证据、预算和技术错误可以给出 `UNDETERMINED`，执行状态仍分别记录。已在预算内通过的批次在预算耗尽后继续保留。

## 输出与预算

每次运行的 `config.yaml` 是完整生效配置，`manifest.json` 保存环境、数据、协议、任务和预算。 `research.sqlite3` 是原始研究记录，`factor_library.sqlite3` 保存该运行的因子库增量。 `initial_factors.json`、`current_factor_library.json` 和 `best_factor_library.json` 保存对应快照。 `events.jsonl`、`run.log`、`summary.json`、`metrics.csv`、`progress.csv` 和 `report.md` 可直接阅读。 `trace.jsonl` 导出已脱敏的客户端请求文本、可见响应及工具轨迹，Agent 的普通事件查询不会加载该 trace。 `iterations/<任务>/<轮次>/` 保留阶段、候选、实验、诊断、decisions 和原始证据引用。 `outputs/mlruns/` 是 Registry、训练和评估的原生产物，`outputs/charts/` 是曲线。导出不会复制大型模型文件。

默认终端输出来自实际节点终态。 `--verbose` 增加执行日志。预算在完成输入和行情指纹核验后开始，计入 Runtime 初始化、审批、Agent、worker 和等待时间。拟合尝试从实际 A/B fit 启动点计数，包含滚动窗口和消融。达到截止时间时停止新审批、取消运行并等待子进程清理；截止后提交的评估不会进入最优选择。缓存政策为每次独立运行，重复实验没有跨运行命中。LLM 请求数为客户端可观测的逻辑调用，传输层重试无法统一计量。缺失使用量和费用用 JSON null，保留可以复核的 token 小计。

在当前机器运行生产 CLI 的实际启动结果（默认数据根缺少行情）。

```text
Execution: ERROR
Reason: 缺少 test250 日历、标的池或特征目录，请设置实际数据路径。
```

以下是本次 Mock Agent 生命周期的实际终端节选。候选分数为测试合成值。

```text
[01] HYPOTHESIS                COMPLETED  0.0s
[01] PREPARATION               COMPLETED  0.0s
[01] EXPERIMENT                COMPLETED  0.0s
[01] EVALUATION                COMPLETED  0.0s

Execution: COMPLETED
Research Result: ACCEPTED
Runtime: 0.8s · Research Tasks: 1 · Completed Experiments: 1 · Training Attempts: 2
Accepted Batches: 1 · Rejected Batches: 0
New Factors (one verified batch):
  Trailing two-day return: $close/Ref($close,2)-1
```

## RD-Agent 协议

冻结对照源为 RD-Agent **v0.7.0**，提交 `4ccd7fcdf65d1041fc356f277cc2610762724bc8`。这是选定的可审计公开版本。论文版本未给出该公开 tag 与每张实验表的逐项对应关系。 [发布源码](https://github.com/microsoft/RD-Agent/commit/4ccd7fcdf65d1041fc356f277cc2610762724bc8) · [论文附录 C/D](https://arxiv.org/html/2505.15155#A3)

| 项目 | RD-Agent v0.7.0 | AutoQuant 冻结适配 |
|---|---|---|
| 行情 | Qlib CN 日频、本地 provider、CSI300；论文还描述专有基本面输入。 | 要求装载兼容的字段优先 Qlib 目录、历史成分、日历及可用字段。启动持有实际文件的 SHA-256 和用户提供的数据版本。原始论文行情、Wind 特征与历史成分来源未复核。 |
| 日期 | Train 2008–2014，Valid 2015–2016，反馈与回测 2017-01-01 至 2020-08-01。增量模板的 handler end 为 2022-08-01。 | 使用明确的 train/valid/test 六个日期，沿用参考模板标签按日历扩展的边界惯例。封存的反馈段用于研究，论文独立比较样本仍需另行核验。 |
| 初始特征 | Table 5 的 20 个表达式。 | 单独 ID 命名空间 `rd-alpha20:` 与完整公式快照。普通研究库保留原默认。累积时保留原 Alpha20，并加入通过客观接纳规则的候选。 |
| 标签/处理器 | 一日 t+1 到 t+2 收盘收益。基线 infer RobustZScoreNorm + Fillna 和 learn DropnaLabel + CSRankNorm。增量模板 learn DropnaLabel + CSZScoreNorm，源码 runner 合并时使用自身缺失过滤。 | 两种学习处理器按是否纯初始 Alpha20 接线，采用共同日期标的的成对 AutoQuant 输入和对应的 feature inference。AutoQuant 尚未复制 RD-Agent 的 0.99 截面相似度删重、外部矩阵拼接及其行级 `dropna` 行为。 |
| LightGBM | mse、depth=8、leaves=210、lr=0.2、colsample=0.8879、subsample=0.8789、L1=205.6999、L2=580.9768、threads=20。template 未显式指定 seed、rounds/early stopping 走 LGBModel 默认。 | worker 使用上述值，显式 1000 boosting rounds / 50 early stopping。 `--seed` 固定模型 seed，默认 42。原版未明示种子，且远程 LLM 输出没有确定性保证。 |
| 组合 | Qlib TopkDropout，50/5，1 亿，SH000300，close，费用 0.0005/0.0015，最低 5，阈值 0.095。 | 固定参数实传 `evaluation_worker`；Qlib 使用前一交易步分数，交易日与实际可交易约束由同版本的 Qlib 决定。 |
| 反馈和最优 | Feedback 源码重点字段包括 IC、净超额 ARR 与 MDD，RD-Agent 自身使用 LLM 评议、缓存和循环选择。 | 原生三字段及全部八项指标落独立命名空间，并进入 CLI feedback。综合选择取同一真实实验的预设指标，保留 AutoQuant 评议；未复制 RD-Agent 的控制流或缓存。 |

[基线模板](https://github.com/microsoft/RD-Agent/blob/v0.7.0/rdagent/scenarios/qlib/experiment/factor_template/conf_baseline.yaml) · [增量模板](https://github.com/microsoft/RD-Agent/blob/v0.7.0/rdagent/scenarios/qlib/experiment/factor_template/conf_combined_factors.yaml) · [因子 runner](https://github.com/microsoft/RD-Agent/blob/v0.7.0/rdagent/scenarios/qlib/developer/factor_runner.py) · [反馈字段](https://github.com/microsoft/RD-Agent/blob/v0.7.0/rdagent/scenarios/qlib/developer/feedback.py)

### 指标口径

Benchmark Adapter 从要复核的 Recorder 取 `list_metrics()` 对应的 MLflow 数据，记录原始键、Qlib 版本、评价日期、费用和基准处理。 `IC`/Rank IC 分别是日截面 Pearson/Spearman 的均值，ICIR/Rank ICIR 除以日度样本标准差。 `ARR`/`IR`/`MDD` 采用 `1day.excess_return_with_cost` 的 Qlib 原生值，使用 `gross_return − benchmark − cost` 的算术累加风险口径。CR 用同口径 `ARR / |MDD|`，零分母或缺值输出 null。

AutoQuant 应用 ARR 是净绝对复利收益。Qlib 0.9.7 的原生风险函数按 238 日年化，论文描述用了 252 日，且论文的 IR 解释使用无风险基准、MDD 使用净值峰谷口径。固定 release 的可执行 Recorder 口径单独保存。相同环境下横向比较应使用相同原生字段并保存版本。 [原生提取脚本](https://github.com/microsoft/RD-Agent/blob/v0.7.0/rdagent/scenarios/qlib/experiment/factor_template/read_exp_res.py) · [论文指标](https://arxiv.org/html/2505.15155#A3.SS4.SSS1)

### 独立因子 Benchmark

V2 采用独立的 `python -m benchmarks.factor_research_v2` 入口。产品 CLI 继续提供显式研究、恢复、行情指纹与 Recorder 评价。[运行手册](../benchmarks/factor_research_v2/README.md)

## 外部特征和保留集

已有 Recorder 可直接复核；`--retrain` 使用冻结配置重训和评价。需要指定特定未入选的已评估实验时，传 `--experiment-id`。外部矩阵使用 `--retrain --features <features.parquet> --factor-metadata <factors.json>`。它将独立的候选矩阵相对初始因子库训练成对模型。矩阵要求无时区日期/字符串标的 `datetime/instrument` 唯一 MultiIndex、唯一数值列，允许 NaN，拒绝 Inf 和整列缺值。也支持首行带 `datetime,instrument` 及因素列的 UTF-8 CSV。元数据包含 `source` 和每列一项的 `factors` 对象。按 Qlib 自身样本索引对齐，对齐后缺值沿相同配置处理。只读取预计算数据。本机 PyArrow 26 与环境中的 NumPy 1.26 不兼容，Fixture 验证使用 CSV。

独立 Holdout 使用普通冻结模型及组合配置，设置 `protocol: independent_holdout`、开发数据的版本和 SHA-256，另设 `holdout: {stock_root, start, end, sha256}`。开发数据目录需要物理截断到反馈期之后、保留期之前，并在开发数据中为 Qlib 模拟器预留回测尾日。独立根目录覆盖训练期和最终评价期，使用同一字段及历史定义，日期早于/覆盖冻结窗口的指纹由启动验证。研究期工具只访问开发根，评价完成后用独立进程重训 Alpha20/初始库与完整最佳库，并将 Holdout 结果写到独立评价目录和 `holdout_summary.json`。独立进程不向研究 SQLite 写入评价结果。已经结束且有最佳实验的运行可手工用 `evaluate --holdout --retrain` 完成这一步。该协议与 RD-Agent release 的研究反馈协议分别记录。

## 实现文件

| 区域 | 文件 |
|---|---|
| CLI | `backend/app/cli/__init__.py`、`__main__.py`、`config.py`、`runner.py`、`policy.py`、`result.py`、`artifacts.py`、`metrics.py`、`evaluate.py` |
| Qlib 和进程 | `backend/app/integrations/qlib/run_protocol.py`、`external_features.py`、`experiment.py`、`train_worker.py`、`evaluation.py`、`evaluation_worker.py`、`feature_catalog.py`、`models/__init__.py`，以及 `backend/app/services/worker_job.py` |
| Runtime 与遥测 | `backend/app/research_v2/runtime.py`、`capabilities.py`、`agent.py`，以及 `backend/app/llm/gateway.py`、`providers/deepseek.py` |
| 配置、测试与文档 | `backend/configs/benchmark/rd_agent_factor.yaml`、`backend/requirements.txt`、`.gitignore`、`backend/tests/test_headless_cli.py`、`backend/tests/test_label_horizons.py` 和本文件 |

## 本次验证

后端全量回归 438 通过、6 跳过，前端 Vitest 68 通过。验证包含 Mock 生命周期和独立运行隔离、预算和拒批、SIGINT 的真实子进程回收、用原生 MLflow Recorder 对照 RD-Agent 指标提取、Alpha20 在本地合成行情上的数值、真实 Qlib 进程使用外部 CSV 因子及自定义组合参数，以及 Director 的文件/证据工具无法读取分离的 Holdout 结果。测试数据和 Mock 结论仅用于检查实现。

本机默认研究进程缺有效行情池及已配置的 DeepSeek key。真实研究、真实 Holdout 及完整 RD-Agent 对跑均未进行。Parquet fixture 因本地 PyArrow/NumPy 不兼容而跳过。
## 预算驱动模式

在现有 `research` 入口中传入 `--research-mode budget_driven --minutes 30 --request "<研究问题>"` 即可使用预算驱动模式。Adaptive 仍为默认模式。预算驱动模式复用冻结配置、注册阶段与因子接受阈值，并在预算允许时从已有证据启动下一轮。 [Windows Conda 启动与恢复](BUDGET_DRIVEN_RESEARCH_MODE.md)
