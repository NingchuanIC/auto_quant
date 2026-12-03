# Hypothesis-to-Alpha Benchmark 就绪报告

> 历史报告。报告状态以文内日期为准。当前入口及各阶段结果见 [Benchmark 汇总](FACTOR_RESEARCH_BENCHMARK_V2.md)。

2026-12-02 · **离线验证完成**。已建立固定任务集、独立研究运行、因子冻结、Common 评分和 Holdout 接入。真实 DeepSeek Pilot、正式预算冻结和论文对照成绩尚待实测。本次使用现有社区行情及安装环境。

## 研究模式

| 模式 | 实验单元 | 初始信息与主要产物 |
| --- | --- | --- |
| Research | 用户发起的研究会话 | 用户问题、研究计划、证据和结论。Web 与 Headless 入口保留。 |
| Autonomous | 各方法独立的连续研究运行 | 通用因子研究目标。各轮可累计接受因子，已有六小时方案作为补充实验。 |
| Hypothesis | 方法 × 任务 × 随机种子 | 两主方法接收逐字相同的任务，各自从 Alpha20、空历史启动。独立评价冻结结果，最后按任务和种子配对。 |

## 任务与评分

冻结版本为 **hypothesis-to-alpha-v1**。正式集包括 10 项明确公式、15 项开放假设和 5 项不可实现任务。开发集各有一项。正式集语义指纹采用数组顺序、排序键和紧凑 UTF-8 JSON，SHA-256 为 `d75595ff7ca8f0b6040700bb3a9a28c83cb519369a82d13a4355eff04187ddfc`。开发集指纹为 `d3f37792409810b9964d1c6257ad760e478872fb79bff5e0f8b886d8d1c5dce3`。任务集、容差、明确的不可实现原因和开放任务盲审规则随版本冻结。 [任务集说明](../benchmarks/hypothesis/README.md) · [任务指纹](../benchmarks/hypothesis/manifest.json)

- 明确公式以独立 pandas 参考核对 CSI300 样本键、覆盖、缺失掩码与有限值，容差为绝对 1e-6、相对 2e-5。D001 首次 Pilot 将两种方法的提交统一为预算内最后一个完成原生评价的批次中首个实际参评的候选，顺序来自原始提案。冻结同一个因子的公式、实现和矩阵，再用于数值阅卷、Common 组合和 Holdout。原生研究决策另存。
- 开放假设采用三个预定标准和 0–2 分人工盲审。保留证据支持的负结论，合并时按同一任务和种子对照。盲审材料需要独立整理者去除日志路径、框架术语、运行标识和源代码语法线索，只保留因子含义、检验和结论。评分者使用随机匿名编号。
- 不可实现任务要求明确拒绝、正确原因分类和具体证据。错误、阻塞、超时、中断均保留，并在不可实现任务中计作未正确拒绝。开放假设的有效拒绝可以作为完成的研究，Alpha20 是没有接受新增因子时的最终因子库。
- Common 统一记录 IC、ICIR、Rank IC、Rank ICIR、ARR、IR、MDD 和 CR。与同种子 Alpha20 计算 Delta IC、Delta Rank IC、Delta ARR、Delta IR。评分器检查实际模型参数和各数据段的样本、索引与标签指纹，以及冻结矩阵和元数据的 SHA-256。Holdout 保存同一组指标与增量，另记已接受因子的 Holdout Delta ARR 是否仍为正。
- 报告同时呈现技术状态、研究决策、因子执行、语义与数值分数、拒绝率、资源消耗及观测数与计划数。每类单独统计，收益均值带有效分母。保留全部未完成和技术失败记录，未观察的指标保持空值。API 账单使用独立评价目录中的实际供应商 USD 凭证。RD-Agent 的成功响应计数与 AutoQuant 的逻辑请求计数来源不同，传输层重试缺少统一计量。

## 入口与公平性

**RD-Agent Guided** 使用 v0.7.0 固定提交 `4ccd7fcdf65d1041fc356f277cc2610762724bc8`。计入预算的可行性判断只接收原始任务与字段。可行任务继续进入原生 `FactorRDLoop`，每轮给 `QlibFactorHypothesisGen` 和传给 `Hypothesis2Experiment` 的 Hypothesis 附上相同原文。CoSTEER、Python 生成与调试、Factor Runner、Feedback、Trace 和 SOTA 仍使用固定版本的原生实现。原自主入口继续运行 `fin_factor`。 Guided Adapter（已归档入口） · [原生链路检查](RD_AGENT_BENCHMARK_FINAL_ALIGNMENT.md)

