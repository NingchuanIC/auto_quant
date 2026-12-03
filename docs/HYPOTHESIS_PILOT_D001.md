# Hypothesis-to-Alpha · D001 首次真实 Pilot

> 历史报告。报告状态以文内日期为准。当前入口及各阶段结果见 [Benchmark 汇总](FACTOR_RESEARCH_BENCHMARK_V2.md)。

日期为 2026-12-02（Asia/Shanghai）。本次实验只安排 RD-Agent Guided Research 与 AutoQuant Full，按此顺序运行，各用 Seed 42 和 45 分钟研究预算。

> 计算三交易日收盘价回报，用 t 日收盘价除以前第三个交易日收盘价再减 1。只用两项有效且分母非零的价格。

两种方法均配置 DeepSeek `deepseek-flash`、Alpha20、LightGBM 和相同 CSI300 历史样本及六个公开字段。预检验证了固定研究快照 `daa82732be10ef51ab0d970bc0b802a535e7888323637f9df424be1edec5c3bc` 和两个本地容器镜像。模型名、运行时间、用量与计费状态以实际记录为准。 [就绪报告](HYPOTHESIS_BENCHMARK_READINESS.md) · [DeepSeek 计费资料](https://api-docs.deepseek.com/quick_start/pricing/)

## 最终因子提交

两个方法均选取预算内最后一个完成原生训练和评价的候选批次，按原始提案顺序提交首个实际参与该批次评价的因子。成功训练但原生研究拒绝的候选仍可提交。原生研究决定单独保存。

冻结记录封存候选的公式、代码或表达式、矩阵与指纹。独立进程使用同一提交做参考数值核验、与 Alpha20 组成 Common 处理组，并在通过前缀检查后重算 Holdout。数值容差为绝对 1e-6 和相对 2e-5，同时比较样本键与缺失掩码。提交规则的离线回归共 13 项通过。

## 执行记录

首次启动在数据与容器预检期间中断，产物包括任务清单和运行配置。两边都尚未建立各自的运行目录，DeepSeek 调用为 0。保留首次尝试，通过受监控的本地进程启动本次实际批次。两边的输入文件 SHA-256 均为 `b8d28fe166bb1dabdaaf0a9254c33cb47d259f803db71508ccf3f677070b6c3f`，实际响应的模型标识均为 `deepseek-flash`。 [首次尝试](../runs/hypothesis_benchmark/first-real-d001/task_manifest.json) · [实际批次清单](../runs/hypothesis_benchmark/first-real-d001-recovery/task_manifest.json)

| 项目 | RD-Agent Guided Research | AutoQuant Full |
| --- | --- | --- |
| 研究时段（北京时间） | 13:10:50–13:55:50 | 13:56:17–14:41:17 |
| 停止状态 | 预算耗尽 | 预算耗尽 |
| 进程实测耗时（含停止处理） | 2,711.01 秒 | 2,702.21 秒 |
| 已生成候选 | 3 | 1 |
| 训练记录 | 1 次 Qlib 训练启动，确认完成 1 次 Alpha20 拟合 | 2 次实验阶段尝试，确认开始并完成 1 次 Alpha20 拟合 |
| 已完成候选评价／已提交因子 | 0／0 | 0／0 |
| 原生研究决定 | 未确定 | 未确定 |
| DeepSeek 成功响应 | 15 | 23 |
| 输入／输出 Token | 23,981／2,493 | 363,485／8,988 |
| API 成本估值（USD） | 0.003230166 | 0.024127518 |
| 独立数值正确率 | 未测 | 未测 |
| Common IC／ARR／增量 | 未测 | 未测 |
| 候选前缀不变性及独立 Holdout | 未测 | 未测 |

费用依据记录到的全部 38 条成功响应、缓存命中与未命中 Token 和 DeepSeek 当时公布费率计算，合计约 **0.027357684 USD**。两方法均未获得可核对的实际账单。RD-Agent 的本地 LiteLLM 费率表不含 `openai/deepseek-flash`，其原生日志记录了费用计算失败。 [官方费率](https://api-docs.deepseek.com/quick_start/pricing/) · [RD-Agent 用量](../runs/hypothesis_benchmark/first-real-d001-recovery/evaluations/rd_agent/D001/seed-42/observed_api_usage.json) · [AutoQuant 用量](../runs/hypothesis_benchmark/first-real-d001-recovery/evaluations/autoquant/D001/seed-42/observed_api_usage.json)

## 候选与故障记录

| 方法 | 候选 | 提案中的定义 |
| --- | --- | --- |
| RD-Agent | `close_to_close_return_3d` | (C_t/C_{t-3}-1) |
| RD-Agent | `close_to_close_momentum_5d` | (C_t/C_{t-5}-1) |
| RD-Agent | `close_to_close_momentum_10d` | (C_t/C_{t-10}-1) |
| AutoQuant | 三日收盘价回报 | `$close / Ref($close, 3) - 1` |

RD-Agent 完成真实可行性判断、候选生成与调试因子计算，保存了三份调试 HDF。原生 Alpha20 训练于 13:46:57 留下模型和预测产物。在截止时间内没有写出候选反馈检查点，框架在退出时记录了 `LoopTerminationError: Timer timeout`。独立冻结保存了原生候选与用量，并确认提交状态为 `NO_ELIGIBLE_CANDIDATE`。 [RD-Agent 候选](../runs/hypothesis_benchmark/first-real-d001-recovery/evaluations/rd_agent/D001/seed-42/frozen/candidate_factors.json) · [预算记录](../runs/hypothesis_benchmark/first-real-d001-recovery/methods/rd_agent/D001/seed-42/supervisor.json)

AutoQuant 完成真实假设生成与准备。第一个实验在构建含候选因子的数据集后触发 Qlib 0.9.7 的 MLflow 文件锁路径错误。Qlib 从 URI 去掉前导斜杠，尝试在容器只读工作目录下建立 `/opt/autoquant/backend/benchmark`。对同一轮已启动的重试，在其可写目录预建 Recorder 实验空间，未改变样本、模型或截止时间。重试于 14:38:23 保存 Alpha20 模型，处理组在预算内没有完成。正式导出因未写出研究摘要首次失败。后续只读核验 SQLite 账本，恢复了已记录的候选、用量、失败原因和预算记录，并封存 `NO_ELIGIBLE_CANDIDATE`。运行目录保留原始证据。 [AutoQuant 候选](../runs/hypothesis_benchmark/first-real-d001-recovery/evaluations/autoquant/D001/seed-42/frozen/candidate_factors.json) · [研究错误](../runs/hypothesis_benchmark/first-real-d001-recovery/methods/autoquant/D001/seed-42/research/run.log) · [首次冻结错误](../runs/hypothesis_benchmark/first-real-d001-recovery/evaluations/autoquant/D001/seed-42/freeze.log) · [账本恢复](../runs/hypothesis_benchmark/first-real-d001-recovery/evaluations/autoquant/D001/seed-42/frozen/recovery.json)

两组独立评分器均核验了冻结清单，并记录候选数值未测。候选 Common、前缀检查和 Holdout 阶段因为没有合格提交跳过。批次保留两个技术状态、研究决定及用量原始字段，没有候选增量的观测值。 [批次汇总](../runs/hypothesis_benchmark/first-real-d001-recovery/summary.json) · [CSV](../runs/hypothesis_benchmark/first-real-d001-recovery/results.csv)

## 公共 Alpha20 对照

两种研究进程退出后，以原有 `rd_agent_common` 和 Seed 42 单独运行共享 Alpha20。对照成绩只用于记录本次实际评价基线。

| 窗口 | IC | Rank IC | ARR | IR | Recorder |
| --- | ---: | ---: | ---: | ---: | --- |
| 研究反馈 | 0.030119 | 0.033311 | 4.7159% | 0.529095 | `175724231412405066/9b307a81915c40bea345fbf3a6fce862` |
| 独立 Holdout（2023–2024） | 0.005556 | -0.002600 | -0.3876% | -0.046821 | `393936002403332354/9c4cbd68a96f4b8aa419947ccb7bd70f` |

首次启动 Alpha20 Holdout 时，PowerShell 将单参数 `--holdout` 拆成字符，CLI 返回参数错误。随后以单独的字面参数及原配置重新启动并完成。实际持仓审计覆盖 484 个交易日。412 条首日缺失记录的持仓及成交暴露均为 0。两份对照均保存了实际 Recorder、全量指标及 Seed 42 回执。 [Common 对照](../runs/hypothesis_benchmark/first-real-d001-recovery/alpha20-seed-42/result.json) · [Holdout 首次启动错误](../runs/hypothesis_benchmark/first-real-d001-recovery/alpha20-holdout-pilot.log) · [Holdout 对照](../runs/hypothesis_benchmark/first-real-d001-recovery/alpha20-holdout-seed-42/result.json) · [Holdout 暴露审计](../runs/hypothesis_benchmark/first-real-d001-recovery/alpha20-holdout-seed-42/holdout_data_impact.json)

D001 得到了两组真实研究过程、资源与错误记录，以及两个共享对照结果。两种方法的候选评估均没有观测，无法据此比较候选正确率或增量表现。
