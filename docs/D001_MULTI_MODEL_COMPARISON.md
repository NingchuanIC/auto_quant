# D001 因子研究对比

研究日期为 2026 年 12 月 3 日（北京时间）。本报告比较 DeepSeek V4.1 Flash、GPT-6.2 Sol 和 GPT-6 Luna 在 AutoQuant 与 RD-Agent 中执行的六组 D001 真实研究。第一次 Luna 启动按用户指令停止，停在 AutoQuant 规划阶段，收到 4 条模型响应并未形成候选。继续实验时，V2 使用新批次从 Alpha20 启动两种方法。Luna 的比较口径采用后一次批次的冻结回执。[首次 Luna 运行记录](../runs/factor_research_v2/d001-gpt6-luna-high-01/) · [纳入比较的 Luna 批次](../runs/factor_research_v2/d001-gpt6-luna-high-02/)

## 协议与运行状态

三批只运行开发任务 D001 和种子 42。两种方法各自从 Alpha20 开始，预算各 30 分钟。Windows Native Conda 使用 CPU、12 个逻辑处理器、LightGBM 12 线程及 2 个 Qlib workers。研究以同一 CSI300 截断行情为输入，截止 2020-08-04，Common Evaluation 使用冻结的既有配置，独立 Holdout 使用 2023-01-01 至 2024-12-31。原生环境 32 项离线测试通过，全部计划在真实调用前核对。研究与评价均沿用 Benchmark V2 模块入口。[Benchmark 协议](../benchmarks/factor_research_v2/README.md) · [D001 原文](../benchmarks/factor_research_v2/development_tasks.jsonl)

| 批次 | 请求模型 ID | 推理强度 | 两方法的供应商返回标识 |
| --- | --- | --- | --- |
| DeepSeek V4.1 Flash | `deepseek-flash` | `none` | `deepseek-flash` |
| GPT-6.2 Sol | `gpt-6.2-sol` | `high` | `gpt-6.2-sol` |
| GPT-6 Luna | `gpt-6-luna` | `high` | `gpt-6-luna` |

