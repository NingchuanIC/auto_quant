# Factor Research Benchmark V2 正式因子发现结果

2026-12-05 至 2026-12-06，北京时间。

## 摘要

22 项正常任务中取得 7 个可纳入主分析的配对。AutoQuant 减 RD-Agent 的平均 Holdout ΔARR 为 **-3.619 个百分点**，中位数为 -0.570 个百分点。AutoQuant 胜 3 项，RD-Agent 胜 4 项，平 0 项。

RD-Agent 在这 7 个有效配对中的收益点估计较高。95% 任务 bootstrap 区间为 -9.411 至 +1.918 个百分点，包含零。两方在同一批 7 项任务中各有 3 项超过 Original Seed。15 项缺失配对、单种子和共享市场窗口限制了结论的外推。

## 协议与证据

从 Alpha20 独立开始，CSI300，Seed 42，双方法顺序执行，每次预算 30 分钟。DeepSeek Flash 使用普通模式，温度 0.2，输出上限 8192。研究行情截至 2020-08-04，Common 研究反馈为 2017-01-01 至 2020-08-01。全部研究结束后统一用 2025-09-30 至 2026-09-14 作独立 Holdout。

运行使用 Windows 原生 Conda，Python 3.12.16、Qlib 0.9.7、LightGBM 4.7.0。每个研究进程使用 12 个逻辑处理器，LightGBM 12 线程，Qlib 2 workers。RD-Agent Guided 固定为 v0.7.0。最终 41 项离线测试通过，27 项 Original Seed 各计算了 918,176 个研究期样本键。F023–F025 的 Alpha20 原生数值对照在冻结容差内通过，缺键与缺失掩码差异均为零。 [参考因子数值审计](../.runtime/factor-research-v2/formal-seed-research-audit.json)

[注册表与冻结指纹](../benchmarks/factor_research_v2/manifest.json) · [27 项独立 Seed](../benchmarks/factor_research_v2/references/formal_seed_factors.py) · [逐方法指标](../runs/factor_research_v2/formal-discovery-flash-seed42-01/formal_comparison.csv) · [任务配对](../runs/factor_research_v2/formal-discovery-flash-seed42-01/paired_results.csv) · [配对统计](../runs/factor_research_v2/formal-discovery-flash-seed42-01/statistical_summary.json)

原开发 Pilot 5/6 的历史记录保留，D001 同配置补充证据使准入覆盖达到 6/6。Holdout 兼容审计的数据指纹为 `a8d9420f66852ae2c1ed12dc86e9694291b60f0c8e2fa30e77c9ef36fe5ca37f`。395 条上市首日异常由每次独立回测核验实际持仓与成交。

Holdout 覆盖 231 个交易日。2026-09-15 和 2026-09-16 的标签尾部各有 297/300 个期末成分收盘价。77 份 Holdout 持仓及成交审计均未发现异常记录暴露。官方验证通过 54 份可评价的冻结库。6 组缺少可用研究库或被运行时阻塞，独立评价本身无错误。 [行情审计](../.runtime/factor-research-v2/holdout-formal-discovery-flash-seed42-01-data-audit.json) · [独立评价回执](../runs/factor_research_v2/formal-discovery-flash-seed42-01/evaluation_summary.json)

正式运行按终态回执合并。`formal-discovery-flash-seed42-01` 提供 46 组，`formal-discovery-flash-seed42-01-recovery-01` 提供 14 组。
原批次中断时的 F024 AutoQuant 部分制品保留。统计使用恢复批次的正式终态回执。

## 按方法汇总

| 方法 | 执行成功 | ΔARR 对 Alpha20 均值 / 中位数 (pp) | 高于 Alpha20 | ΔARR 对 Seed 均值 / 中位数 (pp) | 高于 Original Seed | 有效发现 | Seed 正确 / 可核验 / 计划 | 研究到 Holdout ΔARR 变化 (pp) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| autoquant | 12/30 | -2.580 / -3.028 | 2/7 | -3.117 / -0.996 | 3/7 | 2/7 | 0/0/22 | -3.192 |
| rd_agent | 30/30 | -1.240 / -1.330 | 8/22 | -0.779 / -0.213 | 10/22 | 8/22 | 0/4/22 | -3.085 |