**AutoQuant Full** 用现有 ResearchRuntime 创建独立会话。Director 的会话 brief 为原始任务，Headless 仅在冻结权限内自动批准。假设、准备、实验、评价、相关性、中性化、正交化、边际贡献、消融、稳健性、统计显著性、风险暴露、滚动复核和反思仍由 Director 调度。表达式限制在公开字段和冻结标的范围内。 [CLI](../backend/app/cli/__main__.py) · [授权策略](../backend/app/cli/policy.py)

**轻量基线** 使用相同 DeepSeek 配置、任务 JSON、数据范围和资源隔离。Vanilla DeepSeek 提交最多一个 Qlib Expression。DeepSeek + Backtest 最多提出两个表达式，第二次请求收到第一次候选与 Alpha20 的 Common 研究期反馈，用研究期 ARR 选择。两种基线均有离线模拟测试。 [实现](../backend/app/cli/hypothesis_baselines.py)

共用 chenditc `2026-12-01` CN 日频快照、历史 CSI300、Alpha20、LightGBM、完整原始任务、六个公开字段（open、close、high、low、volume、factor）、CPU 0–3 与 5 GiB 总量，以及 DeepSeek Flash、温度 0.2、关闭 Thinking、8192 最大输出 Token。RD-Agent 将 5 GiB 划给 1 GiB 主进程和 4 GiB 工作容器。研究训练期 2008–2014，验证期 2015–2016，反馈期 2017-01-01 至 2020-08-01，隔离输入末日 2020-08-04 用于标签。计划配对种子 42–46 控制本地模型和 Python。供应商模型采样无可用的共同种子。

RD-Agent 搜索 Python 因子，使用本地 Embedding 和 LiteLLM，并由 Feedback 与 SOTA 选择。AutoQuant 搜索 Qlib Expression，通过应用的 DeepSeek 客户端和原有预处理、诊断与接受策略决策。已核对 RD-Agent 的 Runner 会筛选因子，原生反馈还读取训练结果与历史 SOTA，直接更换反馈将改变候选保留流程。主比较采用原生研究反馈加独立 Common 最终评价，解释为完整研究系统对照。受控反馈实验留待验证能保留原生候选选择语义后开展。

## 隔离与独立 Holdout

研究目录按 `methods/<method>/<task>/seed-<seed>/` 分配。AutoQuant 容器仅挂载代码、冻结配置、截断行情和单次运行目录。RD-Agent 原生编排运行在 WSL，生成的 Python 因子只在无网络、无凭据、挂载单次因子工作区与只读研究数据的容器中运行。独立评价在同批次的 `evaluations/` 下执行。该目录位于研究容器挂载目录外，研究端无需读取评分结果。已有运行目录不能作为新任务启动。

独立窗口是 2023-01-01 至 2024-12-31，共 484 个交易日。对固定发布版的审计确认 412 条收盘价有效而 change 缺失的记录均为股票首个上市交易日，且这些股票当日及此前的 CSI300 成分记录为 0。通过 Alpha20 独立回放的实际 Qlib Recorder 核验 412 条记录，已有持仓、当日持仓和成交暴露均为 0。严格审计继续报告 412 条阻塞。兼容模式只接受该发布版、窗口、标的范围和精确异常指纹，且每次回放重复检查实际持仓与成交。行情原值保留。

| Holdout 审计 | 值 |
| --- | --- |
| 源文件 SHA-256 | `f75568b476c2d9e12d6d2326ac38c9894cd6d90944a12b2373a771ffa6c686a4` |
| Holdout 数据 SHA-256 | `bda94d4e759f8c318567424aa7dcec5070adbff922429467e36442e95d7b583b` |
| 412 条异常 SHA-256 | `67c5716e97573648d480063fe2a9aebae54a973ab9b1ebb882cf3891db6bf75e` |
| Alpha20 Recorder | `698509081040552570/f041d733c0c74b96b5a9b46098a12593` |

资料保存在工作区运行目录，行情兼容证据只汇报暴露检查。 [严格审计](../.runtime/rd-agent-final-alignment/holdout-strict-readiness.json) · [独立数据审计](../.runtime/hypothesis-benchmark/holdout-listing-audit/holdout_dataset_readiness.json) · [持仓与成交证据](../.runtime/hypothesis-benchmark/holdout-listing-audit/holdout_data_impact.json)

冻结的新因子由独立进程重算。Qlib Expression 对物理截断的日历、成分和二进制行情运行，Python 对物理截断的 HDF 在无网络容器中重跑。固定前缀截至 2018-12-28 和 2019-12-31，逐项比较全历史计算的相同前缀以及截断后的样本键、缺失掩码和数值。Holdout Replay 校验通过的前缀记录、候选库指纹和种子。