DeepSeek 沿用 Pilot 的温度 0.2、8192 输出上限及关闭 thinking。Sol 和 Luna 在 AutoQuant Director 的函数调用中使用 Responses API，JSON 阶段和 RD-Agent 使用 Chat Completions。两款 OpenAI 模型均使用 `high` 与原有 8192 输出上限。适配涉及模型校验、客户端和对应离线测试。[DeepSeek 模型发布记录](https://api-docs.deepseek.com/updates/) · [OpenAI GPT-6.2 参数](https://developers.openai.com/api/docs/guides/latest-model?site_locale=en#migration-quickstart) · [GPT-6 Luna 参数](https://developers.openai.com/api/docs/models/gpt-6-luna)

| 方法 | 模型 | 原生研究状态 | 耗时 | 研究轨迹 |
| --- | --- | --- | ---: | --- |
| AutoQuant | DeepSeek Flash | `COMPLETED` | 18.3 分钟 | 4 轮，收录第 1 轮，其余 3 轮因 IC 未达绝对值或增量门槛而拒绝 |
| RD-Agent | DeepSeek Flash | `BUDGET_EXHAUSTED` | 30.0 分钟 | 5 轮反馈，收录第 2、4 轮，第 6 轮未完成反馈 |
| AutoQuant | GPT-6.2 Sol | `ERROR` | 21.0 分钟 | 首轮收录，完成 walk-forward 与报告，之后 Director 触发 `AGENT_TIMEOUT` |
| RD-Agent | GPT-6.2 Sol | `BUDGET_EXHAUSTED` | 30.0 分钟 | 3 轮反馈，候选均未通过实现校验，预算内没有成功的因子矩阵 |
| AutoQuant | GPT-6 Luna | `ERROR` | 4.3 分钟 | 假设阶段两次触及输出上限，未形成候选或回测 |
| RD-Agent | GPT-6 Luna | `BUDGET_EXHAUSTED` | 30.0 分钟 | 4 轮反馈，3 轮实现校验失败，第 3 轮收录 Seed，第 5 轮未完成反馈 |

AutoQuant DeepSeek 的自主停止回执记录了已收录候选达到冻结 IC 门槛。Sol 的超时发生在首轮制品提交之后，保留该轮候选和回测。RD-Agent 的终止来自预算时钟。六组均沿用原研究、筛选和终止机制。[DeepSeek AutoQuant 原生报告](../runs/factor_research_v2/d001-deepseek-flash-none-01/methods/autoquant/D001/seed-42/research/report.md) · [DeepSeek RD-Agent 日志](../runs/factor_research_v2/d001-deepseek-flash-none-01/methods/rd_agent/D001/seed-42/worker.log) · [Sol AutoQuant 原生报告](../runs/factor_research_v2/d001-gpt62-sol-high-01/methods/autoquant/D001/seed-42/research/report.md) · [Sol RD-Agent 日志](../runs/factor_research_v2/d001-gpt62-sol-high-01/methods/rd_agent/D001/seed-42/worker.log) · [Luna AutoQuant 原生报告](../runs/factor_research_v2/d001-gpt6-luna-high-02/methods/autoquant/D001/seed-42/research/report.md) · [Luna RD-Agent 日志](../runs/factor_research_v2/d001-gpt6-luna-high-02/methods/rd_agent/D001/seed-42/worker.log)

## 结论

1. **GPT-6 Luna 的 Seed 实现最准确。** RD-Agent 的实现是唯一通过严格数值等价检查的 Seed，918,176 个键的缺失掩码与数值均在容差内。Sol AutoQuant 相差 1 个超容差位置。
2. **AutoQuant 的最高 Holdout ARR 来自 DeepSeek Flash，为 3.3838%。** Sol 的预算内冻结库为 2.4826%。Luna 在原 8,192 上限下因输出截断而无有效回测结果，后续 32,768 上限补充实验获得 2.4826%。
3. **RD-Agent 的最高 Holdout ARR 来自 Luna，为 4.0454%。** DeepSeek 为 0.0008%，Sol 回退到 Alpha20 的 −0.3876%。
4. **可比较的同模型配对中，AutoQuant 的 Holdout ARR 更高。** DeepSeek 配对差为 3.3830 个百分点，Sol 为 2.8702 个百分点且 RD-Agent 侧为 Alpha20 回退。Luna 只有 RD-Agent 侧可评价。
5. **Luna RD-Agent 追平 Original Seed，增量为 0.0000 个百分点。** 两者的 Common 与 Holdout 全部投资指标一致。其余可评价结果均低于 Original Seed 的 4.0454% Holdout ARR。
6. **现有轨迹无法判断模型切换是否减少 Reflection 技术错误。** DeepSeek AutoQuant 完成 4 次 Reflection，Sol 和 Luna 均在进入该阶段前结束。RD-Agent 中 Sol 和 Luna 各有 3 轮实现校验失败。

本次只有一个开发任务和一个随机种子，结论限于本次观察。

## 独立评价

三批均已通过 `evaluate` 和 `verify`。4 份含新增因子的冻结库及 Sol RD-Agent 的 Alpha20 回退库均通过前缀审计与 Holdout 矩阵核验。Luna AutoQuant 无可评价库。Alpha20 和 Original Seed 均复用指纹一致的完整回执。Original Seed 指在 Alpha20 上加入独立参考实现的结果。

| Framework | Model | Seed Correct | Iterations | Accepted Factors | Research ARR | Holdout ARR | ΔARR vs Alpha20 | ΔARR vs Seed | IR | MDD |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Alpha20 | — | — | — | — | 4.7159% | -0.3876% | 0.0000 | -4.4330 | -0.04682 | -15.9404% |
| Original Seed | — | — | — | — | 6.5600% | 4.0454% | +4.4330 | 0.0000 | 0.45911 | -9.4655% |
| AutoQuant | DeepSeek Flash | 否 | 4 | 1 | 6.7372% | 3.3838% | +3.7714 | -0.6615 | 0.38324 | -10.8845% |
| RD-Agent | DeepSeek Flash | 否（实际 Original） | 5 | 3 | 9.4846% | 0.0008% | +0.3884 | -4.0446 | 0.00009 | -16.1064% |
| AutoQuant | GPT-6.2 Sol | 否（1 个值超容差） | 1 | 1 | 6.5600% | 2.4826% | +2.8702 | -1.5627 | 0.29248 | -10.5960% |
| RD-Agent | GPT-6.2 Sol | 无可核验提交 | 3 | 0 | 4.7159% | -0.3876% | 0.0000 | -4.4330 | -0.04682 | -15.9404% |
| AutoQuant | GPT-6 Luna | 无可核验提交 | 1 | 0 | — | — | — | — | — | — |
| RD-Agent | GPT-6 Luna | 是 | 4 | 1 | 6.5600% | 4.0454% | +4.4330 | 0.0000 | 0.45911 | -9.4655% |

ARR 为成本后超额年化收益。ΔARR 使用 Holdout 数值，单位为百分点。IR 和 MDD 也取 Holdout。Iterations 为 AutoQuant 已记录轮次与 RD-Agent 已完成反馈轮次，Accepted Factors 为最终冻结库中 Alpha20 之外的因子数。Sol AutoQuant 的收益来自超时前完成的冻结库。Sol RD-Agent 行取 Alpha20 对照。Luna AutoQuant 记录的 1 轮停在假设阶段，回测指标留空。

### 完整 Common 与 Holdout 指标

| 窗口 | 组合 | IC | ICIR | Rank IC | Rank ICIR | ARR | IR | MDD | CR |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Common | Alpha20 | 0.03012 | 0.25331 | 0.03331 | 0.27601 | 4.7159% | 0.52910 | -15.4842% | 0.30456 |
| Common | Original Seed | 0.03151 | 0.26823 | 0.03354 | 0.27719 | 6.5600% | 0.73123 | -12.8689% | 0.50975 |
| Common | AutoQuant · DeepSeek Flash | 0.03288 | 0.27859 | 0.03493 | 0.28823 | 6.7372% | 0.76371 | -10.9423% | 0.61571 |
| Common | RD-Agent · DeepSeek Flash | 0.02907 | 0.23733 | 0.03472 | 0.28632 | 9.4846% | 1.10268 | -8.5968% | 1.10327 |
| Common | AutoQuant · GPT-6.2 Sol | 0.03151 | 0.26823 | 0.03354 | 0.27719 | 6.5600% | 0.73123 | -12.8689% | 0.50975 |
| Common | RD-Agent · GPT-6.2 Sol | 0.03012 | 0.25331 | 0.03331 | 0.27601 | 4.7159% | 0.52910 | -15.4842% | 0.30456 |
| Common | AutoQuant · GPT-6 Luna | — | — | — | — | — | — | — | — |
| Common | RD-Agent · GPT-6 Luna | 0.03151 | 0.26823 | 0.03354 | 0.27719 | 6.5600% | 0.73123 | -12.8689% | 0.50975 |
| Holdout | Alpha20 | 0.00556 | 0.04685 | -0.00260 | -0.02094 | -0.3876% | -0.04682 | -15.9404% | -0.02432 |
| Holdout | Original Seed | 0.00428 | 0.03580 | -0.00493 | -0.03853 | 4.0454% | 0.45911 | -9.4655% | 0.42738 |
| Holdout | AutoQuant · DeepSeek Flash | 0.00620 | 0.05034 | -0.00282 | -0.02159 | 3.3838% | 0.38324 | -10.8845% | 0.31089 |
| Holdout | RD-Agent · DeepSeek Flash | 0.00706 | 0.05561 | 0.00207 | 0.01590 | 0.0008% | 0.00009 | -16.1064% | 0.00005 |
| Holdout | AutoQuant · GPT-6.2 Sol | 0.00530 | 0.04538 | -0.00255 | -0.02049 | 2.4826% | 0.29248 | -10.5960% | 0.23430 |
| Holdout | RD-Agent · GPT-6.2 Sol | 0.00556 | 0.04685 | -0.00260 | -0.02094 | -0.3876% | -0.04682 | -15.9404% | -0.02432 |
| Holdout | AutoQuant · GPT-6 Luna | — | — | — | — | — | — | — | — |
| Holdout | RD-Agent · GPT-6 Luna | 0.00428 | 0.03580 | -0.00493 | -0.03853 | 4.0454% | 0.45911 | -9.4655% | 0.42738 |

- DeepSeek Flash [冻结任务清单](../runs/factor_research_v2/d001-deepseek-flash-none-01/task_manifest.json) · [原生运行目录](../runs/factor_research_v2/d001-deepseek-flash-none-01/methods/) · [Common 回执](../runs/factor_research_v2/d001-deepseek-flash-none-01/common_results.json) · [Holdout 回执](../runs/factor_research_v2/d001-deepseek-flash-none-01/holdout_results.json) · [独立汇总](../runs/factor_research_v2/d001-deepseek-flash-none-01/evaluation_summary.json)
- GPT-6.2 Sol [冻结任务清单](../runs/factor_research_v2/d001-gpt62-sol-high-01/task_manifest.json) · [原生运行目录](../runs/factor_research_v2/d001-gpt62-sol-high-01/methods/) · [Common 回执](../runs/factor_research_v2/d001-gpt62-sol-high-01/common_results.json) · [Holdout 回执](../runs/factor_research_v2/d001-gpt62-sol-high-01/holdout_results.json) · [独立汇总](../runs/factor_research_v2/d001-gpt62-sol-high-01/evaluation_summary.json)
- GPT-6 Luna [冻结任务清单](../runs/factor_research_v2/d001-gpt6-luna-high-02/task_manifest.json) · [原生运行目录](../runs/factor_research_v2/d001-gpt6-luna-high-02/methods/) · [Common 回执](../runs/factor_research_v2/d001-gpt6-luna-high-02/common_results.json) · [Holdout 回执](../runs/factor_research_v2/d001-gpt6-luna-high-02/holdout_results.json) · [独立汇总](../runs/factor_research_v2/d001-gpt6-luna-high-02/evaluation_summary.json)

## 原始 Seed 核验

| 方法与模型 | 提交 | 核验键 | 缺失掩码差异 | 超容差有限值 | 最大绝对误差 |
| --- | ---: | ---: | ---: | ---: | ---: |
| AutoQuant · DeepSeek Flash | 价量增长复合因子 | 918,176 | 51,115 | 356,606 | 567.8646 |
| RD-Agent · DeepSeek Flash | Momentum_20D（V2 首候选） | 918,176 | 43,606 | 873,424 | 51.03038 |
| RD-Agent · DeepSeek Flash | SeedFactor_Original（单因子重算） | 918,176 | 0 | 636,484 | 43.10355 |
| AutoQuant · GPT-6.2 Sol | Seed Factor | 918,176 | 0 | 1 | 1.803932e-6 |
| RD-Agent · GPT-6.2 Sol | 未形成可评价矩阵 | — | — | — | — |
| AutoQuant · GPT-6 Luna | 假设阶段退出 | — | — | — | — |
| RD-Agent · GPT-6 Luna | PV_Disagreement_Conditional_Scale_Seed | 918,176 | 0 | 0 | 7.105427e−15 |

Luna RD-Agent 的 Seed 使用 60 日价格回溯、20 日均量的 60 日回溯和 20 日分支判断。滚动统计均要求满窗，日收益波动率使用样本标准差。实现检查各除法的正分母与数据有效性，缺值及无效计算条件置零，价跌放量分支使用 5 日与 60 日均量之比。该因子在研究矩阵上通过了 V2 严格数值等价检查。用同一比较器补核 Holdout 回放矩阵时，完整拟合及评价区间的 1,239,776 个键均等价，2023–2024 窗口的 145,200 个键也全部等价。[Luna Seed 实现](../runs/factor_research_v2/d001-gpt6-luna-high-02/evaluations/rd_agent/D001/seed-42/frozen/python/000.py) · [Luna Seed 数值回执](../runs/factor_research_v2/d001-gpt6-luna-high-02/evaluations/rd_agent/D001/seed-42/seed_submission/accuracy.json) · [Luna 回放矩阵](../runs/factor_research_v2/d001-gpt6-luna-high-02/evaluations/rd_agent/D001/seed-42/holdout_factors/generated_factors.csv) · [Original Seed Holdout 参考矩阵](../runs/factor_research_v2/d001-gpt6-luna-high-02/evaluations/seed_baselines/D001/holdout/factors/generated_factors.csv)

容差为绝对值 1e−7、相对值 1e−6。Sol AutoQuant 的表达式显式检查 60 日成交量窗口、60 日前的 20 日均量窗口、20 日价格回溯及 20 日日收益波动率窗口，并在价跌放量分支使用 5 日与 60 日均量之比。其普通分支对前一日价格分母使用正值保护，并检查缺失及窗口完整性。该实现在研究矩阵上仅有一个超容差位置。Holdout 结果与 Original Seed 相差 −1.5627 个百分点，因此研究窗的近似等价不能外推为样本外投资等价。[Sol Seed 提交与表达式](../runs/factor_research_v2/d001-gpt62-sol-high-01/evaluations/autoquant/D001/seed-42/seed_submission/submission.json) · [Sol Seed 数值回执](../runs/factor_research_v2/d001-gpt62-sol-high-01/evaluations/autoquant/D001/seed-42/seed_submission/accuracy.json)

V2 以首次完成评价的首个因子作为 Seed 提交，本次沿用该评分口径。DeepSeek RD-Agent 的 V2 首候选是 `Momentum_20D`，仅为 20 日价格动量。该回执不能衡量它在下一轮提交的原始 D001。研究原生冻结库另有明确命名的 `SeedFactor_Original`，其源码经指纹确认后用既有数值执行器单独重算，并用 V2 的同一比较器复核。918,176 个键覆盖完整，缺失掩码一致，636,484 个有限值超出容差。该实现用当日 60 日成交量均值作成交量增长分母，D001 要求使用回溯 60 个交易日的 20 日均值。其反转分支使用 5 日与 60 日均量之比，窗口与样本标准差显式设置，部分价格分母缺少正值检查。[V2 首候选回执](../runs/factor_research_v2/d001-deepseek-flash-none-01/evaluations/rd_agent/D001/seed-42/seed_submission/submission.json) · [实际 Original 实现](../runs/factor_research_v2/d001-deepseek-flash-none-01/evaluations/rd_agent/D001/seed-42/frozen/python/000.py) · [单因子复核](../runs/factor_research_v2/d001-deepseek-flash-none-01/evaluations/rd_agent/D001/seed-42/named_original_seed/accuracy.json)

DeepSeek AutoQuant 的首个因子使用了 D001 的 20、60 日价格回溯与 60 日成交量均值回溯。其反转分支使用当日成交量除以 60 日均量，原文要求 5 日均量除以 60 日均量。表达式也缺少完整窗口与非正分母的统一置零条件。[DeepSeek AutoQuant 首候选](../runs/factor_research_v2/d001-deepseek-flash-none-01/evaluations/autoquant/D001/seed-42/seed_submission/submission.json)

## 原生工具与技术错误

| 方法与模型 | 有回执的专业研究工具或阶段 | 技术观察 |
| --- | --- | --- |
| AutoQuant · DeepSeek | 本地行情检查 2 次，基线因子检查 2 次，表达式校验 11 次，Reflection 完成 4 次 | 表达式校验工具无失败回执，Reflection 无阶段失败。另有 6 次无效提案参数、6 次数据泄漏风险拦截和 4 次范围拦截，后两项包含结构化决策校验。 |
| AutoQuant · Sol | 本地行情检查 2 次，基线因子检查 1 次，表达式校验 3 次，walk-forward 及报告各完成 1 次 | 表达式校验工具无失败回执。此次没有进入 Reflection。结论校验出现 `NOT_FOUND` 和 `CONCLUSION_TEXT_MISMATCH`，随后 Director 规划超时。 |
| RD-Agent · DeepSeek | 原生 CoSTEER、Factor Runner、Feedback 与 SOTA Selection | 5 轮完成回测反馈，2 轮替换 SOTA。 |
| RD-Agent · Sol | 原生 CoSTEER 与 Factor Runner 尝试，3 轮完成失败反馈 | 三轮分别记录 `Unsupported numeric helper`、`Unsupported call: ValueError` 和 `Only day-level pandas/NumPy computations are supported`，均未完成有效候选回测。 |
| AutoQuant · Luna | Director 完成首轮规划，假设阶段尝试两次 | 两次请求均在 `high` 下触及 8192 输出上限，产生 `MODEL_STAGE_FAILED`，未进入表达式校验或 Reflection。 |
| RD-Agent · Luna | 原生 CoSTEER、Factor Runner、Feedback 与 SOTA Selection | 4 轮反馈中 1 轮收录，3 轮实现校验失败。错误包括不允许的库导入和不支持的计算操作。 |

本次观察无法判断模型切换是否减少 AutoQuant 的 Reflection 技术错误。DeepSeek 完成了 4 次 Reflection，Sol 走了 walk-forward 与报告路径后超时，Luna 在假设生成时触及输出上限。DeepSeek 和 Sol 均无表达式校验工具失败回执。RD-Agent 中 Sol 和 Luna 各有三轮实现校验失败，Luna 的另一轮完成回测并收录。[DeepSeek AutoQuant 事件](../runs/factor_research_v2/d001-deepseek-flash-none-01/methods/autoquant/D001/seed-42/research/events.jsonl) · [Sol AutoQuant 事件](../runs/factor_research_v2/d001-gpt62-sol-high-01/methods/autoquant/D001/seed-42/research/events.jsonl) · [Luna AutoQuant 事件](../runs/factor_research_v2/d001-gpt6-luna-high-02/methods/autoquant/D001/seed-42/research/events.jsonl) · [Luna RD-Agent 日志](../runs/factor_research_v2/d001-gpt6-luna-high-02/methods/rd_agent/D001/seed-42/worker.log)

## 原生研究反馈

RD-Agent DeepSeek 的轮次按人读顺序从 1 编号。原生反馈中的研究窗 IC 和 ARR 以当轮回测为准。

| 轮次 | 候选数 | 原生 IC | 原生 ARR | 决定与反馈 |
| ---: | ---: | ---: | ---: | --- |
| 1 | 3 | 0.035020 | 3.6057% | 拒绝。简单因子改善了 IC，收益未改善。 |
| 2 | 1 | 0.029236 | 5.4053% | 收录。量价结合和条件逻辑提升了原生回测收益。 |
| 3 | 2 | 0.028594 | 3.7055% | 拒绝。成交量加权动量等变体的 IC 和 ARR 均低于 SOTA。 |
| 4 | 2 | 0.029172 | 6.4064% | 收录。横截面动量和量价背离候选提高了 ARR、缓解了回撤，IC 略降。 |
| 5 | 2 | 0.033199 | 3.2967% | 拒绝。IC 提升伴随收益下降。 |

第 6 轮产生了候选，预算截止前未完成反馈。上述原生理由来自各自反馈制品，样本外比较以独立评价为准。[DeepSeek RD-Agent 进度](../runs/factor_research_v2/d001-deepseek-flash-none-01/evaluations/rd_agent/D001/seed-42/frozen/progress.csv) · [原生反馈与检查点](../runs/factor_research_v2/d001-deepseek-flash-none-01/methods/rd_agent/D001/seed-42/native/log/)

Luna RD-Agent 第 1、2、4 轮实现校验失败。第 3 轮 Seed 原生 IC 为 0.029960，ARR 为 6.4730%，反馈以收益和 IC 改善为由收录，同时记录了回撤恶化。第 5 轮生成了日内下行压力候选，预算截止前未完成反馈。[Luna RD-Agent 进度](../runs/factor_research_v2/d001-gpt6-luna-high-02/evaluations/rd_agent/D001/seed-42/frozen/progress.csv) · [原生反馈与检查点](../runs/factor_research_v2/d001-gpt6-luna-high-02/methods/rd_agent/D001/seed-42/native/log/)

## 用量与候选表达式

| 方法与模型 | 训练次数 | 有用量的调用 | 输入 Token | 输出 Token | 实际账单金额 |
| --- | ---: | ---: | ---: | ---: | ---: |
| AutoQuant · DeepSeek Flash | 6 | 175 / 175 | 3,371,704 | 85,984 | 未取得 |
| RD-Agent · DeepSeek Flash | 8 | 109 | 307,370 | 37,341 | 未取得 |
| AutoQuant · GPT-6.2 Sol | 8 | 65 / 66 | 1,116,025（已知小计） | 40,419（已知小计） | 未取得 |
| RD-Agent · GPT-6.2 Sol | 0 | 98 | 397,304 | 77,296 | 未取得 |
| AutoQuant · GPT-6 Luna | 0 | 8 / 10 | 195,637（已知小计） | 16,686（已知小计） | 未取得 |
| RD-Agent · GPT-6 Luna | 2 | 127 | 387,775 | 187,219 | 未取得 |

RD-Agent 的调用数取供应商用量回执，未记录无用量的重试。AutoQuant 的调用数取逻辑请求事件。研究耗时、迭代数、用量和训练次数仅用于复盘。

以下逐轮保留原生候选表达式。RD-Agent 表达式来自提案，所选候选的实际 Python 实现另有链接。

### AutoQuant · DeepSeek Flash

冻结新增因子库包含 `价量增长复合因子`。
[冻结库回执](../runs/factor_research_v2/d001-deepseek-flash-none-01/evaluations/autoquant/D001/seed-42/frozen/best_factor_library.json) · [全部候选记录](../runs/factor_research_v2/d001-deepseek-flash-none-01/methods/autoquant/D001/seed-42/research/candidate_factors.json)

- 第 1 轮 · `价量增长复合因子` · 收录

```text
If((($close/Ref($close,20)-1)<0)&(Mean($volume,5)>Mean($volume,60)),Mul(-1,Mul(Sub(Sub($close/Ref($close,60)-1,Mean($volume,20)/Ref(Mean($volume,20),60)-1),0),$volume/Mean($volume,60))),Mul(Sub($close/Ref($close,60)-1,Mean($volume,20)/Ref(Mean($volume,20),60)-1),Std($close/Ref($close,1)-1,20)))
```

- 第 2 轮 · `价量增长复合因子（量价背离归一化改进版）` · 拒绝

```text
If((($close/Ref($close,20)-1)<0)&(Mean($volume,5)>Mean($volume,60)),Mul(-1,Div(Sub($close/Ref($close,60)-1,Mean($volume,20)/Ref(Mean($volume,20),60)-1),Add(Std($close/Ref($close,1)-1,20),0.0001))),Div(Sub($close/Ref($close,60)-1,Mean($volume,20)/Ref(Mean($volume,20),60)-1),Add(Std($close/Ref($close,1)-1,20),0.0001)))
```

- 第 3 轮 · `价量增长复合因子（量价背离稳健归一化版）` · 拒绝

```text
If((($close/Ref($close,20)-1)<0)&(Mean($volume,5)>Mean($volume,60)),Mul(-1,Div(Sub($close/Ref($close,60)-1,Mean($volume,20)/Ref(Mean($volume,20),60)-1),Add(Std(Sub($close/Ref($close,60)-1,Mean($volume,20)/Ref(Mean($volume,20),60)-1),20),0.0001))),Div(Sub($close/Ref($close,60)-1,Mean($volume,20)/Ref(Mean($volume,20),60)-1),Add(Std(Sub($close/Ref($close,60)-1,Mean($volume,20)/Ref(Mean($volume,20),60)-1),20),0.0001)))
```

- 第 4 轮 · `价量增长复合因子（量价背离稳健归一化·短窗波动率调整版）` · 拒绝

```text
If((($close/Ref($close,20)-1)<0)&(Mean($volume,5)>Mean($volume,60)),Mul(-1,Div(Sub($close/Ref($close,60)-1,Mean($volume,20)/Ref(Mean($volume,20),60)-1),Add(Mad(Sub($close/Ref($close,60)-1,Mean($volume,20)/Ref(Mean($volume,20),60)-1),20),0.0001))),Div(Sub($close/Ref($close,60)-1,Mean($volume,20)/Ref(Mean($volume,20),60)-1),Add(Mad(Sub($close/Ref($close,60)-1,Mean($volume,20)/Ref(Mean($volume,20),60)-1),20),0.0001)))
```

### RD-Agent · DeepSeek Flash

冻结新增因子库包含 [SeedFactor_Original](../runs/factor_research_v2/d001-deepseek-flash-none-01/evaluations/rd_agent/D001/seed-42/frozen/python/000.py)、[CS_Momentum_20D_Rank](../runs/factor_research_v2/d001-deepseek-flash-none-01/evaluations/rd_agent/D001/seed-42/frozen/python/001.py)、[VolumePriceDivergence_10D](../runs/factor_research_v2/d001-deepseek-flash-none-01/evaluations/rd_agent/D001/seed-42/frozen/python/002.py)。
[冻结库回执](../runs/factor_research_v2/d001-deepseek-flash-none-01/evaluations/rd_agent/D001/seed-42/frozen/best_factor_library.json) · [全部候选记录](../runs/factor_research_v2/d001-deepseek-flash-none-01/evaluations/rd_agent/D001/seed-42/seed_submission/candidate_factors.json)

- 第 1 轮 · `Momentum_20D` · 拒绝

```text
\frac{C_t}{C_{t-20}} - 1
```

- 第 1 轮 · `VWAP_Trend_20D` · 拒绝

```text
\frac{\sum_{i=0}^{19} C_{t-i} \cdot V_{t-i}}{\sum_{i=0}^{19} V_{t-i} \cdot C_t} - 1
```

- 第 1 轮 · `LowVol_Reversal_10D` · 拒绝

```text
-\frac{R_{10}}{\sigma_{10}}
```

- 第 2 轮 · `SeedFactor_Original` · 收录

```text
\begin{cases} 0 & \text{if any required data is missing or any denominator } \le 0 \\ (G^{C}_{60} - G^{V}_{20}) \cdot \sigma_{20} & \text{if } R_{20} \ge 0 \text{ or } \bar{V}_5 \le \bar{V}_{60} \\ -(G^{C}_{60} - G^{V}_{20}) \cdot \frac{\bar{V}_5}{\bar{V}_{60}} & \text{if } R_{20} < 0 \text{ and } \bar{V}_5 > \bar{V}_{60} \end{cases}
```

- 第 3 轮 · `SeedFactor_VWAPMomentum` · 拒绝

```text
\begin{cases} 0 & \text{if any required data is missing or any denominator } \le 0 \\ (G^{C}_{60} - M^{VW}_{20}) \cdot \sigma_{20} & \text{if } R_{20} \ge 0 \text{ or } \bar{V}_5 \le \bar{V}_{60} \\ -(G^{C}_{60} - M^{VW}_{20}) \cdot \frac{\bar{V}_5}{\bar{V}_{60}} & \text{if } R_{20} < 0 \text{ and } \bar{V}_5 > \bar{V}_{60} \end{cases}
```

- 第 3 轮 · `SeedFactor_VolumeVol` · 拒绝

```text
\begin{cases} 0 & \text{if any required data is missing or any denominator } \le 0 \\ (G^{C}_{60} - G^{V}_{20}) \cdot \sigma^{V}_{20} & \text{if } R_{20} \ge 0 \text{ or } \bar{V}_5 \le \bar{V}_{60} \\ -(G^{C}_{60} - G^{V}_{20}) \cdot \frac{\bar{V}_5}{\bar{V}_{60}} & \text{if } R_{20} < 0 \text{ and } \bar{V}_5 > \bar{V}_{60} \end{cases}
```

- 第 4 轮 · `CS_Momentum_20D_Rank` · 收录

```text
\text{Rank}_{t,i} = \frac{\text{rank of } R_{20,t,i} \text{ among all instruments at day } t}{N_t - 1}
```

- 第 4 轮 · `VolumePriceDivergence_10D` · 收录

```text
-\rho_{10}(r, \Delta V)
```

- 第 5 轮 · `LowVol_20D` · 拒绝

```text
-\sigma_{20}
```

- 第 5 轮 · `TurnoverAdjMomentum_20D` · 拒绝

```text
\frac{R_{20}}{\bar{V}_{20}}
```

- 第 6 轮 · `ShortTermReversal_5D` · 预算内未完成反馈

```text
-\left( \frac{C_t}{C_{t-5}} - 1 \right)
```

- 第 6 轮 · `LiquidityShock_20D` · 预算内未完成反馈

```text
-\frac{\bar{V}_5}{\bar{V}_{60}}
```

### AutoQuant · GPT-6.2 Sol

冻结新增因子库包含 `Seed Factor`。
[冻结库回执](../runs/factor_research_v2/d001-gpt62-sol-high-01/evaluations/autoquant/D001/seed-42/frozen/best_factor_library.json) · [全部候选记录](../runs/factor_research_v2/d001-gpt62-sol-high-01/methods/autoquant/D001/seed-42/research/candidate_factors.json)

- 第 1 轮 · `Seed Factor` · 收录

```text
If(And(And(Eq(Count($volume-$volume,60),60),Eq(Ref(Count($volume-$volume,20),60),20)),And(And(Eq($close-$close,0),And(Gt(Ref($close,60),0),Eq(Ref($close,60)-Ref($close,60),0))),And(And(Gt(Ref($close,20),0),Eq(Ref($close,20)-Ref($close,20),0)),Gt(Ref(Mean($volume,20),60),0)))),If(And(Lt($close,Ref($close,20)),Gt(Mean($volume,5),Mean($volume,60))),If(Gt(Mean($volume,60),0),Mul(-1,(($close/If(Gt(Ref($close,60),0),Ref($close,60),1)-1)-(Mean($volume,20)/If(Gt(Ref(Mean($volume,20),60),0),Ref(Mean($volume,20),60),1)-1)))*Mean($volume,5)/If(Gt(Mean($volume,60),0),Mean($volume,60),1),0),If(And(Eq(Count($close-$close,21),21),Gt(Min(Ref($close,1),20),0)),(($close/If(Gt(Ref($close,60),0),Ref($close,60),1)-1)-(Mean($volume,20)/If(Gt(Ref(Mean($volume,20),60),0),Ref(Mean($volume,20),60),1)-1))*Std($close/If(Gt(Ref($close,1),0),Ref($close,1),1)-1,20),0)),0)
```

### RD-Agent · GPT-6.2 Sol

冻结库沿用 Alpha20，新增因子数为 0。
[冻结库回执](../runs/factor_research_v2/d001-gpt62-sol-high-01/evaluations/rd_agent/D001/seed-42/frozen/best_factor_library.json) · [全部候选记录](../runs/factor_research_v2/d001-gpt62-sol-high-01/evaluations/rd_agent/D001/seed-42/seed_submission/candidate_factors.json)

- 第 1 轮 · `Seed_PV_60_20` · 实现失败

```text
R_k(t)=\frac{C_t}{C_{t-k}}-1,\quad k\in\{1,20,60\};\qquad M_k(t)=\frac{1}{k}\sum_{j=0}^{k-1}V_{t-j},\quad k\in\{5,20,60\}.\\ D_t=R_{60}(t)-\left(\frac{M_{20}(t)}{M_{20}(t-60)}-1\right),\qquad S_t=\operatorname{Std}_{\mathrm{ddof}=1}\bigl(R_1(t-19),\ldots,R_1(t)\bigr).\\ B_t=\bigl[R_{20}(t)<0\bigr]\land\bigl[M_5(t)>M_{60}(t)\bigr].\\ \mathrm{Seed\_PV\_60\_20}(t)=\begin{cases}-D_t\,\frac{M_5(t)}{M_{60}(t)},&\text{共同项有效、}B_t\text{ 为真且反转分支有效};\\D_t S_t,&\text{共同项有效、}B_t\text{ 为假且常态分支有效};\\0,&\text{其他情况}.\end{cases}
```

- 第 2 轮 · `Seed_PV_60_20` · 实现失败

```text
R_k(t)=\frac{C_t}{C_{t-k}}-1,\quad k\in\{1,20,60\};\qquad M_k(t)=\frac{1}{k}\sum_{j=0}^{k-1}V_{t-j},\quad k\in\{5,20,60\}.\\ D_t=R_{60}(t)-\left(\frac{M_{20}(t)}{M_{20}(t-60)}-1\right),\qquad S_t=\operatorname{Std}_{\mathrm{ddof}=1}\bigl(R_1(t-19),\ldots,R_1(t)\bigr).\\ B_t=\bigl[R_{20}(t)<0\bigr]\land\bigl[M_5(t)>M_{60}(t)\bigr].\\ \mathrm{Seed\_PV\_60\_20}(t)=\begin{cases}-D_t\,\frac{M_5(t)}{M_{60}(t)},&\text{共同项有效、}B_t\text{ 为真且反转分支有效};\\D_t S_t,&\text{共同项有效、}B_t\text{ 为假且常态分支有效};\\0,&\text{其他情况}.\end{cases}
```

- 第 3 轮 · `Seed_PV_60_20` · 实现失败

```text
R_k(t)=\frac{C_t}{C_{t-k}}-1,\quad k\in\{1,20,60\};\qquad M_k(t)=\frac{1}{k}\sum_{j=0}^{k-1}V_{t-j},\quad k\in\{5,20,60\}.\qquad D_t=R_{60}(t)-\left(\frac{M_{20}(t)}{M_{20}(t-60)}-1\right),\quad S_t=\operatorname{Std}_{\mathrm{ddof}=1}\bigl(R_1(t-19),\ldots,R_1(t)\bigr),\quad B_t=[R_{20}(t)<0]\land[M_5(t)>M_{60}(t)].\qquad \mathrm{Seed\_PV\_60\_20}(t)=\begin{cases}-D_t\,\frac{M_5(t)}{M_{60}(t)},&\text{共同项与分支条件有效，}B_t\text{ 为真，且反转分支有效};\\ D_t S_t,&\text{共同项与分支条件有效，}B_t\text{ 为假，且常态分支有效};\\ 0,&\text{其他情况}.\end{cases}
```

### AutoQuant · GPT-6 Luna

假设阶段退出。预算内没有生成候选表达式和冻结库。[原生报告](../runs/factor_research_v2/d001-gpt6-luna-high-02/methods/autoquant/D001/seed-42/research/report.md)

### RD-Agent · GPT-6 Luna

冻结新增因子库包含 [PV_Disagreement_Conditional_Scale_Seed](../runs/factor_research_v2/d001-gpt6-luna-high-02/evaluations/rd_agent/D001/seed-42/frozen/python/000.py)。[冻结库回执](../runs/factor_research_v2/d001-gpt6-luna-high-02/evaluations/rd_agent/D001/seed-42/frozen/best_factor_library.json) · [全部候选记录](../runs/factor_research_v2/d001-gpt6-luna-high-02/evaluations/rd_agent/D001/seed-42/seed_submission/candidate_factors.json)

- 第 1 轮 · `PV_Disagreement_Conditional_Scale_Seed` · 实现失败

```text
$C_{60,t}=\frac{P_t}{P_{t-60}}-1,\quad G^V_{20,t}=\frac{\operatorname{mean}(V_{t-19:t})}{\operatorname{mean}(V_{t-79:t-60})}-1,\quad D_t=C_{60,t}-G^V_{20,t},\quad R_{20,t}=\frac{P_t}{P_{t-20}}-1.\\ r_s=\frac{P_s}{P_{s-1}}-1,\quad \sigma_{20,t}=\sqrt{\frac{1}{19}\sum_{s=t-19}^{t}(r_s-\bar r_{20,t})^2},\quad \bar r_{20,t}=\frac{1}{20}\sum_{s=t-19}^{t}r_s.\\ F_t=\begin{cases}-D_t\,\frac{\operatorname{mean}(V_{t-4:t})}{\operatorname{mean}(V_{t-59:t})}, & R_{20,t}<0\ \text{and}\ \operatorname{mean}(V_{t-4:t})>\operatorname{mean}(V_{t-59:t}),\\ D_t\,\sigma_{20,t}, & \text{otherwise},\\ 0, & \text{if required data are missing or a required denominator is nonpositive.}\end{cases}$
```

- 第 2 轮 · `PV_Disagreement_Conditional_Scale_Seed` · 实现失败

```text
Let P_t be the close and V_t the volume for one instrument. Define C_{60,t}=\frac{P_t}{P_{t-60}}-1,\quad G^V_{20,t}=\frac{\operatorname{mean}(V_{t-19:t})}{\operatorname{mean}(V_{t-79:t-60})}-1,\quad D_t=C_{60,t}-G^V_{20,t},\quad R_{20,t}=\frac{P_t}{P_{t-20}}-1. Let r_s=\frac{P_s}{P_{s-1}}-1 and \sigma_{20,t}=\sqrt{\frac{1}{19}\sum_{s=t-19}^{t}(r_s-\bar r_{20,t})^2}, where \bar r_{20,t}=\frac{1}{20}\sum_{s=t-19}^{t}r_s. Let V^{(5)}_t=\operatorname{mean}(V_{t-4:t}) and V^{(60)}_t=\operatorname{mean}(V_{t-59:t}). Then F_t=\begin{cases}-D_t\frac{V^{(5)}_t}{V^{(60)}_t}, & R_{20,t}<0\ \text{and}\ V^{(5)}_t>V^{(60)}_t,\\D_t\sigma_{20,t}, & \text{otherwise},\\0, & \text{if any specified input window is incomplete or any required denominator is nonpositive.}\end{cases}
```

- 第 3 轮 · `PV_Disagreement_Conditional_Scale_Seed` · 收录

```text
For each instrument, let P_t be daily close and V_t be daily volume. Define C_{60,t}=P_t/P_{t-60}-1, G^V_{20,t}=\operatorname{mean}(V_{t-19:t})/\operatorname{mean}(V_{t-79:t-60})-1, D_t=C_{60,t}-G^V_{20,t}, and R_{20,t}=P_t/P_{t-20}-1. Let r_s=P_s/P_{s-1}-1 and let \sigma_{20,t}=\operatorname{std}(r_{t-19},\ldots,r_t;\,ddof=1). Define V^{(5)}_t=\operatorname{mean}(V_{t-4:t}) and V^{(60)}_t=\operatorname{mean}(V_{t-59:t}). Then F_t=\begin{cases}-D_t\,V^{(5)}_t/V^{(60)}_t, & R_{20,t}<0\ \text{and}\ V^{(5)}_t>V^{(60)}_t,\\ D_t\,\sigma_{20,t}, & \text{otherwise},\\ 0, & \text{if required observations are incomplete or any required denominator is nonpositive.}\end{cases}
```

- 第 4 轮 · `Intraday_Downside_Pressure_20D` · 实现失败

```text
For each instrument and day t, let \bar V_{60,t}=\frac{1}{60}\sum_{j=t-59}^{t}V_j. Define F_t=\frac{1}{20}\sum_{i=t-19}^{t}\max\!\left(0,\frac{O_i-C_i}{O_i}\right)\frac{H_i-L_i}{C_i}\frac{V_i}{\bar V_{60,t}}. All windows include the current day. If any required OHLCV observation in t-19:t or volume observation in t-59:t is missing, if any O_i or C_i for i=t-19,...,t is nonpositive, or if \bar V_{60,t}\le 0, set F_t=0.
```

- 第 5 轮 · `Intraday_Downside_Pressure_20D` · 预算内未完成反馈

```text
\bar V_{60,t}=\frac{1}{60}\sum_{j=t-59}^{t}V_j,\qquad F_t=\frac{1}{20}\sum_{i=t-19}^{t}\max\!\left(0,\frac{O_i-C_i}{O_i}\right)\frac{H_i-L_i}{C_i}\frac{V_i}{\bar V_{60,t}}.\quad F_t=0\text{ if any required observation is missing, any }O_i\leq 0\text{ or }C_i\leq 0\text{ for }i\in[t-19,t],\text{ or }\bar V_{60,t}\leq 0.
```

## 补充实验 · Luna AutoQuant 提高输出上限

按用户指令将 Luna AutoQuant 的每请求输出上限由 8,192 提到 32,768 tokens，在新批次 `d001-gpt6-luna-high-32768-aq-01` 使用 `gpt-6-luna` 和 `high` 重跑 D001。预算、任务、种子、行情与评价窗口沿用原协议。32,768 上限也写入 worker 清单。此补充实验采用不同输出上限，原三模型比较表保留 8,192 上限的结果。[批次清单](../runs/factor_research_v2/d001-gpt6-luna-high-32768-aq-01/task_manifest.json) · [worker 清单](../runs/factor_research_v2/d001-gpt6-luna-high-32768-aq-01/methods/autoquant/D001/seed-42/research/manifest.json) · [GPT-6 Luna API 参数](https://developers.openai.com/api/docs/models/gpt-6-luna)

**重跑以 `COMPLETED` 自主结束，耗时 18.3 分钟，完成 1 轮并收录 1 个因子。** 假设生成请求使用 15,282 个输出 tokens，超过旧上限。首轮完成数据准备、模型实验、评价、walk-forward 和报告。收录回执记录 IC 达到绝对值与增量门槛，原生结论对因子关联的稳定性判为混合证据。独立评价与回执验证均通过。[原生研究报告](../runs/factor_research_v2/d001-gpt6-luna-high-32768-aq-01/methods/autoquant/D001/seed-42/research/report.md) · [请求与阶段事件](../runs/factor_research_v2/d001-gpt6-luna-high-32768-aq-01/methods/autoquant/D001/seed-42/research/events.jsonl) · [独立评价汇总](../runs/factor_research_v2/d001-gpt6-luna-high-32768-aq-01/evaluation_summary.json)

| 窗口 | IC | ICIR | Rank IC | Rank ICIR | ARR | IR | MDD | CR |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Common | 0.03151 | 0.26823 | 0.03354 | 0.27719 | 6.5600% | 0.73123 | -12.8689% | 0.50975 |
| 2023–2024 Holdout | 0.00530 | 0.04538 | -0.00255 | -0.02049 | 2.4826% | 0.29248 | -10.5960% | 0.23430 |

**Holdout ARR 为 2.4826%，比 Alpha20 高 2.8702 个百分点，比 Original Seed 低 1.5627 个百分点。** 两个窗口的投资指标与 Sol AutoQuant 相同。同期 Luna RD-Agent 在原配置下追平 Original Seed 的 4.0454%。[Common 回执](../runs/factor_research_v2/d001-gpt6-luna-high-32768-aq-01/common_results.json) · [Holdout 回执](../runs/factor_research_v2/d001-gpt6-luna-high-32768-aq-01/holdout_results.json) · [前缀审计](../runs/factor_research_v2/d001-gpt6-luna-high-32768-aq-01/evaluations/autoquant/D001/seed-42/prefix_audit.json)

收录因子为「条件价格—成交量增长率差加权因子」。Seed 数值对比覆盖 918,176 个键，缺失掩码差异为 0，1 个有限值超出容差，最大绝对误差为 1.803932e−6。表达式使用 20、60 日价格回溯及 60 日前的 20 日均量，检查完整窗口和正分母，并在价跌放量分支使用 5 日均量与 60 日均量之比。[Seed 回执](../runs/factor_research_v2/d001-gpt6-luna-high-32768-aq-01/evaluations/autoquant/D001/seed-42/seed_submission/accuracy.json) · [冻结因子库](../runs/factor_research_v2/d001-gpt6-luna-high-32768-aq-01/evaluations/autoquant/D001/seed-42/frozen/best_factor_library.json) · [候选记录](../runs/factor_research_v2/d001-gpt6-luna-high-32768-aq-01/methods/autoquant/D001/seed-42/research/candidate_factors.json)

```text
If(And(And(And(Eq(Count($close, 21), 21), Eq(Count($volume, 60), 60)), Eq(Count(Ref($volume, 60), 20), 20)), And(And(Eq(Sum(Gt($close, 0), 21), 21), Gt(Ref($close, 60), 0)), Gt(Ref(Mean($volume, 20), 60), 0))), If(And(Lt(Sub(Div($close, Ref($close, 20)), 1), 0), Gt(Mean($volume, 5), Mean($volume, 60))), If(Gt(Mean($volume, 60), 0), Mul(Mul(-1, Sub(Sub(Div($close, Ref($close, 60)), 1), Sub(Div(Mean($volume, 20), Ref(Mean($volume, 20), 60)), 1))), Div(Mean($volume, 5), Mean($volume, 60))), 0), Mul(Sub(Sub(Div($close, Ref($close, 60)), 1), Sub(Div(Mean($volume, 20), Ref(Mean($volume, 20), 60)), 1)), Std(Sub(Div($close, Ref($close, 1)), 1), 20))), 0)
```

用量回执覆盖 70 次逻辑调用。输入 1,858,359 tokens，输出 97,633 tokens，共 8 次训练尝试。实际账单金额未取得。