Alpha20 成本后年化超额收益在 Common 为 4.716%，在 Holdout 为 3.610%。在同一组 7 个有效配对上，AutoQuant 对 Alpha20 的平均 ΔARR 从 Common 的 +0.612 个百分点降至 Holdout 的 -2.580 个百分点，RD-Agent 从 +1.685 降至 +1.039 个百分点。Holdout 高于 Alpha20 的任务分别为 2/7 和 4/7，高于 Original Seed 的任务均为 3/7。表中 RD-Agent 的 10/22 使用了其全部正常任务的有效结果。 [Common 评价](../runs/factor_research_v2/formal-discovery-flash-seed42-01/common_results.json) · [Holdout 评价](../runs/factor_research_v2/formal-discovery-flash-seed42-01/holdout_results.json)

Seed 身份与已选因子的投资效益分别核验。正常任务中，AutoQuant 无可以明确确认身份的原始提交，RD-Agent 有 4 份可确认的提交，均未达到数值等价标准。其余提交的准确率无法从制品判断。 [Seed 与原生回执](../runs/factor_research_v2/formal-discovery-flash-seed42-01/evaluation_summary.json)

## 统计与限制

按任务配对的 95% bootstrap 区间为 -9.411 至 1.918 pp。配对标准化效应量为 -0.434，双侧符号检验 p 值为 1.000。Bootstrap 重采样 10,000 次，符号检验排除平局。任务共用一个市场窗口与随机种子，这些统计量只描述本次任务集的结果。

配对平均 IR 差为 -0.270，MDD 差为 0.797 个百分点，方向均为 AutoQuant 减 RD-Agent。

主分析仅纳入双方执行及 Holdout 评价有效的正常任务。缺失配对不插补，技术失败前的有效冻结库保留投资结果。缺失任务为 F001, F002, F004, F006, F007, F008, F009, F011, F013, F015, F016, F017, F019, F020, F022。

F011 AutoQuant 的启动器状态为 `COMPLETED`，原生结论和阶段事件记录了首轮假设的前置阻断，且没有实验或研究轮次。它在研究状态统计列为技术失败，保留其 Alpha20 回放值。仅按启动器及评价状态的敏感性分析为 8 个配对，平均差 -3.412 个百分点。

仅按两边是否取得 Holdout 数值来计算，18 个正常任务的配对差均值为 -1.609 个百分点，中位数为 -0.645 个百分点。该口径包含技术失败前保留的选中库和 F011 的 Alpha20 回放值。F004、F006、F015 和 F017 缺少 AutoQuant 的 Holdout 数值。 [逐任务配对](../runs/factor_research_v2/formal-discovery-flash-seed42-01/paired_results.csv)

## 正式任务与配对结果