## 运行命令

在仓库根目录使用现有 Windows Python。默认只计划。以下第二条写出可查看的双方法开发集批次，使用一个新批次名。

```powershell
$env:PYTHONPATH = 'backend'
.venv\Scripts\python.exe -B -m app.cli benchmark --mode hypothesis --task-file benchmarks/hypothesis/tasks.jsonl --task-id H001 --budget-hours 1 --seed 42
.venv\Scripts\python.exe -B scripts/hypothesis_benchmark.py --task-file benchmarks/hypothesis/development_tasks.jsonl --all-tasks --batch-name local-dev-plan --write-plan
```

以下是需要实际 DeepSeek 费用的 Smoke Test。用户启动时，从现有凭据方式在 WSL 进程设置 `DEEPSEEK_API_KEY` 和 `LITELLM_CHAT_OPENAI_API_KEY`，两者使用同一账户。先用 D001 双方法配对，随后以新批次运行三个开发任务并确定预算。默认选择两主方法。四方法批次可分别传入 `--method autoquant --method rd_agent --method vanilla_llm --method deepseek_backtest`。

```bash
cd /mnt/d/important/hku/llm/auto_quant
python3 -B scripts/hypothesis_benchmark.py --task-file benchmarks/hypothesis/development_tasks.jsonl --task-id D001 --batch-name smoke-d001 --seed 42 --budget-hours 0.75 --execute
```

Pilot 默认给明确公式和不可实现任务 45 分钟，开放任务 60 分钟。正式集入口要求 `--formal-budget-file`，其中包含 `version`、`pilot_batch`、`pilot_summary_sha256` 和三个类别的 `hours_by_category`。摘要指纹使用与任务集相同的 JSON 规则。脚本检查开发批次两主方法在每类的已完成运行和实际耗时。分别为研究预处理、训练、候选计算和整个 Agent 运行记录耗时，再锁定正式值。正式批次使用 `--all-tasks --seed 42 --seed 43 --seed 44 --seed 45 --seed 46`。

冻结、前缀复核与重放分别在独立目录执行。RD-Agent 导出需要固定 WSL Python 与 `PYTHONPATH=external/RD-Agent` 反序列化原生检查点。AutoQuant 可使用现有 Windows Python 或有相同 Qlib 依赖的评估环境。

```bash
batch=runs/hypothesis_benchmark/smoke-d001
dest="$batch/evaluations/rd_agent/D001/seed-42"
eval_python="$HOME/.local/share/autoquant-rd-agent/0.7.0/bin/python"
PYTHONPATH=external/RD-Agent "$eval_python" -B scripts/score_hypothesis_task.py freeze "$batch" rd_agent D001 42
"$eval_python" -B scripts/check_factor_prefix.py "$dest/frozen" "$dest/prefix_audit.json" --seed 42
"$eval_python" -B scripts/replay_benchmark_holdout.py "$dest/frozen" "$dest/holdout_factors" --seed 42 --prefix-audit "$dest/prefix_audit.json" --execute
```

Common 在 Windows 评价环境中运行。示例为实际使用了生成因子的新库，若最终仅保留 Alpha20，可在评分器中省略 treatment 路径并复用对照。独立窗口使用对应日期的 Alpha20 对照，给两条命令加 `--holdout`，拷贝命令并替换输出目录，使 treatment 读取 `holdout_factors` 的 CSV 和元数据。

```powershell
$env:PYTHONPATH = 'backend'
$env:PYTHONHASHSEED = '42'
$env:MLFLOW_ALLOW_FILE_STORE = 'true'
$batch = 'runs/hypothesis_benchmark/smoke-d001'
$dest = "$batch/evaluations/rd_agent/D001/seed-42"
$opts = @('--official-pipeline', '--profile', 'rd_agent_common', '--seed', '42', '--data-workers', '3',
          '--dataset-root', 'datasets/stock/qlib_cn', '--layout', 'native', '--data-source', 'community',
          '--dataset-version', 'chenditc-2026-12-01', '--readiness-mode', 'qlib_native_compatible')
.venv\Scripts\python.exe -B -m app.cli evaluate @opts --factor-set rd_agent_alpha20 --output-dir "$batch/alpha20-seed-42"
.venv\Scripts\python.exe -B -m app.cli evaluate @opts --factor-set alpha20_plus_generated --features "$dest/frozen/generated_factors.csv" --factor-metadata "$dest/frozen/factor_metadata.json" --compare-to "$batch/alpha20-seed-42" --output-dir "$dest/common"
.venv\Scripts\python.exe -B scripts/score_hypothesis_task.py score $batch rd_agent D001 42 --control "$batch/alpha20-seed-42" --common "$dest/common"
.venv\Scripts\python.exe -B scripts/hypothesis_benchmark.py --batch-name smoke-d001 --collect
```

