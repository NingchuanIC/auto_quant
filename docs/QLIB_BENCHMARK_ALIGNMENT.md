# AutoQuant 官方 Qlib Benchmark 对齐

> 历史报告。报告状态以文内日期为准。当前入口及各阶段结果见 [Benchmark 汇总](FACTOR_RESEARCH_BENCHMARK_V2.md)。

## 验证状态

| 状态 | 范围 |
| --- | --- |
| SOURCE ALIGNED | 两份 Microsoft 原始 YAML、Qlib v0.9.7 源码默认值、原生训练和评估调用 |
| FIXTURE VERIFIED | 合成行情上的 Native 与 AutoQuant 逐层一致性、官方指标、字段优先读入和因子矩阵对齐。测试结果见下文。 |
| REAL DATA VERIFIED | PENDING。工作区未提供真实行情或可核验的原始 Benchmark 数据。 |
| NOT VERIFIED | 官方历史成绩、当前社区数据包的覆盖率及复权口径、真实候选因子的收益、全量运行性能、当前环境的 Parquet 读入。 |

## 官方来源与指纹

配置固定为 Microsoft Qlib **v0.9.7**，commit `da920b7f954f48ab1bb64117c976710de198373e`，运行时要求 `pyqlib==0.9.7`。下表是从该 commit 下载的原始文件字节的 SHA-256。CLI 每次加载时校验该指纹。 [官方 commit](https://github.com/microsoft/qlib/commit/da920b7f954f48ab1bb64117c976710de198373e)

| Profile | 原始文件及 SHA-256 |
| --- | --- |
| [qlib_alpha158_lightgbm](../backend/configs/benchmark/qlib_alpha158_lightgbm.yaml) | [本地原始 YAML](../backend/configs/benchmark/upstream/qlib-v0.9.7/workflow_config_lightgbm_Alpha158.yaml) · [Microsoft 原始文件](https://raw.githubusercontent.com/microsoft/qlib/da920b7f954f48ab1bb64117c976710de198373e/examples/benchmarks/LightGBM/workflow_config_lightgbm_Alpha158.yaml) · `0cbe1f729f43a2b8cd735759e6244c2e9f8db967555bfe24a7143fce4605d680` |
| [qlib_alpha360_lightgbm](../backend/configs/benchmark/qlib_alpha360_lightgbm.yaml) | [本地原始 YAML](../backend/configs/benchmark/upstream/qlib-v0.9.7/workflow_config_lightgbm_Alpha360.yaml) · [Microsoft 原始文件](https://raw.githubusercontent.com/microsoft/qlib/da920b7f954f48ab1bb64117c976710de198373e/examples/benchmarks/LightGBM/workflow_config_lightgbm_Alpha360.yaml) · `84cf98f54703ae9bc5257e2a0c07ff6307712ec40266c83ee45cbc28149b6a08` |

## 实际生效的协议

| 项目 | Alpha158 | Alpha360 | 生效依据 |
| --- | --- | --- | --- |
| 区域、训练市场、基准、频率 | `cn` / `csi300` / `SH000300` / `day` | 同左 | 官方 YAML、Handler 和 Exchange |
| 数据集与因子 | `DatasetH(Alpha158)`，158 列原生顺序 | `DatasetH(Alpha360)`，360 列原生顺序 | [handler.py](https://github.com/microsoft/qlib/blob/v0.9.7/qlib/contrib/data/handler.py)、[loader.py](https://github.com/microsoft/qlib/blob/v0.9.7/qlib/contrib/data/loader.py) |
| Handler 全区间 | 2008-01-01 至 2020-08-01 | 同左 | 官方 YAML |
| Train / Processor Fit | 2008-01-01 至 2014-12-31 | 同左 | 官方 YAML |
| Valid | 2015-01-01 至 2016-12-31 | 同左 | 官方 YAML |
| Test | 2017-01-01 至 2020-08-01 | 同左 | 官方 YAML |
| 原始标签 | `Ref($close,-2)/Ref($close,-1)-1`，`LABEL0` | 同一表达式，YAML 显式给出 | Handler 默认值及官方 YAML |
| Infer / Learn | `[]` / `DropnaLabel` → `CSZScoreNorm(label, method=zscore)` | YAML 显式 `[]` / `DropnaLabel` → `CSRankNorm(label)` | [handler.py](https://github.com/microsoft/qlib/blob/v0.9.7/qlib/contrib/data/handler.py)、[processor.py](https://github.com/microsoft/qlib/blob/v0.9.7/qlib/data/dataset/processor.py) |
| 数据处理模式 | `PTYPE_A`，learn 从 infer 数据追加处理 | 同左，由 `DataHandlerLP` 提供 | [DataHandlerLP](https://github.com/microsoft/qlib/blob/v0.9.7/qlib/data/dataset/handler.py) |
| LightGBM 学习率 | `0.2` | `0.0421` | 官方 YAML |
| LightGBM 其余 YAML 参数 | `loss=mse`、`colsample_bytree=0.8879`、`subsample=0.8789`、`lambda_l1=205.6999`、`lambda_l2=580.9768`、`max_depth=8`、`num_leaves=210`、`num_threads=20` | 同左 | 官方 YAML |
| LightGBM 类默认值 | `objective=mse`、`verbosity=-1`、`num_boost_round=1000`、`early_stopping_rounds=50` | 同左 | [LGBModel](https://github.com/microsoft/qlib/blob/v0.9.7/qlib/contrib/model/gbdt.py) |
| 随机种子 | YAML 未指定，直接继承库默认值。CLI 显式 `--seed` 时写入 LightGBM kwargs 和结果清单。 | 同左 | 官方 YAML 和运行清单 |

LightGBM 的 train/valid 读取 `DK_L`，预测读取 `DK_I`，`SignalRecord` 为测试段保存 `DK_R` 标签。处理器只在学习数据中移除缺失标签，原生特征缺失值进入 LightGBM。日期切分沿用官方边界，原始标签表达式仍可读取切分边界之后的行情。原有 AutoQuant 研究路径的 RobustZScoreNorm、Fillna 和边界处理沿用各自协议。 [模型](https://github.com/microsoft/qlib/blob/v0.9.7/qlib/contrib/model/gbdt.py) · [Recorder](https://github.com/microsoft/qlib/blob/v0.9.7/qlib/workflow/record_temp.py)

| 组合设置 | 官方路径实际使用 |
| --- | --- |
| 策略 | `TopkDropoutStrategy`，`topk=50`、`n_drop=5`、`risk_degree=0.95`、`method_buy=top`、`method_sell=bottom`、`hold_thresh=1` |
| 执行器 | `PortAnaRecord` 创建 `SimulatorExecutor`，`time_per_step=day`、`generate_portfolio_metrics=True`，串行处理订单 |
| 信号滞后 | `get_step_time(trade_step, shift=1)`。策略在交易日使用前一交易步的信号。 |
| 账户和成交 | 初始现金 `100000000`、基准 `SH000300`、`deal_price=close`、`open_cost=0.0005`、`close_cost=0.0015`、`min_cost=5` |
| 交易单位 | CN 默认 100 股，Qlib 用 `$factor` 换算复权数量。若交易所某行有 `$close` 但缺少 `$factor`，Qlib 切换到复权价成交模式并关闭交易单位取整。 |
| 涨跌停 | `$change >= 0.095` 限买，`$change <= -0.095` 限卖。策略默认 `forbid_all_trade_at_limit=True`，在上下限任一被触发时阻止该标的订单。 |
| 停牌 | Exchange 将该步缺失 `$close` 或无行情的标的视作停牌。策略默认 `only_tradable=False`，排序时仍可考虑这些标的，实际下单受 Exchange 检查。 |
| Exchange Universe | `get_exchange(codes="all")`，读取 `all.txt` 历史区间和交易所字段。模型和信号仍使用 `csi300` 样本。 |
| 回测边界 | YAML 显式给出 2017-01-01 至 2020-08-01。Qlib 日历取首个不早于开始的交易日和最后一个不晚于结束的交易日，包含两端。若有 `day_future.txt`，执行器通过 `future=True` 读取它。 |

[策略](https://github.com/microsoft/qlib/blob/v0.9.7/qlib/contrib/strategy/signal_strategy.py) · [Exchange](https://github.com/microsoft/qlib/blob/v0.9.7/qlib/backtest/exchange.py) · [Backtest 入口](https://github.com/microsoft/qlib/blob/v0.9.7/qlib/backtest/__init__.py) · [交易日历](https://github.com/microsoft/qlib/blob/v0.9.7/qlib/backtest/utils.py) · [日历边界](https://github.com/microsoft/qlib/blob/v0.9.7/qlib/data/data.py) · [CN 默认值](https://github.com/microsoft/qlib/blob/v0.9.7/qlib/config.py)

## 官方七项指标

| 输出 | Qlib Recorder key |
| --- | --- |
| IC | `IC` |
| ICIR | `ICIR` |
| Rank IC | `Rank IC` |
| Rank ICIR | `Rank ICIR` |
| ARR | `1day.excess_return_with_cost.annualized_return` |
| IR | `1day.excess_return_with_cost.information_ratio` |
| MDD | `1day.excess_return_with_cost.max_drawdown` |

`SignalRecord` 保存预测和原始标签，`SigAnaRecord` 计算每天的 Pearson IC 和 Spearman Rank IC，ICIR 分别取日序列均值除以样本标准差。YAML 的 `ann_scaler=252` 用于关闭状态的 long-short 分析。三个组合指标使用 `PortAnaRecord` 的 `return - bench - cost`，由原生日频 `risk_analysis` 使用 **238 日**和 **sum** 模式。MDD 保留原生符号。CR 仍是 RD-Agent 扩展，原有应用指标继续通过原有接口提供。 [Recorder](https://github.com/microsoft/qlib/blob/v0.9.7/qlib/workflow/record_temp.py) · [IC 实现](https://github.com/microsoft/qlib/blob/v0.9.7/qlib/contrib/eva/alpha.py) · [risk_analysis](https://github.com/microsoft/qlib/blob/v0.9.7/qlib/contrib/evaluate.py)

## 数据准备与只读检查

| 数据来源 | 标识及用途 |
| --- | --- |
| 官方原始 Benchmark 数据 | `--data-source original`。需要归档版本或校验和、历史成分和复权来源才能核验。官方 Benchmark README 的结果来自其既有数据与运行设置。 [Benchmark README](https://github.com/microsoft/qlib/blob/v0.9.7/examples/benchmarks/README.md) |
| 官方 README 推荐的社区数据 | `--data-source community`。v0.9.7 README 标明原数据下载暂时禁用，并指向 chenditc。为实验固定 release 和校验和。 [Qlib 数据准备](https://github.com/microsoft/qlib/blob/v0.9.7/README.md#data-preparation) · [社区 releases](https://github.com/chenditc/investment_data/releases) |
| 用户自建行情 | `--data-source user`。用 `--dataset-version` 标记供应商、快照或数据版本，另行保存复权、停牌和历史成分的生成依据。 |

原生目录包含 `calendars/day.txt`、`instruments/{csi300,all}.txt`、`features/<instrument>/<field>.day.bin`。AutoQuant 目录把日历和成分放在 `qlib_cn/`，把行情放在同级 `features/<field>.day/<instrument>.bin`。传入包含 `qlib_cn` 和 `features` 的父目录，或日历、成分与字段优先 `features` 同级的目录。CLI 会自动识别，或者用 `--layout native` / `--layout field-first` 指定，适配层只读两种现有格式。

从 `backend` 目录、使用项目虚拟环境运行。

```powershell
python -m app.cli check-qlib-data --profile qlib_alpha158_lightgbm --dataset-root '..\datasets\stock\qlib_cn' --data-source user --dataset-version cn_snapshot_01
python -m app.cli evaluate --profile qlib_alpha158_lightgbm --native-qlib --dataset-root '..\datasets\stock\qlib_cn' --output-dir 'runs\qlib-native'
python -m app.cli evaluate --profile qlib_alpha360_lightgbm --official-pipeline --dataset-root '..\datasets\stock\qlib_cn' --output-dir 'runs\qlib-alpha360'
```

检查命令返回 JSON，必需数据缺失时退出码为 2。检查覆盖日历排序、两份历史成分在适用区间的覆盖、SH000300 收盘价、CSI300 的 OHLCV 和 VWAP、`all` 在回测区间所需的 close/change/factor/volume、二进制偏移和数值、逐字段缺失率、60 个前置交易日、两日标签后续交易日及实际收盘价覆盖。60 日来自因子表达式的最长 `Ref` 窗口。复权因子存在性、正值和可成交报价可以检查，复权公式及成分历史的真实性依赖数据来源。检查不会下载数据，也不会修改行情。起止前后的缺失会反映在 `dataset_readiness.json`。其中 `source_verified` 表示是否核验来源，数据来源和版本参数仅是声明。

数据 SHA-256 基于日历、成分和评估所需行情文件内容。两种目录布局在内容一致时生成同一指纹。运行期间应使用固定快照，二进制行情不复制进 Recorder。来源变动、社区快照与原始历史样本差别均可能改变结果。

## 运行产物

- `--native-qlib` 把官方任务交给 `qlib.model.trainer.task_train`，依次运行三个官方 Record；默认只覆盖数据 URI 和 Recorder 路径。字段优先行情通过只读 Feature Provider 接入，显式种子属于运行约定。 [Qlib trainer](https://github.com/microsoft/qlib/blob/v0.9.7/qlib/model/trainer.py)
- `--official-pipeline` 由 AutoQuant Experiment worker 执行原生训练与 SignalRecord，再由 Evaluation worker 用同一 Recorder 运行原有 SigAnaRecord 和 PortAnaRecord。训练 Recorder 持久化后直接按 ID 载入，避免跨进程重复写入 MLflow 的命令行参数。
- 本地 `mlruns/` 保留完整原生 Recorder，含 `params.pkl`、`dataset`、`task`、预测、原始标签、每日 IC/Rank IC、持仓、组合报表和分析文件。`result.json` 记录运行状态、Recorder ID、依赖版本、模型参数和官方七项指标。目录还提供原始及生效 YAML、数据检查结果和运行日志。AutoQuant 模式额外保存 `dataset_receipt.json`。
- 两个入口均无需 API Key，且不初始化 Research Director 或 Web。既有 `research`、`benchmark` 和 `evaluate --run` 使用各自原有协议。

## 统一因子评价

对照和实验使用**同一个 Profile**和**同一行情快照**。例如使用 Alpha158 Profile 评价 Alpha360 因子时，仅更换特征矩阵。标签处理、时间切分、LightGBM 配置和组合策略继续使用所选 Alpha158 Profile。独立运行 Alpha360 官方 Profile 用于其自身协议。

| `--factor-set` | 输入 |
| --- | --- |
| `alpha158` | 原生 158 列。如果选了 Alpha360 协议，将其按同一矩阵对齐规则接入。 |
| `alpha360` | 原生 360 列。如果选了 Alpha158 协议，将其按同一矩阵对齐规则接入。 |
| `rd_agent_alpha20` | 读取已有 RD-Agent Profile 的 Alpha20 表达式，经 Qlib 计算后对齐。 |
| `rd_agent_generated` | 预计算 CSV 或 Parquet。 |
| `autoquant_generated` | 预计算 CSV 或 Parquet。 |
| `alpha158_plus_autoquant` | 在 Alpha158 协议的原生 158 列后追加预计算因子。 |

CSV 需要 UTF-8 编码和 `datetime,instrument` 两列，日期使用 `YYYY-MM-DD`。Parquet 使用同名两级索引。因子列名和样本键必须唯一，因子允许 NaN。元数据示例见下，`dataset_sha256` 可选，传入时和就绪报告比对。矩阵及元数据的 SHA-256 会写入生效配置，worker 加载时再次检查。

```json
{"source":"autoquant-offline","factors":{"my_factor":{"description":"generated offline"}}}
```

合成测试使用 CSV。当前环境的 PyArrow 26.0.1 要求 NumPy 2.0 及以上，项目环境使用 NumPy 1.26.4。Parquet 需要可用的兼容读取引擎。

矩阵适配器按日期与标的左对齐官方 Handler 的行，再进入同一处理与评估流程。缺失值原样保留。追加模式遇到重名会报错。对齐报告记录匹配、缺失、超出范围的行及每段每因子的覆盖率。结果同时保存 train/valid/test 各自 raw/infer/learn 的样本和标签指纹。加上 `--compare-to` 可核对对照组的协议、行情指纹、依赖、种子、实际模型参数及每段的样本和标签。

```powershell
python -m app.cli evaluate --official-pipeline --profile qlib_alpha158_lightgbm --dataset-root '..\datasets\stock\qlib_cn' --seed 42 --output-dir 'runs\control'
python -m app.cli evaluate --official-pipeline --profile qlib_alpha158_lightgbm --dataset-root '..\datasets\stock\qlib_cn' --seed 42 --factor-set alpha158_plus_autoquant --features 'factors.csv' --factor-metadata 'factors.json' --compare-to 'runs\control' --output-dir 'runs\combined'
```

候选矩阵必须自行保证各行的时点可得性。对齐检查验证数据兼容性与样本一致性。候选值的生成逻辑、信息时间戳及因子稳健性需要独立验证。

## 一致性夹具与回归检查

[一致性测试](../backend/tests/test_official_qlib.py) 用包含动态成分、缺失特征、停牌及涨停状态的合成日行情分别运行两条路径。夹具缩短训练和测试日期，使用 1 个数据 worker、1 个 LightGBM 线程、种子 913、30 轮和 6 轮早停，以及 5 个持仓和每日最多替换 2 个标的。夹具记录器专门捕获训练使用的数据表，官方 Native CLI 默认只有三种原生 Record。夹具只用于行为比对。

断言按加载器表达式和列顺序、各段 raw/infer/learn 的特征和标签、索引及缺失掩码、实际 LightGBM 参数、预测和原始标签、每日 IC/Rank IC、持仓、每日收益与成本、最终指标的顺序执行。索引、列顺序、类型、缺失掩码、持仓标的和参数严格相等，浮点容差为 `rtol=1e-10` / `atol=1e-12`。失败信息标识首个不一致的阶段。测试另用原生 `risk_analysis` 核对三项组合指标，并用夹具日收益检验 238 日年化。

| 检查 | 结果 |
| --- | --- |
| 官方源码与 YAML | 两份原始文件 SHA-256 校验通过，运行时版本为 0.9.7 |
| Native 与 AutoQuant | Alpha158 与 Alpha360 逐层比对通过，Qlib 七项指标一致 |
| 数据与因子接入 | 六类因子接入检查通过，Alpha158 加生成因子的训练与回测及对照组样本指纹通过 |
| 字段优先行情 | 就绪检查和 Native CLI 通过。复测包含负例和显式种子，共 2 项通过。 |
| 现有 CLI 与后端 | 完整后端回归 444 项通过，6 项跳过 |
| Web UI | 19 个测试文件，68 项通过 |

真实数据复现 **PENDING**。官方 README 的成绩是既有实验结果，需取得相同历史数据、记录依赖和实验种子后才能验证数值复现。没有运行长时 Benchmark、生成新因子或调用 LLM。