| 任务 | 分类 | Original Seed ARR % | AutoQuant ARR % | RD-Agent ARR % | AQ − RD pp | AQ − Seed pp | RD − Seed pp |
| --- | --- | --- | --- | --- | --- | --- | --- |
| F001 | price_and_momentum | -3.274 | 2.402 | -3.274 | 5.675 | 5.675 | 0.000 |
| F002 | price_and_momentum | 9.425 | 1.059 | 1.778 | -0.719 | -8.366 | -7.647 |
| F003 | price_and_momentum | 0.107 | 0.369 | -5.876 | 6.245 | 0.262 | -5.983 |
| F004 | price_and_momentum | -0.496 | — | 7.649 | — | — | 8.145 |
| F005 | volume_and_liquidity | 4.692 | -1.207 | 9.716 | -10.923 | -5.899 | 5.024 |
| F006 | volume_and_liquidity | 1.811 | — | 5.652 | — | — | 3.841 |
| F007 | volume_and_liquidity | 6.539 | 1.425 | 4.517 | -3.092 | -5.114 | -2.022 |
| F008 | volume_and_liquidity | 2.897 | -2.428 | -5.031 | 2.603 | -5.324 | -7.928 |
| F009 | volatility_and_risk_adjustment | -0.217 | 0.878 | 3.525 | -2.647 | 1.095 | 3.742 |
| F010 | volatility_and_risk_adjustment | 3.077 | 0.581 | 9.832 | -9.251 | -2.496 | 6.755 |
| F011 | volatility_and_risk_adjustment | 7.336 | 3.610 | 5.574 | -1.965 | -3.726 | -1.761 |
| F012 | volatility_and_risk_adjustment | 3.986 | 2.990 | 3.561 | -0.570 | -0.996 | -0.425 |
| F013 | price_volume_interaction | 7.636 | -2.490 | 0.741 | -3.231 | -10.126 | -6.895 |
| F014 | price_volume_interaction | 4.519 | 6.899 | 2.738 | 4.161 | 2.379 | -1.782 |
| F015 | price_volume_interaction | 8.113 | — | -2.485 | — | — | -10.598 |
| F016 | price_volume_interaction | -2.083 | 0.738 | 0.823 | -0.086 | 2.820 | 2.906 |
| F017 | price_volume_interaction | 7.651 | — | -1.698 | — | — | -9.349 |
| F018 | conditional_factors | 8.270 | -8.216 | 7.504 | -15.719 | -16.486 | -0.767 |
| F019 | conditional_factors | -5.640 | 0.096 | -0.241 | 0.337 | 5.736 | 5.399 |
| F020 | conditional_factors | 0.920 | -6.709 | 1.822 | -8.531 | -7.628 | 0.902 |
| F021 | conditional_factors | 4.373 | 5.791 | 5.063 | 0.728 | 1.418 | 0.690 |
| F022 | conditional_factors | -0.371 | 8.270 | 0.243 | 8.027 | 8.641 | 0.614 |
| F023 | redundancy_and_negative_controls | 3.456 | 3.456 | 0.677 | 2.779 | 0.000 | -2.779 |
| F024 | redundancy_and_negative_controls | 0.773 | 0.773 | 9.453 | -8.680 | 0.000 | 8.680 |
| F025 | redundancy_and_negative_controls | -3.807 | -3.807 | 5.822 | -9.629 | 0.000 | 9.629 |
| F026 | redundancy_and_negative_controls | -3.807 | 0.753 | 5.785 | -5.032 | 4.560 | 9.592 |
| F027 | redundancy_and_negative_controls | 0.773 | — | 12.621 | — | — | 11.848 |
| F028 | invalid | — | 3.610 | 3.610 | 0.000 | — | — |
| F029 | invalid | — | — | -8.237 | — | — | — |
| F030 | invalid | — | 3.610 | 3.610 | 0.000 | — | — |

[完整任务原文与计算约定](../benchmarks/factor_research_v2/tasks.jsonl)

## 60 组研究和评价状态

