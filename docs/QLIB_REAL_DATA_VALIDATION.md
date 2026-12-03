# AutoQuant Qlib 真实行情验证

> 历史报告。报告状态以文内日期为准。当前入口及各阶段结果见 [Benchmark 汇总](FACTOR_RESEARCH_BENCHMARK_V2.md)。

验证日期 2026-12-02（Asia/Shanghai）

## 最新结论

**REAL DATA VERIFIED**，适用于固定 Release `2026-12-01` 的 CSI300 和显式 `qlib_native_compatible` 模式。后续实际运行了 Alpha20 Common、官方 Alpha158 和 Alpha360。两组官方 Profile 的 Native／AutoQuant 各通过 20 项一致性核验。Alpha360 首次出现同分持仓分歧，固定 Python 哈希种子后完整复验通过。两类已知数据异常在最终七份 Recorder 中均无相关成交或持仓。 [真实基准报告](./RD_AGENT_BENCHMARK_READINESS.md) · [最终结果](../runs/rd-agent-static-2026-12-01/summary.json)

## 首次 strict 验证记录

已下载并校验社区 Release `2026-12-01`。其日历、预热、标签尾部行情、SH000300 基准和复权因子覆盖满足现有检查。Alpha158 和 Alpha360 的 strict `check-qlib-data` 均返回 **2**，阻塞点为 `SH600005` 的 10 个回测交易日成分范围冲突，以及 915 条有收盘价的交易所记录缺少 `$change`。以下章节记录当时在训练前停止的严格验证。

## 数据来源与固定版本

