# F001–F008 正式实验归档

> 公开版本提供[报告 PDF](../final_report/AutoQuant_Research_Report.pdf)、[完整精度表格](../final_report/supplementary/data/)和[回放回执](../final_report/supplementary/receipts/)。下文及任务报告中的 archive、traces 与 Manifest 链接供持有原始归档的读者使用。

[最终实验报告](FINAL_EXPERIMENT_REPORT.md) · [SHA-256 Manifest](ARCHIVE_MANIFEST.json)

范围为 AutoQuant Budget-Driven、RD-Agent Guided、Alpha20、Alpha20 + Original Seed。只汇总 F001–F008 的真实证据，保留每个选定运行内已发生的失败、重试和未完成分支。

| 任务 | 报告 | AutoQuant 原生与时间线 | RD-Agent 原生与时间线 |
| --- | --- | --- | --- |
| F001 | [任务记录](tasks/F001.md) | [原生](archive/autoquant/F001/) · [时间线](traces/autoquant/F001.jsonl) | [原生](archive/rd_agent/F001/) · [时间线](traces/rd_agent/F001.jsonl) |
| F002 | [任务记录](tasks/F002.md) | [原生](archive/autoquant/F002/) · [时间线](traces/autoquant/F002.jsonl) | [原生](archive/rd_agent/F002/) · [时间线](traces/rd_agent/F002.jsonl) |
| F003 | [任务记录](tasks/F003.md) | [原生](archive/autoquant/F003/) · [时间线](traces/autoquant/F003.jsonl) | [原生](archive/rd_agent/F003/) · [时间线](traces/rd_agent/F003.jsonl) |
| F004 | [任务记录](tasks/F004.md) | [原生](archive/autoquant/F004/) · [时间线](traces/autoquant/F004.jsonl) | [原生](archive/rd_agent/F004/) · [时间线](traces/rd_agent/F004.jsonl) |
| F005 | [任务记录](tasks/F005.md) | [原生](archive/autoquant/F005/) · [时间线](traces/autoquant/F005.jsonl) | [原生](archive/rd_agent/F005/) · [时间线](traces/rd_agent/F005.jsonl) |
| F006 | [任务记录](tasks/F006.md) | [原生](archive/autoquant/F006/) · [时间线](traces/autoquant/F006.jsonl) | [原生](archive/rd_agent/F006/) · [时间线](traces/rd_agent/F006.jsonl) |
| F007 | [任务记录](tasks/F007.md) | [原生](archive/autoquant/F007/) · [时间线](traces/autoquant/F007.jsonl) | [原生](archive/rd_agent/F007/) · [时间线](traces/rd_agent/F007.jsonl) |
| F008 | [任务记录](tasks/F008.md) | [原生](archive/autoquant/F008/) · [时间线](traces/autoquant/F008.jsonl) | [原生](archive/rd_agent/F008/) · [时间线](traces/rd_agent/F008.jsonl) |

## 数据位置

- [独立评价](archive/evaluation/) 包含冻结库、Seed 证据、独立指标及数据与前缀审计。
- [对照基线](archive/baselines/) 包含 Alpha20 与任务 Original Seed 的同协议回执及矩阵指纹。
- [实验配置](archive/configuration/) 包含所选运行清单、参考公式、冻结工作流、已登记技能与阶段目录。
- [结构化数据](tables/) 包含任务指标、分类、配对统计、迭代、候选、因子历史、工具、API、实验指标和失败。

AutoQuant 原生 JSONL、SQLite 和逐轮制品与规范化时间线分开保存。RD-Agent 原生日志中的序列化检查点和对象留存，统一时间线使用不解析可执行类型的静态投影。逐请求提示及响应按应用层留存，HTTP 包、未报告的用量、隐藏推理及缺少的字段标为 NOT_RECORDED。原生可用的工具调用输入、输出和实际请求顺序均以原始制品为准。

阅读路径以本目录为根。源制品中的原始绝对路径用于溯源，Manifest 将它们映射到本地副本。大体积行情、预测/特征矩阵、模型权重和训练缓存通过 Manifest 的源尺寸、SHA-256 和保留回执索引。

原始运行作为只读来源。归档副本清除了可识别凭据。