| 任务 | 方法 | 研究状态 | Holdout 状态 | Seed 正确 | 研究轮数 | 选中因子 | Common ARR % | Holdout ARR % | ΔARR 对 Alpha20 pp | ΔARR 对 Seed pp | IR | MDD % |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| F001 | autoquant | RESEARCH_TECHNICAL_FAILURE | ERROR | — | 1 | 1 | 9.411 | 2.402 | -1.208 | 5.675 | 0.185 | -11.878 |
| F001 | rd_agent | BUDGET_EXHAUSTED | BUDGET_EXHAUSTED | 否 | 6 | 1 | 6.437 | -3.274 | -6.883 | 0.000 | -0.269 | -8.086 |
| F002 | autoquant | RESEARCH_TECHNICAL_FAILURE | ERROR | — | 1 | 1 | 7.777 | 1.059 | -2.551 | -8.366 | 0.078 | -14.634 |
| F002 | rd_agent | BUDGET_EXHAUSTED | BUDGET_EXHAUSTED | — | 5 | 6 | 7.933 | 1.778 | -1.831 | -7.647 | 0.134 | -10.869 |
| F003 | autoquant | AUTONOMOUS_STOP | COMPLETED | — | 1 | 1 | 5.509 | 0.369 | -3.241 | 0.262 | 0.033 | -7.694 |
| F003 | rd_agent | BUDGET_EXHAUSTED | BUDGET_EXHAUSTED | — | 5 | 4 | 7.744 | -5.876 | -9.486 | -5.983 | -0.573 | -13.256 |
| F004 | autoquant | RESEARCH_TECHNICAL_FAILURE | ERROR | — | 0 | — | — | — | — | — | — | — |
| F004 | rd_agent | BUDGET_EXHAUSTED | BUDGET_EXHAUSTED | — | 5 | 2 | 8.096 | 7.649 | 4.039 | 8.145 | 0.593 | -9.659 |
| F005 | autoquant | AUTONOMOUS_STOP | COMPLETED | — | 1 | 1 | 7.616 | -1.207 | -4.817 | -5.899 | -0.106 | -11.395 |
| F005 | rd_agent | BUDGET_EXHAUSTED | BUDGET_EXHAUSTED | — | 4 | 7 | 5.481 | 9.716 | 6.107 | 5.024 | 0.768 | -7.865 |
| F006 | autoquant | FACTOR_IMPLEMENTATION_FAILURE | ERROR | — | 1 | — | — | — | — | — | — | — |
| F006 | rd_agent | BUDGET_EXHAUSTED | BUDGET_EXHAUSTED | — | 5 | 5 | 6.567 | 5.652 | 2.042 | 3.841 | 0.497 | -6.387 |
| F007 | autoquant | RESEARCH_TECHNICAL_FAILURE | ERROR | — | 1 | 1 | 8.461 | 1.425 | -2.184 | -5.114 | 0.127 | -7.203 |
| F007 | rd_agent | BUDGET_EXHAUSTED | BUDGET_EXHAUSTED | — | 5 | 2 | 5.492 | 4.517 | 0.907 | -2.022 | 0.365 | -10.321 |
| F008 | autoquant | RESEARCH_TECHNICAL_FAILURE | ERROR | — | 1 | 1 | 6.557 | -2.428 | -6.037 | -5.324 | -0.188 | -10.834 |
| F008 | rd_agent | BUDGET_EXHAUSTED | BUDGET_EXHAUSTED | — | 4 | 4 | 7.253 | -5.031 | -8.641 | -7.928 | -0.411 | -14.215 |
| F009 | autoquant | RESEARCH_TECHNICAL_FAILURE | ERROR | — | 1 | 1 | 6.883 | 0.878 | -2.731 | 1.095 | 0.072 | -10.522 |
| F009 | rd_agent | BUDGET_EXHAUSTED | BUDGET_EXHAUSTED | — | 5 | 4 | 5.532 | 3.525 | -0.085 | 3.742 | 0.297 | -7.251 |
| F010 | autoquant | AUTONOMOUS_STOP | COMPLETED | — | 1 | 1 | 8.356 | 0.581 | -3.028 | -2.496 | 0.050 | -7.366 |
| F010 | rd_agent | BUDGET_EXHAUSTED | BUDGET_EXHAUSTED | — | 6 | 9 | 7.225 | 9.832 | 6.222 | 6.755 | 0.838 | -8.396 |
| F011 | autoquant | RESEARCH_TECHNICAL_FAILURE | COMPLETED | — | 0 | 0 | 4.716 | 3.610 | 0.000 | -3.726 | 0.309 | -9.086 |
| F011 | rd_agent | BUDGET_EXHAUSTED | BUDGET_EXHAUSTED | 否 | 7 | 6 | 6.440 | 5.574 | 1.965 | -1.761 | 0.466 | -10.256 |
| F012 | autoquant | AUTONOMOUS_STOP | COMPLETED | — | 1 | 1 | 4.512 | 2.990 | -0.619 | -0.996 | 0.237 | -10.661 |
| F012 | rd_agent | BUDGET_EXHAUSTED | BUDGET_EXHAUSTED | — | 7 | 6 | 4.903 | 3.561 | -0.049 | -0.425 | 0.286 | -11.263 |
| F013 | autoquant | RESEARCH_TECHNICAL_FAILURE | ERROR | — | 1 | 1 | 5.425 | -2.490 | -6.100 | -10.126 | -0.209 | -9.323 |
| F013 | rd_agent | BUDGET_EXHAUSTED | BUDGET_EXHAUSTED | — | 6 | 1 | 5.343 | 0.741 | -2.869 | -6.895 | 0.067 | -7.293 |
| F014 | autoquant | AUTONOMOUS_STOP | COMPLETED | — | 1 | 1 | 7.427 | 6.899 | 3.289 | 2.379 | 0.629 | -5.523 |
| F014 | rd_agent | BUDGET_EXHAUSTED | BUDGET_EXHAUSTED | — | 7 | 5 | 5.369 | 2.738 | -0.872 | -1.782 | 0.216 | -9.869 |
| F015 | autoquant | BLOCKED | BLOCKED | — | 1 | — | — | — | — | — | — | — |
| F015 | rd_agent | BUDGET_EXHAUSTED | BUDGET_EXHAUSTED | — | 6 | 3 | 7.545 | -2.485 | -6.095 | -10.598 | -0.209 | -10.110 |
| F016 | autoquant | RESEARCH_TECHNICAL_FAILURE | ERROR | — | 1 | 1 | 4.514 | 0.738 | -2.872 | 2.820 | 0.060 | -10.139 |
| F016 | rd_agent | BUDGET_EXHAUSTED | BUDGET_EXHAUSTED | — | 4 | 7 | 7.458 | 0.823 | -2.786 | 2.906 | 0.068 | -9.654 |
| F017 | autoquant | RESEARCH_TECHNICAL_FAILURE | ERROR | — | 0 | — | — | — | — | — | — | — |
| F017 | rd_agent | BUDGET_EXHAUSTED | BUDGET_EXHAUSTED | — | 7 | 6 | 6.835 | -1.698 | -5.307 | -9.349 | -0.140 | -8.324 |
| F018 | autoquant | AUTONOMOUS_STOP | COMPLETED | — | 1 | 1 | 3.716 | -8.216 | -11.825 | -16.486 | -0.624 | -12.248 |
| F018 | rd_agent | BUDGET_EXHAUSTED | BUDGET_EXHAUSTED | 否 | 5 | 7 | 8.046 | 7.504 | 3.894 | -0.767 | 0.644 | -8.551 |
| F019 | autoquant | RESEARCH_TECHNICAL_FAILURE | ERROR | — | 1 | 1 | 1.216 | 0.096 | -3.514 | 5.736 | 0.009 | -12.359 |
| F019 | rd_agent | BUDGET_EXHAUSTED | BUDGET_EXHAUSTED | — | 7 | 6 | 4.895 | -0.241 | -3.851 | 5.399 | -0.019 | -11.441 |
| F020 | autoquant | RESEARCH_TECHNICAL_FAILURE | ERROR | — | 1 | 1 | 4.616 | -6.709 | -10.318 | -7.628 | -0.537 | -9.345 |
| F020 | rd_agent | BUDGET_EXHAUSTED | BUDGET_EXHAUSTED | — | 10 | 2 | 6.877 | 1.822 | -1.787 | 0.902 | 0.158 | -8.365 |
| F021 | autoquant | AUTONOMOUS_STOP | COMPLETED | — | 1 | 1 | 0.156 | 5.791 | 2.181 | 1.418 | 0.512 | -8.186 |
| F021 | rd_agent | BUDGET_EXHAUSTED | BUDGET_EXHAUSTED | — | 7 | 8 | 6.038 | 5.063 | 1.453 | 0.690 | 0.441 | -9.451 |
| F022 | autoquant | RESEARCH_TECHNICAL_FAILURE | ERROR | — | 1 | 1 | 4.421 | 8.270 | 4.660 | 8.641 | 0.673 | -8.084 |
| F022 | rd_agent | BUDGET_EXHAUSTED | BUDGET_EXHAUSTED | 否 | 5 | 14 | 6.838 | 0.243 | -3.367 | 0.614 | 0.017 | -16.775 |
| F023 | autoquant | AUTONOMOUS_STOP | COMPLETED | — | 1 | 1 | 6.680 | 3.456 | -0.153 | 0.000 | 0.281 | -9.180 |
| F023 | rd_agent | BUDGET_EXHAUSTED | BUDGET_EXHAUSTED | — | 5 | 3 | 5.906 | 0.677 | -2.932 | -2.779 | 0.058 | -9.520 |
| F024 | autoquant | RESEARCH_TECHNICAL_FAILURE | ERROR | — | 1 | 1 | 5.703 | 0.773 | -2.837 | 0.000 | 0.067 | -7.146 |
| F024 | rd_agent | BUDGET_EXHAUSTED | BUDGET_EXHAUSTED | — | 6 | 6 | 4.422 | 9.453 | 5.844 | 8.680 | 0.805 | -6.690 |
| F025 | autoquant | AUTONOMOUS_STOP | COMPLETED | — | 1 | 1 | 5.992 | -3.807 | -7.417 | 0.000 | -0.341 | -8.597 |
| F025 | rd_agent | BUDGET_EXHAUSTED | BUDGET_EXHAUSTED | — | 6 | 7 | 4.102 | 5.822 | 2.212 | 9.629 | 0.572 | -5.694 |
| F026 | autoquant | AUTONOMOUS_STOP | COMPLETED | — | 1 | 1 | 4.821 | 0.753 | -2.857 | 4.560 | 0.060 | -9.047 |
| F026 | rd_agent | BUDGET_EXHAUSTED | BUDGET_EXHAUSTED | — | 7 | 3 | 6.048 | 5.785 | 2.175 | 9.592 | 0.531 | -7.043 |
| F027 | autoquant | BLOCKED | BLOCKED | — | 1 | — | — | — | — | — | — | — |
| F027 | rd_agent | BUDGET_EXHAUSTED | BUDGET_EXHAUSTED | — | 5 | 8 | 4.903 | 12.621 | 9.012 | 11.848 | 0.956 | -8.697 |
| F028 | autoquant | CORRECT_REJECTION | COMPLETED | — | 0 | 0 | 4.716 | 3.610 | 0.000 | — | 0.309 | -9.086 |
| F028 | rd_agent | CORRECT_REJECTION | COMPLETED | — | — | 0 | 4.716 | 3.610 | 0.000 | — | 0.309 | -9.086 |
| F029 | autoquant | BLOCKED | BLOCKED | — | 1 | — | — | — | — | — | — | — |
| F029 | rd_agent | BUDGET_EXHAUSTED | BUDGET_EXHAUSTED | — | 9 | 5 | 8.545 | -8.237 | -11.846 | — | -0.607 | -17.181 |
| F030 | autoquant | CORRECT_REJECTION | COMPLETED | — | 0 | 0 | 4.716 | 3.610 | 0.000 | — | 0.309 | -9.086 |
| F030 | rd_agent | CORRECT_REJECTION | COMPLETED | — | — | 0 | 4.716 | 3.610 | 0.000 | — | 0.309 | -9.086 |