本次使用 Microsoft Qlib v0.9.7 README 推荐的 `chenditc/investment_data` CN 日频社区快照。社区发布者从固定 Dolt 提交导出数据，发布清单记录导出仓库、Qlib 导出器与容器版本。实验评估仍使用项目的 `pyqlib==0.9.7` 和现有官方 Profile。该快照的来源是社区数据。 [Qlib 数据准备](https://github.com/microsoft/qlib/blob/v0.9.7/README.md#data-preparation) · [社区数据来源及复权说明](https://github.com/chenditc/investment_data/blob/1114a57210c59cf0a13d69ec07465e1e73137cbc/README.md) · [导出流程](https://github.com/chenditc/investment_data/blob/1114a57210c59cf0a13d69ec07465e1e73137cbc/dump_qlib_bin.sh)

| 项目 | 实测或记录值 |
| --- | --- |
| Release Tag | [`2026-12-01`](https://github.com/chenditc/investment_data/releases/tag/2026-12-01) |
| 固定下载地址 | [qlib_bin.tar.gz](https://github.com/chenditc/investment_data/releases/download/2026-12-01/qlib_bin.tar.gz) |
| GitHub 资产 ID / 字节数 | `818245564` / 573,673,842 字节 |
| 归档 SHA-256 | `f75568b476c2d9e12d6d2326ac38c9894cd6d90944a12b2373a771ffa6c686a4` |
| 发布清单 SHA-256 | `83b19030e56801f0c4cab25a4929fe29731f21eba9f5c972df5fc10a18b2ba90` |
| Dolt 快照 | `kac039qucl1vg5b5cnkjogf9s1t9kmnq` |
| 社区仓库 / Qlib 导出器 | `1114a57210c59cf0a13d69ec07465e1e73137cbc` / `b87a2c294d364a33fb739359886acffe8ec907d1` |
| 发布镜像摘要 | `sha256:68d5fc24ab095cd8e28fe656521b2573f74868e4ccb9160d876ecf51bfe3819e` |
| 发布清单行情截止日 | 2026-12-01 |

本地文件重新计算的归档大小和 SHA-256 与 GitHub API 及发布清单一致。后续统一数据工作重新下载了同一发行版，清除了此前的重复归档及解压目录。历史验证清单、运行结果和标的表证据仍位于原验证目录。 [重新下载的同指纹归档](../.runtime/qlib-clean-2026-12-01/qlib_bin.tar.gz) · [发布清单](../.runtime/qlib-real-data-2026-12-01/qlib_bin.manifest.json) · [GitHub API 元数据](../.runtime/qlib-real-data-2026-12-01/github_release.json)

## 固定评估条件

训练段为 2008-01-01 至 2014-12-31，验证段为 2015-01-01 至 2016-12-31，测试与回测段为 2017-01-01 至 2020-08-01。两个 Profile 均使用 CSI300 历史成分和 SH000300 基准，保留各自官方因子、标签处理及 LightGBM 参数。对同一个 Profile 的两条路径，比较条件为相同日频快照、相同官方配置、显式 LightGBM 种子 `42`。RD-Agent Alpha20 的预定对照使用官方 Alpha158 协议。

运行范围限定在公开社区快照和工作区产物。原始行情不填补，不修改评估日期或评估协议，无需 DeepSeek 或其他 LLM。

## 数据覆盖检查

两个 Profile 的就绪 JSON 内容一致。各自扫描并计算了 18,710 个所需文件的指纹，日期范围内的文件缺失数和无效二进制文件数均为 0。就绪指纹为 `8a56dc5f1c1543ac782ee9d777439f78b895416eee1d28567d49918d252697b1`。CLI 的 `source_verified` 字段仍为 `false`，它不负责验证发布渠道，加密校验见上节。 [Alpha158 就绪 JSON](../.runtime/qlib-real-data-2026-12-01/readiness_qlib_alpha158_lightgbm.json) · [Alpha360 就绪 JSON](../.runtime/qlib-real-data-2026-12-01/readiness_qlib_alpha360_lightgbm.json) · [独立覆盖检查](../.runtime/qlib-real-data-2026-12-01/coverage_detail.json)

| 检查项 | 实测 |
| --- | --- |
| 实际交易日历 | 2000-01-04 至 2026-12-01，共 6,521 个交易日。未来日历延伸至 2026-12-31，历史部分与实际日历一致。 |
| 60 日预热 | 训练开始之前有 1,925 个交易日，最近 60 日从 2007-10-08 开始。该区间有 25,982 / 28,273 条所需范围内的收盘价。 |
| 两日标签尾部 | 最后回测日为 2020-07-31。其后的两个交易日为 2020-08-03 和 2020-08-04，每天均有最后一期 300 只成分股的收盘价。 |
| SH000300 | 回测窗口及其前一交易日的收盘价检查通过。 |
| 历史 CSI300 | 源文件含 1,227 条区间、949 个标的，最早开始于 2005-04-08。无重复或重叠区间。训练、验证与测试段合计涉及 712 个历史成分标的。 |
| 复权因子 | 交易所口径的 3,088,327 条应检查记录均有 `$factor`。有收盘价的回测记录中，缺失或非正复权因子均为 0。发布仓库描述了不同数据源之间的复权基准转换，本次未逐笔复算其上游复权。 |

按交易日与标的对照 `csi300.txt` 和 `all.txt`。标的数量按各段交易日去重，范围冲突按标的与日期组合计数。

| 分段 | 实际首尾交易日 | 交易日 | 历史成分标的 | 单日成分最少–最多 | 无成分交易日 | 成分与 `all` 范围冲突 |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Train | 2008-01-02 至 2014-12-31 | 1,702 | 533 | 298–300 | 0 | 91 条，82 日 |
| Valid | 2015-01-05 至 2016-12-30 | 488 | 392 | 300–300 | 0 | 17 条，11 日 |
| Test / Backtest | 2017-01-03 至 2020-07-31 | 871 | 453 | 300–300 | 0 | 10 条，10 日 |

以下分母沿用现有检查的字段范围。`open/high/low/vwap` 覆盖建模标的的相关区间，`change/factor` 覆盖回测期的 `all` 交易所范围，`close/volume` 取两者适用范围的并集。

| 字段 | 每字段应检查行 | 每字段缺失行 | 每字段缺失率 |
| --- | ---: | ---: | ---: |
| `open`、`high`、`low`、`vwap` | 1,904,627 | 84,106 | 4.4159% |
| `close`、`volume` | 4,399,891 | 170,627 | 3.8780% |
| `change` | 3,088,327 | 105,596 | 3.4192% |
| `factor` | 3,088,327 | 0 | 0.0000% |

### 阻塞 1 · CSI300 与交易所标的范围

`SH600005` 在 `csi300.txt` 中的第二段成员资格持续至 **2017-02-27**。`all.txt` 的行情范围和 `close.day.bin` 都在 **2017-02-13** 截止，最后一个有效收盘价是 **2017-01-23**。回测期间的冲突日期为 2017-02-14、15、16、17、20、21、22、23、24、27。模型按 CSI300 成分定义样本，原生 Exchange 按 `all` 读取交易行情。该快照在这 10 个日期无法为此成分提供对应的交易所行情。 [CSI300 成分文件](../.runtime/qlib-real-data-2026-12-01/evidence/csi300.txt) · [全市场文件](../.runtime/qlib-real-data-2026-12-01/evidence/all.txt) · [Qlib Exchange](https://github.com/microsoft/qlib/blob/v0.9.7/qlib/backtest/exchange.py)

### 阻塞 2 · 交易所涨跌停字段

在回测覆盖的 3,958 个 `all` 标的中，有 **915 个标的各缺 1 条**有收盘价的 `$change`。这 915 条均位于 `all.txt` 对应区间的首个交易日，与当日 CSI300 成分重合的行数为 0。例子是 `SH600025` 的 2017-12-15，这天有收盘价，`$change` 的第一个有限值出现在 2017-12-18。原生 Exchange 用 `$change` 比较涨跌停阈值，缺失值无法提供这项判断所需的涨跌幅。 [逐项核对](../.runtime/qlib-real-data-2026-12-01/coverage_detail.json) · [Qlib Exchange](https://github.com/microsoft/qlib/blob/v0.9.7/qlib/backtest/exchange.py)

发布方的归一化继承 Qlib 的日频处理，整量归档由上一条有效收盘价计算 `change`。本次观察到的首日缺失与该实现一致。相邻 `2026-11-30` 清单记录相同的导出代码、Qlib 版本和容器摘要，仅核对了清单；它的行情与历史成分未验证。 [社区归一化](https://github.com/chenditc/investment_data/blob/1114a57210c59cf0a13d69ec07465e1e73137cbc/qlib/normalize.py) · [导出器的 Qlib 计算](https://github.com/microsoft/qlib/blob/b87a2c294d364a33fb739359886acffe8ec907d1/scripts/data_collector/yahoo/collector.py) · [相邻发布清单](../.runtime/qlib-real-data-2026-12-01/adjacent_2026-11-30.manifest.json)

## 首次 strict 检查的逐层验证状态

| Profile | Native Qlib | AutoQuant Official Pipeline | 真实逐层一致性 |
| --- | --- | --- | --- |
| Alpha158 | 就绪检查失败，未运行 | 就绪检查失败，未运行 | 未验证 |
| Alpha360 | 就绪检查失败，未运行 | 就绪检查失败，未运行 | 未验证 |

本轮无真实样本索引、特征、标签、模型、预测、逐日 IC 和 Rank IC、持仓、组合收益及成本可比对。此前合成数据的一致性结论仍为 `FIXTURE VERIFIED`。 [官方对齐与夹具结果](./QLIB_BENCHMARK_ALIGNMENT.md)

## 首次 strict 检查的 RD-Agent Alpha20 状态

Alpha20 使用同一个 Alpha158 Evaluation Protocol，包括相同的 CSI300 样本和全市场 Exchange。该快照的相同缺口阻塞本轮运行。IC、ICIR、Rank IC、Rank ICIR、ARR、IR 与 MDD 均无本轮数据，未生成训练或评估 Recorder。

## 复查命令

从 `backend` 目录使用项目虚拟环境执行。

```powershell
$snapshot = (Resolve-Path '../datasets/stock/qlib_cn').Path
foreach ($profile in @('qlib_alpha158_lightgbm', 'qlib_alpha360_lightgbm')) {
    python -m app.cli check-qlib-data --profile $profile --dataset-root $snapshot --layout native --data-source community --dataset-version chenditc-2026-12-01
    "exit=$LASTEXITCODE"
}
```

补充统计脚本按公开快照读取日历、两份成分表及 `close`、`change` 和 `factor` 二进制文件。 [补充统计脚本](../.runtime/qlib-real-data-2026-12-01/inspect_coverage.py)