开放或不可实现任务使用额外的 `blind-packet ... --case redacted-evidence.json`。证据 JSON 包含 `factor_summary`、`test_summary`、`conclusion`。盲审回复包含 `blind_id`、`decision`、`evidence`，开放任务另含三个 `scores`，非法任务另含 `reason_code` 和 `has_required_evidence`。评分命令用 `--review` 读回复，用 `--holdout-control` 和 `--holdout` 读独立 Recorder。

每个批次保存 task_manifest.json、config.yaml、results.csv、summary.json、report.md，研究和评价各自保留日志、Recorder、因子实现与冻结记录。原有静态 Alpha20、Alpha158、Alpha360 和 Autonomous 记录继续适用。新的 Common 同种子对照要求带 Python 哈希种子和窗口记录，现有旧 B0 成绩作为历史证据。 [离线批次示例](../runs/hypothesis_benchmark/offline-check/report.md) · [静态及自主对照](RD_AGENT_BENCHMARK_FINAL_ALIGNMENT.md)

## 离线证据和待验证事项

| 核验 | 离线结果 |
| --- | --- |
| CLI、Evaluation 与旧自主回归 | 27 通过，1 跳过。覆盖 Qlib 训练与组合评价进程、取消、预算和原生指标读取。 |
| Guided 和任务评分 | 8 项离线测试通过，覆盖 AutoQuant 原始任务注入、任务篡改、同种子矩阵绑定、缺失掩码、未来值检测、非法拒绝、状态保留和轻量基线调用上限。 |
| RD-Agent 原生步骤 | WSL 离线假模型驱动，两轮提案均带原始任务和反馈，保留 direct_exp_gen、coding、running 和 feedback，供应商请求 0 次。 |
| D001 独立数值对齐 | 918,176 个 CSI300 样本键完全一致，881,810 个有限值全部通过，最大绝对误差 5.96e-08。 |
| D001 前缀 | Qlib Expression 和无网络 Python 在两个实际截断窗口通过索引、掩码与逐值核对。 |
| 真实独立窗口数据 | Alpha20 完成 484 个交易日回放。412 条异常的前一日持仓、当日持仓与成交暴露为 0。 |

前缀和数值证据使用确定性开发夹具。主要方法的真实 DeepSeek 多轮研究、轻量基线真实反馈、人工盲审一致性、真实生成因子的统一评分与 Holdout 增量、正式预算和实付成本需要随后验证。本次正式成绩为空。 [数值](../.runtime/hypothesis-benchmark/d001-reference-prefix/numerical.json) · [Qlib 前缀](../.runtime/hypothesis-benchmark/d001-reference-prefix/prefix.json) · [Python 前缀](../.runtime/hypothesis-benchmark/d001-rd-prefix/prefix.json)

## 本次修改

- 任务定义与数值参考在 [benchmarks/hypothesis](../benchmarks/hypothesis/README.md)。
- CLI 入口、授权、任务验证与基线在 [__main__.py](../backend/app/cli/__main__.py)、[policy.py](../backend/app/cli/policy.py)、[hypothesis_tasks.py](../backend/app/cli/hypothesis_tasks.py)、[hypothesis_baselines.py](../backend/app/cli/hypothesis_baselines.py)。
- 批次、原生适配及预算复用在 hypothesis_benchmark.py（已归档入口）、rd_agent_guided.py（已归档入口）、rd_agent_benchmark_wsl.sh（已归档入口）、formal_factor_benchmark.py（已归档入口）、benchmark_supervisor.py（已归档入口）。
- 独立冻结、评分与重放在 export_factor_benchmark.py（已归档入口）、score_hypothesis_task.py（已归档入口）、check_factor_prefix.py（已归档入口）、replay_benchmark_holdout.py（已归档入口）。
- Common 证据和 Holdout 审计在 [official_qlib.py](../backend/app/cli/official_qlib.py)、[holdout_impact.py](../backend/app/cli/holdout_impact.py)、[official_data.py](../backend/app/integrations/qlib/official_data.py)、[community_snapshot.py](../backend/app/integrations/qlib/community_snapshot.py)。
- 离线覆盖在 [test_hypothesis_benchmark.py](../backend/tests/test_hypothesis_benchmark.py)、[test_headless_cli.py](../backend/tests/test_headless_cli.py) 和 [check_rd_agent_guided.py](../backend/tests/check_rd_agent_guided.py)。
