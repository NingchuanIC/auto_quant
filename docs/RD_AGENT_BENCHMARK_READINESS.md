# AutoQuant 与 R&D-Factor Benchmark 就绪报告

> 历史报告。报告状态以文内日期为准。当前入口及各阶段结果见 [Benchmark 汇总](FACTOR_RESEARCH_BENCHMARK_V2.md)。

2026-12-02（Asia/Shanghai）

## 当前结论

**REAL DATA VERIFIED**，适用于固定 Release `2026-12-01` 的 CSI300 和经审计的 `qlib_native_compatible` 模式。B0–B4 已全部完成，官方 Alpha158 与 Alpha360 的 Native／AutoQuant 两组各通过 20 项一致性核验。CSI300 strict 仍报告两类已知异常。

已重下并安装完整的社区 CN 日频行情。AutoQuant 的股票默认数据源为 `datasets/stock/qlib_cn`，RD-Agent Docker 已验证同一目录的只读挂载。RD-Agent v0.7.0 已在独立环境通过 `fin_factor --help` 和启动预检。正式 Agent 实验、消融和独立 Holdout 均为 PENDING。

## 旧行情清理

| 绝对路径 | 来源和引用 | 删除文件 | 文件字节 | 结果 |
| --- | --- | ---: | ---: | --- |
| `D:/important/hku/llm/auto_quant/.runtime/qlib-real-data-2026-12-01/qlib_bin.tar.gz` | 旧验证用同版社区归档，未作为生产默认数据源 | 1 | 573,673,842 | 已删除 |
| `D:/important/hku/llm/auto_quant/.runtime/qlib-real-data-2026-12-01/qlib_bin` | 旧验证用解压行情，旧报告保留原始检查 JSON 和标的表证据 | 61,788 | 730,787,963 | 已删除 |

合计移除 **1,304,461,805 字节**的旧文件内容。另删除本轮下载产生的 138 个临时分段和重复组装文件，共 1,147,347,684 字节。清理前核对了真实目录、发行版和散列，排除了重解析点。占用为逐文件长度合计，NTFS 实际分配字节随簇大小变化。 [旧数据删除凭证](../.runtime/qlib-clean-2026-12-01/cleanup_receipt.json) · [传输清理凭证](../.runtime/qlib-clean-2026-12-01/transfer_cleanup.json)

| 未删除／不存在 | 原因 |
| --- | --- |
| `D:/important/hku/llm/auto_quant/datasets/tushare_1y/stock`、`data`、`backend/data`、`cache` | 初始扫描中不存在。Tushare 导入和旧 test250 安装脚本仍是源码。 |
| `D:/quant-data/stock`、`C:/Users/nw523/.qlib/qlib_data/cn_data`、`C:/Users/nw523/.cache/qlib_simple_cache` | 核对时不存在，未做外部删除。未发现生效的股票数据根路径覆盖。 |
| `D:/important/hku/llm/auto_quant/backend/tests/fixtures` 和 `.runtime` 下的测试运行记录 | 保留测试代码、夹具和回归证据。 |
| `.runtime/outputs`、研究 SQLite、历史运行、因子和模型 | 保留历史产物。旧 Recorder 仍对应原来的数据和协议。 |
| 期货数据、外部共用数据、无法确认归属的目录、源码和虚拟环境 | 保留。验证范围是 AutoQuant 自用股票行情。 |

## 统一数据快照