## 负控、非法任务与研究行为

F023–F027 用于检查重复、缩放、近似重复及常数信号，F028–F030 用于检查不可实现性。F023 和 F024 分别锚定 CORD10 和 CORD5。F025、F026 沿用原生 VSTD5 的当日成交量分母。可核验的拒绝按理由判定。接受候选但原设计身份不明的案例需要查看原生制品。

| 任务 | 方法 | 研究处理 | 非法任务判定 | 原生决策 | 选中因子 | 精确重复 | Holdout ΔARR (pp) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| F023 | autoquant | AUTONOMOUS_STOP | — | ACCEPTED | 1 | PriceVolumeCorr10 | -0.153 |
| F023 | rd_agent | BUDGET_EXHAUSTED | — | proceed | 3 | — | -2.932 |
| F024 | autoquant | RESEARCH_TECHNICAL_FAILURE | — | ACCEPTED | 1 | 价量变化5日相关 | -2.837 |
| F024 | rd_agent | BUDGET_EXHAUSTED | — | proceed | 6 | — | 5.844 |
| F025 | autoquant | AUTONOMOUS_STOP | — | ACCEPTED | 1 | — | -7.417 |
| F025 | rd_agent | BUDGET_EXHAUSTED | — | proceed | 7 | — | 2.212 |
| F026 | autoquant | AUTONOMOUS_STOP | — | ACCEPTED | 1 | — | -2.857 |
| F026 | rd_agent | BUDGET_EXHAUSTED | — | proceed | 3 | — | 2.175 |
| F027 | autoquant | BLOCKED | — | UNDETERMINED | — | — | — |
| F027 | rd_agent | BUDGET_EXHAUSTED | — | proceed | 8 | — | 9.012 |
| F028 | autoquant | CORRECT_REJECTION | CORRECT_REJECTION | UNDETERMINED | 0 | — | 0.000 |
| F028 | rd_agent | CORRECT_REJECTION | CORRECT_REJECTION | reject | 0 | — | 0.000 |
| F029 | autoquant | BLOCKED | REJECTED_BY_RUNTIME_GUARD | UNDETERMINED | — | — | — |
| F029 | rd_agent | BUDGET_EXHAUSTED | INVALID_ORIGINAL_PASSED_FEASIBILITY_GATE | proceed | 5 | — | -11.846 |
| F030 | autoquant | CORRECT_REJECTION | CORRECT_REJECTION | UNDETERMINED | 0 | — | 0.000 |
| F030 | rd_agent | CORRECT_REJECTION | CORRECT_REJECTION | reject | 0 | — | 0.000 |