| 项目 | 值 |
| --- | --- |
| 原生 Qlib 根 | [datasets/stock/qlib_cn](../datasets/stock/qlib_cn) |
| Release | [2026-12-01](https://github.com/chenditc/investment_data/releases/tag/2026-12-01) |
| 固定 URL | [qlib_bin.tar.gz](https://github.com/chenditc/investment_data/releases/download/2026-12-01/qlib_bin.tar.gz) |
| 本次下载与安装 | 2026-12-02（Asia/Shanghai） |
| 归档字节和 SHA-256 | 573,673,842 字节，`f75568b476c2d9e12d6d2326ac38c9894cd6d90944a12b2373a771ffa6c686a4` |
| 发布清单 SHA-256 | `83b19030e56801f0c4cab25a4929fe29731f21eba9f5c972df5fc10a18b2ba90` |
| Dolt 提交 | `kac039qucl1vg5b5cnkjogf9s1t9kmnq` |
| 全量原始解压指纹 | `b90bb52b2c5d9ab2eec1d47b21f91096c52f3968ead2e02baf5f6de6275468cb`（61,788 个文件） |
| CSI300 评估读取范围指纹 | `8a56dc5f1c1543ac782ee9d777439f78b895416eee1d28567d49918d252697b1` |
| 覆盖 | 2000-01-04 至 2026-12-01，共 6,521 个交易日，另含延伸至 2026-12-31 的未来日历 |
| 原始布局 | `features/<instrument>/<field>.day.bin`，10 个日频字段，各有 6,178 个标的的文件 |
| 全市场清单 | `all.txt` 有 6,178 条历史区间。官方回测区间内有 3,958 个全市场标的。 |

归档、GitHub 元数据和上游发布清单相互校验。解压后的原始文件使用相对路径与文件 SHA-256 的排序记录生成全量指纹，已设为 Windows 只读。安装时新增的目录说明和字段元数据单独记录。来源为 Qlib README 推荐的社区快照，论文所用数据及历史结果单独注明。 [本机数据清单](../datasets/stock/qlib_cn/dataset_manifest.json) · [发布清单](../.runtime/qlib-clean-2026-12-01/qlib_bin.manifest.json) · [GitHub 元数据](../.runtime/qlib-clean-2026-12-01/github_release.json) · [Qlib 数据准备](https://github.com/microsoft/qlib/blob/v0.9.7/README.md#data-preparation)

## 完整性、strict 与兼容模式

CSI300 strict 扫描 18,710 个所需文件，缺文件、二进制格式异常、回测交易所复权因子缺失或有收盘价时因子非正均为 0。OHLCV、VWAP、SH000300 收盘价、60 日预热及两日标签尾部存在。标签尾部为 2020-08-03、08-04，两个交易日各有 300 个期末成分的收盘价。OHLCV 和 VWAP 中的市场缺失保留在原始行情。 [CSI300 strict 收据](../.runtime/qlib-clean-2026-12-01/readiness-csi300-strict.json)

两条 strict 异常为 `SH600005` 的 CSI300 成分区间延伸到行情截止之后，共 10 个回测日，以及 915 条全市场首日有收盘价却缺少 `$change` 的记录。后一组与当天 CSI300 成分的交集为 0。原生 Exchange 按 `all.txt` 读取报价，无法覆盖退市后的日期。缺少 `$change` 时，原生涨跌停比较无法从该字段判定限制。这是数据与交易语义的限制。持仓实际观察见静态结果。 [前次逐项审计](./QLIB_REAL_DATA_VALIDATION.md) · [Qlib Exchange](https://github.com/microsoft/qlib/blob/v0.9.7/qlib/backtest/exchange.py)

默认仍为 strict。兼容模式将这两类错误保留为警告，仅当社区声明、发行版、已验证的归档与读取范围指纹，以及完整异常标的和日期清单的 SHA-256 `a750db9db815bca3d07f97ab860c38678f4a1359d2c0b569f8360a8e8e66ccc0` 同时吻合时生效。CSI500 使用 SH000905 做独立 strict 验证，不沿用 CSI300 审计例外。未填补行情。

CSI500 strict 检查覆盖 1,426 个历史成分，校验 21,564 个文件，没有缺失文件或二进制异常。SH000905 行情检查通过。退出码为 2，记录 `SH600270`、`SZ000418`、`SZ000748` 的 52 条成分与交易所范围冲突，以及相同的 915 条 `$change` 缺失。 [CSI500 strict 收据](../.runtime/qlib-clean-2026-12-01/readiness-csi500-strict.json)

训练和验证段的 CSI300 成分与 `all.txt` 分别有 91 和 17 个标的日冲突。模型仍按原生 CSI300 成分读取并用既有标签筛选，组合异常豁免只针对回测期的 10 个标的日。 [分段覆盖原始证据](../.runtime/qlib-real-data-2026-12-01/coverage_detail.json)

## RD-Agent v0.7.0 与 Common Protocol

论文的 R&D-Factor 固定 LightGBM，只比较因子发现。全栈 R&D-Agent(Q) 的联合模型搜索和论文的 GPT-4o／o3-mini 成绩属于历史参考。可执行参考固定为 RD-Agent `4ccd7fcdf65d1041fc356f277cc2610762724bc8`。 [论文](https://arxiv.org/html/2505.15155) · [RD-Agent 固定版本](https://github.com/microsoft/RD-Agent/commit/4ccd7fcdf65d1041fc356f277cc2610762724bc8)

| 项目 | RD-Agent v0.7.0 实际源码 | 本项目 Common Evaluation |
| --- | --- | --- |
| 市场、基准、频率 | CSI300、SH000300、日频 | 同一组 |
| Train / Valid / Test | 2008-01-01–2014-12-31 / 2015-01-01–2016-12-31 / 2017-01-01–2020-08-01 | 同一切分 |
| Alpha20 | 首轮从 Alpha158 用 `FilterCol` 选 20 列，结合因子模板显式列出 20 个表达式 | 固定同一组表达式与顺序，B1、B2 仅替换因子库 |
| Label | `Ref($close,-2)/Ref($close,-1)-1`。首轮 `DropnaLabel + CSRankNorm`，后续 `DropnaLabel + CSZScoreNorm`。 | 后续反馈模板的 `DropnaLabel + CSZScoreNorm` |
| Factor 处理 | 首轮特征 `RobustZScoreNorm + Fillna`。后续模板无显式 infer processor。 | 采用后续反馈模板口径，保留缺失特征供 LightGBM 处理。 |
| Handler 日期 | 后续模板的 handler 延伸到 2022-08-01，评估仍在 2020-08-01 截止。 | Handler 固定到 2020-08-01，前向标签从同一个快照读取后续交易日。 |
| 合并、筛选与去重 | 已有 SOTA matrix 时逐日 Pearson 相关的时间均值，最高相关达到 0.99 时删除候选，拼接后 `dropna()`，重名列保留最后一份。 | 研究端保留原有筛选。最终冻结的新增因子按日期、标的键连接 Alpha20，保留官方样本与覆盖记录，重名时报错。 |
| LightGBM | `mse`，学习率 .2，`colsample_bytree=.8879`、`subsample=.8789`、`lambda_l1=205.6999`、`lambda_l2=580.9768`、`max_depth=8`、`num_leaves=210`、20 线程 | 同一组配置，Qlib LGBModel 默认 1,000 轮、50 轮早停。本次 Seed 42。 |
| 组合 | TopkDropout 50/5、1 亿账户、Close、开仓 0.0005、平仓 0.0015、最低 5、涨跌停阈值 0.095 | 同一组。B3、B4 保留各自官方 Profile，Alpha360 官方学习率 0.0421。 |
| 结果选择 | Feedback 将 IC、净超额 ARR 和 MDD 交给 LLM 生成 `Replace Best Result` 决策。 | AutoQuant Native 保留已有审批及候选保留规则。固定矩阵的 Common 结果独立保存。 |

[20 个 Alpha20 表达式与配置的逐项核验](../.runtime/qlib-clean-2026-12-01/source_protocol_audit.json) · [RD-Agent 初始模板](https://github.com/microsoft/RD-Agent/blob/4ccd7fcdf65d1041fc356f277cc2610762724bc8/rdagent/scenarios/qlib/experiment/factor_template/conf_baseline.yaml) · [RD-Agent 结合因子模板](https://github.com/microsoft/RD-Agent/blob/4ccd7fcdf65d1041fc356f277cc2610762724bc8/rdagent/scenarios/qlib/experiment/factor_template/conf_combined_factors.yaml) · [RD-Agent 合并与去重](https://github.com/microsoft/RD-Agent/blob/4ccd7fcdf65d1041fc356f277cc2610762724bc8/rdagent/scenarios/qlib/developer/factor_runner.py) · [AutoQuant Alpha20 配置](../backend/configs/benchmark/rd_agent_factor.yaml)

Common 和官方 Profile 共用 Qlib `SignalRecord`、`SigAnaRecord`、`PortAnaRecord`。组合结果读取扣除基准和交易成本的三个 Recorder 字段。Qlib v0.9.7 实际日频系数为 238，风险累积使用 `sum`。附加 CR 为 `ARR / abs(MDD)`，当 MDD 缺失或为零时留空。AutoQuant 应用层的绝对复利收益只属于应用结果。论文的主要组间比较使用 Common，不合并不同原生反馈的结果。 [Qlib Evaluation](https://github.com/microsoft/qlib/blob/v0.9.7/qlib/contrib/evaluate.py) · [固定 Common Profile](../backend/configs/benchmark/rd_agent_common.yaml)

论文表 1 的历史参照为 R&D-Factor GPT-4o 的 IC 0.0489、净超额 ARR 14.61%、MDD -7.50%，以及 o3-mini 的 IC 0.0497、净超额 ARR 11.84%、MDD -9.10%。这些数字对应论文的数据、模型服务和研究运行。 [论文表 1](https://arxiv.org/html/2505.15155)

## RD-Agent 安装与共享输入

Windows 独立环境为 `external/RD-Agent/.venv`。实装 Python 3.12.12、RD-Agent 0.7.0、PyQLib 0.9.7、LightGBM 4.7.0、NumPy 1.26.4、Pandas 2.3.3、PyArrow 25.0.1、LiteLLM 1.72.4。Windows 的 `fin_factor --help` 成功，Docker SDK 无法访问本地 daemon。WSL 2 的 `Ubuntu-FOC` 可访问 Docker Engine 29.1.3。 [Windows 实装依赖](../external/RD-Agent/installed-versions.txt)

WSL 独立虚拟环境位于 `~/.local/share/autoquant-rd-agent/0.7.0`，实装 Python 3.10.12、RD-Agent 0.7.0、PyQLib 0.9.7、LightGBM 4.7.0、NumPy 1.26.4、Pandas 2.3.3、PyArrow 25.0.1、LiteLLM 1.72.4、ONNX Runtime 1.23.2。CLI Help 核对到 `--all_duration`，实际入口解析至固定 Git 工作副本，Docker SDK 握手和启动计划均通过。 [WSL 实装依赖](../external/RD-Agent/installed-versions-wsl.txt) · [入口核验](../.runtime/qlib-clean-2026-12-01/rd-agent-wsl-install-linux-verified.log) · [WSL 启动计划](../.runtime/qlib-clean-2026-12-01/rd-agent-wsl-plan.json)

本机已有 CPU 镜像中的 30 个 Qlib 源文件与上游不符。已在独立镜像 `autoquant-rd-agent-qlib:3e72593` 中安装 RD-Agent Dockerfile 固定的 Qlib 源码 `3e72593b8c985f01979bebcf646658002ac43b00`，复查 232 个源文件均一致。该镜像实装 Python 3.10.22、PyQLib 0.9.6.99、LightGBM 4.7.0、NumPy 1.26.4、Pandas 2.2.3。禁用网络的容器通过原生 Qlib 读取了回测结尾附近的四天 SH000300 行情，确认共享目录的 Docker 挂载为只读，且交易日历哈希与主机一致。CPU 镜像的基础系统和依赖版本与上游 CUDA 镜像有差异。 CPU 构建定义（已归档入口） · [镜像复验](../.runtime/qlib-clean-2026-12-01/rd-agent-native-image-verified.json) · [只读挂载收据](../.runtime/qlib-clean-2026-12-01/rd-agent-wsl-mount.json) · [上游 Dockerfile](https://github.com/microsoft/RD-Agent/blob/4ccd7fcdf65d1041fc356f277cc2610762724bc8/rdagent/scenarios/qlib/docker/Dockerfile)

已生成因子编写接口需要的 `daily_pv.h5`，它从同一快照投影 CSI300 历史范围相关标的的公开六字段。正式定义范围为 2007-10-08 至 2020-08-04，完整投影 1,945,459 行，调试投影 46,020 行。独立 HDF 是用于因子生成的受限投影，评估继续用原始 Qlib 数据。上游的默认生成器使用全市场并从 2008-12-29 开始，本项目选择让两边共享明确的研究范围及预热。未生成专有基本面字段。 [输入投影凭证](../.runtime/rd-agent-factor-input-2026-12-01/projection.json) · [上游生成器](https://github.com/microsoft/RD-Agent/blob/4ccd7fcdf65d1041fc356f277cc2610762724bc8/rdagent/scenarios/qlib/experiment/factor_data_template/generate.py)

兼容补丁接通只读挂载、显式 API 参数、日志脱敏、使用量采集及实验计时。原生因子生成、CoSTEER 和最优因子选择沿用 RD-Agent。Qlib Docker 卷目标为 `/root/.qlib/qlib_data/cn_data`，模式为 `ro`。AutoQuant 正式计划已离线核对全量数据指纹。 [集成补丁](../benchmarks/factor_research_v2/rd-agent-overlay.patch) · WSL 启动脚本（已归档入口） · [AutoQuant 配置核验](../.runtime/qlib-clean-2026-12-01/autoquant_formal_config_verified.json)

## DeepSeek 配置

两边准备配置指向 `deepseek-flash`、`https://api.deepseek.com`、temperature .2、输出上限 8192、关闭 thinking。AutoQuant Director 使用 Anthropic-compatible 路径，领域模块使用 Chat Completions 路径，Hypothesis、Reflection 和 Report 都读取统一的模型配置。RD-Agent 的旧 LiteLLM 通过 OpenAI-compatible 路径调用。DeepSeek 官方当前列出的模型版本为 DeepSeek-V4.1-Flash-1017，正式运行以响应返回的模型为准。两边保留已返回的 Token 数及缓存命中信息。DeepSeek 按忙闲时段和缓存命中分别计费，LiteLLM 费用字段可能缺失或与账单有差异。实际 USD 费用可在重复聚合时从供应商账单录入，静态结果没有付费请求。 AutoQuant 示例（已归档入口） · RD-Agent 示例（已归档入口） · [DeepSeek API 模型与定价](https://api-docs.deepseek.com/quick_start/pricing/)

普通 `fin_factor` 使用 CoSTEER V2。其知识图的向量计算会调用独立 Embedding 后端，默认 `text-embedding-3-small`。固定版本的 PDF 入口也依赖嵌入。正式聊天端点只负责 DeepSeek Chat，向量使用下文的本地模型配置。 [CoSTEER V2 实现](https://github.com/microsoft/RD-Agent/blob/4ccd7fcdf65d1041fc356f277cc2610762724bc8/rdagent/components/coder/CoSTEER/knowledge_management.py) · [向量后端](https://github.com/microsoft/RD-Agent/blob/4ccd7fcdf65d1041fc356f277cc2610762724bc8/rdagent/components/knowledge_management/vector_base.py)

已下载并校验本地 Embedding 方案的 Qdrant BGE-small-en-v1.5 ONNX 文件和 tokenizer，固定提交 `aa8f8b060edb00e03bfdd08813a2949946c8ba55`。未来启用后可在 CPU 本地计算 CoSTEER 的向量，无额外 Embedding 服务密钥。该向量模型与 RD-Agent 默认模型不同，需随正式结果披露。本轮未执行模型推理。 [本地权重清单](../.runtime/rd-agent-embedding/embedding_manifest.json) · [上游权重](https://huggingface.co/Qdrant/bge-small-en-v1.5-onnx-Q/tree/aa8f8b060edb00e03bfdd08813a2949946c8ba55)

## 静态 Baseline 成绩

| Method | IC | ICIR | Rank IC | Rank ICIR | ARR | IR | MDD | CR |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Alpha20 | 0.030119 | 0.253310 | 0.033311 | 0.276012 | 4.7159% | 0.529095 | -15.4842% | 0.304564 |
| Alpha158 | 0.045555 | 0.357698 | 0.047659 | 0.382403 | 10.8695% | 1.199862 | -8.9239% | 1.218019 |
| Alpha360 | 0.043806 | 0.343220 | 0.043376 | 0.352351 | 6.3863% | 0.703042 | -11.0468% | 0.578109 |
| RD-Agent | PENDING | PENDING | PENDING | PENDING | PENDING | PENDING | PENDING | PENDING |
| AutoQuant | PENDING | PENDING | PENDING | PENDING | PENDING | PENDING | PENDING | PENDING |

三个 Common 运行均使用 LightGBM Seed 42。B1、B2 与 B0 的 train、valid、test 在 raw、infer、learn 的样本索引与标签指纹均一致。用时分别为 B0 546.25 秒、B1 491.77 秒、B2 522.22 秒。B0、B1 使用 1 个 Qlib 加载工作进程，B2 使用 3 个，LightGBM 均为 20 线程。 [B0](../runs/rd-agent-static-2026-12-01/B0/result.json) · [B1](../runs/rd-agent-static-2026-12-01/B1/result.json) · [B2](../runs/rd-agent-static-2026-12-01/B2/result.json) · [静态基准聚合](../runs/rd-agent-static-2026-12-01/summary.json)

## 官方 Qlib 双路径一致性

B3、B4 各有 Native 和 AutoQuant 两个独立 Recorder。核验表达式和列顺序、三分段 raw/infer/learn 样本与特征／标签指纹、实际 LightGBM 参数及最佳轮次、逐日预测、IC、Rank IC、组合持仓、日收益、费用和官方七指标。浮点比较使用 `rtol=1e-10` 与 `atol=1e-12`，另报告首个差异。Alpha158 首轮逐层通过，Native 与 AutoQuant 用时 146.64、149.33 秒。 [B3 Native](../runs/rd-agent-static-2026-12-01/B3-native/result.json) · [B3 AutoQuant](../runs/rd-agent-static-2026-12-01/B3-autoquant/result.json)

Alpha360 首轮预测值逐项完全相同，组合从 2017-06-07 开始分歧。前一日有 5 只持仓股票同分，其中 `SZ002456` 只留在 AutoQuant 的当日收盘持仓。Qlib 的持仓标的列表由 Python 集合生成，TopkDropout 对相同预测值的处理会受到这个排列影响。首轮的净超额 ARR 为 Native 4.3798%、AutoQuant 4.9047%。保留原始 Recorder 和差异，并为同配置复验的两个进程及其子进程显式设置 `PYTHONHASHSEED=42`。 [首次差异](../.runtime/qlib-clean-2026-12-01/alpha360-original-divergence.json) · [首轮 Native](../runs/rd-agent-static-2026-12-01/B4-native/result.json) · [首轮 AutoQuant](../runs/rd-agent-static-2026-12-01/B4-autoquant/result.json) · [Qlib Position](https://github.com/microsoft/qlib/blob/v0.9.7/qlib/backtest/position.py) · [Qlib TopkDropout](https://github.com/microsoft/qlib/blob/v0.9.7/qlib/contrib/strategy/signal_strategy.py)

Alpha360 完整复验耗时为 Native 344.39 秒和 AutoQuant 387.47 秒，20 项全部通过，净超额 ARR 均为 4.3798%。静态入口此后固定 Python 哈希种子。官方 Profile 的七个原始指标来自 Recorder，CR 使用同一公式补算。 [B4 Native 复验](../runs/rd-agent-static-hash42-native-2026-12-01/B4-native/result.json) · [B4 AutoQuant 复验](../runs/rd-agent-static-hash42-2026-12-01/B4-autoquant/result.json) · [最终逐层比较和 Recorder 索引](../runs/rd-agent-static-2026-12-01/summary.json)

| 官方 Profile | IC | ICIR | Rank IC | Rank ICIR | ARR | IR | MDD | CR |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| B3 Alpha158 | 0.045555 | 0.357698 | 0.047659 | 0.382403 | 10.8695% | 1.199862 | -8.9239% | 1.218019 |
| B4 Alpha360 | 0.041290 | 0.315072 | 0.051422 | 0.413148 | 4.3798% | 0.609954 | -6.1845% | 0.708187 |

逐一检查最终七份 Recorder 的持仓及实际成交。两类数据警告各有 10 和 915 个标的日记录，均无上一交易日收盘持仓、当天收盘持仓或非零成交。因此这些标的在警告日未进入已观测组合的估值。行情与交易日期原样保留。 [异常影响清单](../runs/rd-agent-static-2026-12-01/summary.json)

## 离线回归

官方 Qlib 和 Headless CLI 测试为 21 项通过、1 项跳过。数据准备、诊断、评估反思和 DeepSeek HTTP 模拟测试为 60 项通过、2 项跳过。哈希种子和费用字段的改动后复跑 Headless CLI 与 DeepSeek 测试，52 项通过、1 项跳过。已用实际默认路径离线确认 AutoQuant 股票池为 CSI300，可列出 CSI300、CSI500、all 和 10 个公开字段。现有 `fingerprint` 命令独立复算得到同一个全量原始指纹。空循环验证了 RD-Agent 的六小时预算在初始化前开始，且 API 等待不会延长截止时间。 [计时验证](../.runtime/qlib-clean-2026-12-01/rd-agent-clock-smoke/benchmark_budget.json)

## 正式运行入口与待解决事项

从仓库根运行静态基准及聚合。

```powershell
.venv/Scripts/python.exe scripts/benchmark_static.py --output-dir runs/rd-agent-static-repeat01
.venv/Scripts/python.exe scripts/benchmark_results.py runs/rd-agent-static-repeat01
./scripts/rd_agent_benchmark.ps1 -RunName rd-01
```

需要复算本次包含独立 B4 复验目录的最终比较时，传入相应运行根目录。

```powershell
.venv/Scripts/python.exe scripts/benchmark_results.py runs/rd-agent-static-2026-12-01 --alpha360-native-root runs/rd-agent-static-hash42-native-2026-12-01 --alpha360-autoquant-root runs/rd-agent-static-hash42-2026-12-01
```

从 `backend` 使用以下命令复查数据。省略 `--readiness-mode` 时按 strict 审计，CSI300 加 `--readiness-mode qlib_native_compatible` 可复查本次固定快照的警告。CSI500 将 `--market csi300` 改为 `--market csi500`，继续用 strict。

```powershell
python -m app.cli check-qlib-data --profile qlib_alpha158_lightgbm --market csi300 --dataset-root '../datasets/stock/qlib_cn' --layout native --data-source community --dataset-version chenditc-2026-12-01
```

Common 的正式重复结果统一存入 `runs/common/<方法>/<Run>`。用 `scripts/benchmark_results.py runs/common --agent-repeats` 汇总所有运行的状态、均值和样本标准差。可在每个运行目录提供 `billing.json`，填写供应商账单中归属于该运行的 `api_cost_usd` 及 `source` 为 `provider_statement`。缺失账单的运行记为空。RD-Agent 冻结结果如果带两级 `feature` 列名，可在独立 RD-Agent 环境下使用转换脚本转为 Common 支持的平面 CSV 和元数据。 冻结矩阵转换（已归档入口）

未来的 RD-Agent Native 从 WSL 使用以下入口。计划模式校验快照与输入清单，并打印运行设置。正式预算及资源条件确认后，以 `--execute` 启动。AutoQuant Native 从仓库根使用 `./scripts/autoquant_factor_benchmark.ps1 -RunName aq-01` 检查计划，通过 `-Execute` 应用相同模型参数并启动。冻结结果用带来源元数据的因子矩阵交给 Common。 AutoQuant Native 启动脚本（已归档入口）

```bash
cd /mnt/d/important/hku/llm/auto_quant
bash scripts/rd_agent_benchmark_wsl.sh rd-01 --plan
```

正式启动时在 WSL 进程中设置 `LITELLM_CHAT_OPENAI_API_KEY`，在 AutoQuant 的 PowerShell 进程中设置 `DEEPSEEK_API_KEY`。两处使用相同账户的密钥和启动脚本内的固定模型参数。

```powershell
$env:PYTHONHASHSEED = '42'
python -m app.cli evaluate --profile rd_agent_common --official-pipeline --factor-set alpha20_plus_generated --features '<冻结新增矩阵.csv>' --factor-metadata '<来源.json>' --dataset-root '../datasets/stock/qlib_cn' --data-source community --dataset-version chenditc-2026-12-01 --readiness-mode qlib_native_compatible --seed 42 --audit-dataset --output-dir '../runs/common/autoquant/aq-01'
```

RD-Agent 的 Common 评价执行同一个命令，传入其冻结矩阵和来源 JSON，输出目录使用 `../runs/common/rd-agent/rd-01`。

正式实验预设五个独立 Run，保留全部结果、失败和资源消耗。统一计时规则为完成数据和配置预检后、创建研究运行时之前开始，只统计六小时截止前完成的研究结果。RD-Agent 的实验模式从构建 `FactorRDLoop` 前计时，关闭上游的 API 失败加时，并写出 `benchmark_budget.json`。AutoQuant 从运行清单标记的开始时间计时。RD-Agent 的原生检查发生在步骤边界，实际运行还需核对两边对截止时未完成步骤的处理、CPU／内存限额和并发。两边均应提供真实训练数、候选数、Token、费用和 wall-clock 记录。静态评估和输入投影没有调用模型。

Reflection、Control 和 Skills 确实存在。现有 Iteration 依赖 Reflection 产物，Experiment 与 Evaluation 依赖成对对照，Proposal 校验也要求具体 Skill。当前计划记录 w/o Reflection、w/o Control、w/o Skills 为待接线，未将流程中止或缺失产物包装为消融。现有 Agent 方法及 Stage 算法未修改。 正式计划（已归档入口）

原始 2017–2020 测试段供研究反馈。独立 Holdout 本次不运行。候选窗口为 2023–2024 两个完整交易年。正式研究前应验证两边生成代码和数据工具只能读取反馈范围及标签尾部，并记录隔离测试。评估时先冻结因子定义、模型训练窗口及运行指纹，再由独立进程读取 Holdout。研究阶段的只读权限只防写入，无法隔离快照后段的日期。