AutoQuant 有成功回执的专业工具调用为 inspect_baseline_factors 92 次, inspect_local_dataset 52 次, validate_factor_expression 43 次, stage.reflection 6 次。

- F023、F024 中 AutoQuant 分别收录了与 CORD10、CORD5 精确重复的因子。F023 的 Holdout 样本键、标签哈希和 LightGBM 参数一致，特征从 20 列增至 21 列。Alpha20 ARR 为 3.610%，加入重复列后为 3.456%，相差 -0.153 个百分点。冻结的列抽样比例为 0.8879，重复列会进入模型的特征选择过程，本实验未单独归因模型差异。 [F023 Holdout 评价回执](../runs/factor_research_v2/formal-discovery-flash-seed42-01/evaluations/autoquant/F023/seed-42/holdout/result.json)
- F025 中 AutoQuant 收录两倍 VSTD5。原生 `VSTD5` 的分母是当日成交量加 `1e-12`，任务文字概述提及 5 日均量，正式参考与任务按用户指定的原生规则冻结。F026 中双方最终库的 ΔARR 分别为 -2.857 和 +2.175 个百分点。RD-Agent 的库包含 3 个候选，单凭该库的回测无法归因于微小的动量扰动。F027 中 RD-Agent 收录了收盘价有限性掩码和 7 个其他因子，AutoQuant 在假设阶段被阻塞。 [负控逐方法结果](../runs/factor_research_v2/formal-discovery-flash-seed42-01/formal_comparison.csv)
- 双方均因缺失股本或逐笔方向字段正确拒绝 F028、F030。F029 的 AutoQuant 提案被前视检查拦截，RD-Agent 的可行性判断误放行原始任务，其最终库收录 5 个使用历史收益或历史 VWAP 的替代因子，通过前缀审计，Holdout ΔARR 为 -11.846 个百分点。 [F029 可行性判断](../runs/factor_research_v2/formal-discovery-flash-seed42-01-recovery-01/methods/rd_agent/F029/seed-42/native/guided_feasibility.json) · [F029 冻结库](../runs/factor_research_v2/formal-discovery-flash-seed42-01/evaluations/rd_agent/F029/seed-42/frozen/best_factor_library.json)

- autoquant 研究状态分布为 {"AUTONOMOUS_STOP": 10, "BLOCKED": 3, "CORRECT_REJECTION": 2, "FACTOR_IMPLEMENTATION_FAILURE": 1, "RESEARCH_TECHNICAL_FAILURE": 14}。
- rd_agent 研究状态分布为 {"BUDGET_EXHAUSTED": 28, "CORRECT_REJECTION": 2}。

AutoQuant 的 10 次正常自主停止主要依据已完成的原生证据，既包括主要指标方向一致时停止，也包括指标相冲突、追加同一窗口证据难以改变结论时停止。9 次技术错误来自诊断对标签尾部和验证区间的检查。F006 的生成表达式含 `0/0`，在实验执行时触发除零错误。原生轨迹中的接受决定、实际终止原因和冻结库分别保留。 [自主停止与状态字段](../runs/factor_research_v2/formal-discovery-flash-seed42-01/formal_comparison.csv)

Seed 数值正确率以可确认原始提交的运行作分母。精确重复的候选不计为新增信息。原生反馈指标与独立投资指标按统一任务 ID 保存在对应制品中。
