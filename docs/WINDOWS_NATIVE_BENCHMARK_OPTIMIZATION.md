# Windows 原生量化研究性能核验

> 历史报告。报告状态以文内日期为准。当前入口及各阶段结果见 [Benchmark 汇总](FACTOR_RESEARCH_BENCHMARK_V2.md)。

2026-12-02，北京时间。发布状态为**原生可信计算与离线开发验证可用，正式双方法研究仍有隔离阻塞**。沿用 chenditc/investment_data 2026-12-01、Seed 42、CSI300 和 Alpha20。此次没有调用付费模型、运行正式任务、重算独立 Holdout、重启 Web 或提交 Git。

## 结论与测量范围

第一次 D001 的主要可观测损失发生在构造数据集和重复构造失败的 control。AutoQuant 第一次加载耗时 1,223.87 秒，重试又用 1,129.56 秒，二者合计占 45 分钟预算的 87.2%。同样的历史实验输入在 Windows NTFS 上，CPU-8 的 control 加载 36.40 秒、拟合 1.28 秒。修复 Recorder 初始化、在组间共享基础特征后，CPU-8 的成对训练和回测由 211.27 秒降至 172.38 秒（18.4%）。模型和回测窗口均保持原设置。12 个逻辑处理器、12 个训练线程和 2 个 Qlib workers 是实测最快的未缓存 CPU 配置。

AutoQuant 通过原生 HeadlessResearchRunner 在 517.35 秒内完成三个有反馈衔接的 mock 研究回合。累计 **3 次成对评价、5 次实际拟合、1 个接受、2 个拒绝**。这批结果验证了工程路径和开销。它们没有衡量真实 LLM 的提案质量、完整自主研究时间分布或独立样本收益。[三轮原始记录](../runs/hypothesis_benchmark/native-mock-verified/methods/autoquant/D002/seed-42/research/progress.csv)

## 机器、环境和数据

| 项目 | 实测 |
| --- | --- |
| CPU、内存 | Intel i9-12900HX，16 个物理核、24 个逻辑处理器。RAM 16,895,352,832 字节，发现阶段可用 2,807,009,280 字节。 |
| 显卡 | GeForce RTX 4060 Laptop，8,188 MiB，驱动 596.36。nvidia-smi 显示驱动支持 CUDA 13.2。未发现标准路径或 PATH 上的 nvcc，已装 Toolkit 版本 UNKNOWN。 |
| OpenCL | NVIDIA 平台 0、设备 0；Intel UHD Graphics 770 平台 1、设备 0。GPU 实验显式固定 0/0。 |
| 主解释器 | D:/important/shengyuan/auto_agent/.conda-env，Python 3.12.16、pyqlib 0.9.7、LightGBM 4.7.0、NumPy 1.26.4、Pandas 2.3.3、PyArrow 25.0.1、MLflow 3.17.2、Torch 2.15.0+cpu。此环境无 PyTables、ONNX Runtime。 |
| 项目 .venv | Python 3.12.12，同版本 Qlib、LightGBM、NumPy、Pandas，PyArrow 26.0.1、MLflow 3.18。保留供 Web 使用。 |
| 其他 Conda | base 3.13.12；experiment 3.10.20，NumPy 2.2.6、Torch 2.11.0+cu126、LightGBM 4.7.0，无 Qlib。另有 waoowaoo-node、otc-build、industry-graph-agent、industry-graph-agents、pi-dev、ml_for_t_f、racing、agx-rl/.conda。 |
| 新增私有环境 | .runtime/native-perf/rd-env 和 gpu-env 均继承主 Conda。前者单独补齐 LiteLLM、PyTables 3.11.1、onnxruntime 及依赖。GPU 环境独立放置编译后的 LightGBM 4.7.0 DLL。opencl、boost-sdk 是工作区独立 Conda 前缀。安装清单见 [RD 安装日志](../.runtime/native-perf/rd-install.log)、[OpenCL 环境](../.runtime/native-perf/opencl/conda-meta/history)、[Boost 环境](../.runtime/native-perf/boost-sdk/conda-meta/history)。 |

统一行情入口为 datasets/stock/qlib_cn。计算使用已有 NTFS 研究快照 .runtime/rd-agent-final-alignment/research-stock/qlib_cn，SHA-256 为 daa82732be10ef51ab0d970bc0b802a535e7888323637f9df424be1edec5c3bc。日历在 2020-08-04 截止，提供计算末端标签所需缓冲；评价截止 2020-08-01，最后交易日 07-31。RD 复用研究 HDF 的 1,945,459 行，SHA-256 为 bbb9358f7d38dbb3af882ee0acc4279f8efd60a9738ff23ba41e3257d3d49182。两者均在原目录读取。启动时仍逐文件复核研究快照，每个独立任务承担该开销；没有复制行情或重建全量 HDF。

## 首次 D001 时间线

| 时间（北京） | 来源及实际进展 |
| --- | --- |
| RD 13:10:50–13:11:13 | 预算启动到首条 hypothesis checkpoint 约 23 秒，含启动及研究调用。 |
| RD 13:11:13–13:14:03 | proposal、编码与调试，留下 3 个候选和调试 HDF。各次编码、计算、排队的独占时长 UNKNOWN。 |
| RD 13:14:06–13:46:57 | 原生 benchmark_qrun_started 到 Alpha20 model/pred 产物约 32 分 51 秒。QlibFactorRunner 的 control 模板先加载 Alpha158 再 FilterCol 选 20 列。源码能确认额外读取，历史时钟无法把时间精确分摊到读取、拟合、预测。 |
| RD 13:46:57–13:55:50 | 下一里程碑是预算截止。没有 treatment 评价或 feedback checkpoint。停止处理后总计 2,711.01 秒。 |
| AQ 13:56:17–13:56:48 | 启动、创建 session、标题与初次 Director 调度。首个请求 13:56:26。 |
| AQ 13:56:48.196–13:57:01.444 | Hypothesis 阶段 13.25 秒，生成一个三日回报表达式。表达式和说明在同一制品，单独 coding/计算耗时 UNKNOWN。 |
| AQ 13:57:33.643–13:58:23.185 | preparation 49.54 秒。间隔包含 Director 读状态、读证据、预检、提案，不全属于 LLM 等待。 |
| AQ 13:58:44.173–14:19:18.241 | 首次实验 1,234.07 秒后因 Recorder 创建锁错误失败。Qlib 加载 1,223.867 秒，特征处理 0.836 秒。 |
| AQ 14:19:18.842–14:38:26.225 | 重试从头加载 1,129.562 秒、处理 0.867 秒；14:38:17 开始训练，约 14:38:23 已写模型，14:38:26 完成该组，best iteration 29。 |
| AQ 14:38:26–14:41:17 | Qlib 另记异步日志刷盘 29.849 秒，14:38:56 开始 treatment 构造。到期仍无完成的候选评价，总计 2,702.21 秒。 |

两方候选 backtest、Reflection、专业 Diagnostics 均无完成证据；容器启动、文件序列化、跨进程传输、RD 独占数据构造和模型预测时间均为 UNKNOWN。两个方法各实际用满 45 分钟，不能把删失的 treatment 乘二推算出一轮耗时。AQ 的 23 个请求起止跨度相加 68.593 秒，其中有重叠；RD 共 15 个成功请求。历史训练环境叠加了 WSL 的 /mnt/d、容器挂载、单 loader、4 CPU/5 GiB 和 20 个模型线程。因多项条件同时变化，不能单独识别 WSL、容器、冷缓存和线程争用各自贡献。[原始 Pilot 与 Recorder 索引](HYPOTHESIS_PILOT_D001.md)

### 为什么与日常 Web 研究不同

本机 .runtime/research-v2.sqlite3 最近三份 StagePreparation 使用 test250，训练 2017-09-25 至 2018-06-29，验证至 2018-09-28，反馈仅到 2019-04-26，基准分别含 4、4、20 个因子。Web 默认按已有原生数据、市场和可用日历选池与区间。历史 Benchmark 固定滚动 CSI300、2008–2014 训练、2015–2016 验证、2017 至 2020-08 反馈、Alpha20。共同使用 LightGBM；本实验保持学习率 0.2、深度 8、210 叶、最多 1,000 轮、early stopping 50 和原策略。历史 Web 的确切线程、各 session 缓存命中及“5 分钟”分位数 UNKNOWN。此前 headless 与 Web 共用研究阶段，但 headless 还执行数据指纹、预算、运行私有账本，重复发送工具输出，并把明确公式的提交绑定完整训练评价。样本增加有合理成本；重复整次加载和锁路径异常属于可修复损失。

## P0–P3 实验

同一冻结输入、候选 $close / Ref($close, 3) - 1、样本、标签、处理器、实际模型 Seed 和 PYTHONHASHSEED=42。顺序运行 control 和 treatment。CPU affinity 取 Windows 可用逻辑处理器列表的前 N 项；混合架构下这不等同于 N 个专用物理大核。CPU-4/8/native 分别用 4/8/12 LightGBM 线程，Qlib 分别为 2/1/2 workers。显卡实验统一用 CPU-8 的主机资源。下表单位秒，含两个 worker 的进程启动及落盘；benchmark agent 初始化和独立评分未计入该表。单次实测，会受页缓存与前台负载影响。[各配置原始日志与采样](../.runtime/native-perf/) · [逐 Recorder 对照](../.runtime/native-perf/audit.json)

| 阶段 | P0 Legacy，AQ | P1 原生 CPU-8 | P2 原生 GPU-8 | P3 优化 CPU-8 |
| --- | ---: | ---: | ---: | ---: |
| Data loading，control / treatment | 1223.867；重试 1129.562 / UNKNOWN | 36.401 / 42.575 | 36.784 / 35.565 | 40.748 / 0.015 |
| Feature processing，control / treatment | 0.836；重试 0.867 / UNKNOWN | 0.883 / 2.259 | 0.886 / 1.720 | 0.942 / 2.215 |
| Dataset construction 合计 | UNKNOWN | 82.13 | 74.97 | 43.94 |
| Control training | UNKNOWN | 1.28 | 6.27 | 1.40 |
| Treatment training | UNKNOWN | 1.34 | 6.34 | 1.40 |
| Prediction + 写入 | UNKNOWN | 0.77 | 0.64 | 0.77 |
| 信号分析 + 两组组合回测 | UNKNOWN | 107.89 | 97.93 | 107.03 |
| Total round，配对 worker | >2700，截尾 | 211.27 | 204.43 | 172.38 |
| Peak RAM，进程树 RSS GiB | UNKNOWN | 1.39 | 1.40 | 1.39 |
| Peak VRAM，适配器 MiB | UNKNOWN | UNKNOWN | 421 | UNKNOWN |

独占预测、独占交易撮合没有单独计时，均为 UNKNOWN。Dataset construction 包含 loading 和 processing，不能重复加总。P3 第一组同时读入基础字段及新增字段，第二组复用内存面板。RSS 为采样峰值，可重复计入共享页，亦不能还原分页次数。CPU 时间按进程树采样，已退出子进程可能漏计。

| 配置 | 两组训练 worker / 评价 worker（秒） | 合计秒 | 峰值 RSS GiB | 平均占用逻辑核约数 |
| --- | ---: | ---: | ---: | ---: |
| CPU-4 | 106.19 / 161.92 | 268.11 | 1.42 | 0.45 |
| CPU-8 | 96.68 / 114.59 | 211.27 | 1.39 | 1.03 |
| CPU-native | 75.43 / 91.34 | 166.77 | 1.41 | 0.75 |
| CPU-8 开缓存 | 58.59 / 113.79 | 172.38 | 1.39 | 1.06 |
| 同构建 CPU-8 | 96.38 / 109.28 | 205.66 | 1.39 | 1.00 |
| GPU 单精度 / 重跑 | 100.14 / 104.28；重跑 101.99 / 111.74 | 204.43 / 213.72 | 1.40 / 1.36 | 约 1 |
| GPU 双精度 | 102.79 / 110.85 | 213.63 | 1.40 | 0.99 |

## GPU 与数值验收

现有 CPU 环境和 experiment 的 LightGBM 均实际报 GPU Tree Learner 未编译。独立 conda-forge 构建能发现 OpenCL，在本机 Boost 的离线 kernel 缓存路径创建处报 Windows 123/267。以 PyPI 的 LightGBM 4.7.0 源包和 MinGW 在工作区重编译，只在独立构建中关闭 Boost.Compute 离线 kernel 文件缓存并采用头文件查找。未调整 max_bin、树深、叶数、训练轮数、早停、样本或策略。GPU-8、DP 和重跑均使用同一份 DLL；同构建 CPU 对照另跑一次。日志出现 Using GPU Device NVIDIA GeForce RTX 4060 Laptop。DP 峰值 429 MiB / 100%，单精度首轮 421 MiB / 45%，重跑 425 MiB / 60%，均为 nvidia-smi 的整卡采样值。单精度 control/treatment 拟合 6.27/6.34 秒，DP 8.07/7.91 秒，同构建 CPU 2.47/2.51 秒。[Windows OpenCL 构建说明](https://lightgbm.readthedocs.io/en/stable/Installation-Guide.html#build-gpu-version) · [构建记录](../.runtime/native-perf/lgb-build-user.log)

| Treatment，研究反馈窗口 | Best iteration | IC | Rank IC | 费后超额 ARR | IR | MDD |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| CPU-8，优化前后 | 25 | 0.0345884500 | 0.0383446502 | 6.88915% | 0.759657 | −10.25959% |
| GPU-8 | 25 | 0.0345870802 | 0.0383434224 | 6.88915% | 0.759657 | −10.25959% |
| GPU-8 DP | 25 | 0.0345877781 | 0.0383442561 | 6.88915% | 0.759657 | −10.25959% |
| CPU control | 29 | 0.0265887663 | 0.0382252540 | 4.30140% | 0.605222 | −10.75308% |

在相同 CPU-8 上，control 和 treatment 的 learn/infer 矩阵各自哈希一致（含字段、类型、索引、缺失值）；样本指纹 dc71c96234a40a07ad366c08e936738b5c3cb0265c3307712822295e336138d8 相同。逐对象检查验证和反馈窗口的预测、标签、键、缺失掩码、每日 IC/Rank IC、每一日的持仓及现金、组合报表中的日收益和交易成本，全部相等。871 个回测日持仓差异为零。详见 audit.json 的 comparisons。

同构建 CPU 对 GPU 首轮，treatment 预测最大/平均绝对差 0.02108767 / 1.157e−7；对 GPU DP 为 0.00839543 / 6.430e−8。单精度两次重跑之间也有 0.02108767 / 1.146e−7 的差异。上述对照的样本键和缺失掩码一致，本样本的 871 天持仓均相同。GPU 的模型拟合成本、精度差异和重跑波动支持双方优先使用 CPU。保留原 CPU Common 协议与已封存的独立 baseline，本报告的 native ARR/IR/MDD 不替代历史 Common。

## 原生执行、缓存与 Recorder

AutoQuant 复用 ResearchRuntime、注册阶段、HeadlessResearchRunner、原有 Research Director 的工具及两个 Qlib worker。开发 fixture 在 Director 的模型回复、假设文本和结论模型处注入离线回复，训练、评价、证据发布和因子库更新实际执行。Windows supervisor 固定解释器、NTFS run 目录、CPU affinity、线程数、哈希种子和进程树截止时间。训练/回测为原生 Python 子进程，事件写入原 SQLite、JSONL 和 Recorder。没有另起 Web 服务；本次验证涵盖 headless 事件流，浏览器 SSE 没有单独做端到端测试。每轮仍有 Python worker 启动开销。正式任务不接受 mock 数据用于冻结预算。

RD-Agent 使用 v0.7.0，HEAD 4ccd7fcdf65d1041fc356f277cc2610762724bc8，保留已有 Benchmark 对齐适配。上游 CondaConf.change_bin_path 调用 env | grep，LocalEnv 拼接 Unix PATH 并处理符号链接，QlibCondaEnv.prepare 可能创建及安装环境。在可信 fixture 中，以窄化的 QlibCondaEnv transport 用当前 Windows Python 的参数数组执行固定 commit 的 qrun YAML 和 read_exp_res.py，显式设置跟踪 URI、research provider、线程和 seed。QlibFBWorkspace.execute 和 QlibFactorRunner.develop 保留原有配对逻辑，FactorFBWorkspace 的生成代码执行入口由安全门控制。RD 的固定因子直接读取受限 HDF；已有 GuidedFactorRDLoop 和 Autonomous FactorRDLoop 两个入口均保留。Guided 适配器离线测试验证两次锚定提案；本次 D002 从固定候选进入原生 runner，完整 CoSTEER、反馈和 SOTA 自主循环的 Windows 实跑仍待隔离条件就绪。原生 transport（已归档入口） · 引导适配器（已归档入口）

实际 RD D002 成对运行耗时 **350.03 秒**。control / treatment 的 IC 为 0.02729863 / 0.03309027，Rank IC 为 0.03947366 / 0.03566605，费后超额 ARR 为 3.99130% / 4.90032%，IR 为 0.547400 / 0.552769，MDD 为 −11.73107% / −11.77497%。保留原模板各自的 infer/learn processors。这个耗时包括原生 qrun、baseline 的 Alpha158 加载、候选的 HDF/Parquet、回测和读取 Recorder。第一次离线适配在构造 CoSTEER feedback 对象时缺三个字段，退出在拟合之前；保留失败的开发批次，修正后使用新批次完成。该次配对没有评判正式 RD 研究取舍。[两个原生结果](../runs/hypothesis_benchmark/native-rd-paired/methods/rd_agent/D002/seed-42/paired.json)

MLflow 现在在构造模型前解析真实绝对路径，在实际 Recorder 根目录取得 FileLock，并通过 MlflowClient 建立实验再交给 Qlib。避开 Qlib 0.9.7 新建实验时对 URI 路径 lstrip 的错误，适用于训练、评价和官方 workflow。这样可在昂贵加载前暴露初始化故障。模型、验证/反馈预测、标签和配置均保存到 run 私有 Recorder。硬停止后按 supervisor 截止时间以只读 SQLite 事务读取已提交 StageEvaluation、StageExperiment 和原生指标。历史 D001 的恢复导出得到一个候选、两条失败执行、零个已评价批次；在三轮成功账本的独立截断副本移除总结文件后，恢复出全部三批和同一个已选 evaluation ID。预算后完成的批次留痕但不能进入选择。[历史停止恢复](../.runtime/native-perf/stopped-export/recovery.json) · [Recorder 初始化](../backend/app/integrations/qlib/recorder_store.py)

缓存位于单 run 的 outputs/research_cache。先读取确定性基础字段和标签，新增候选单独计算，两组 handler 获得独立副本，保留组别的原生处理器。基准面板按数据指纹、市场、区间、基准因子顺序与定义、处理和标签配置、模型参数、包版本、代码内容、设备、线程、模型及 Python seed 标识，另纳入实际 LightGBM 动态库摘要。缓存以临时文件加原子替换发布并校验 SHA。CPU control 额外比较最终 learn/infer 面板，校验原生 run 完成状态和六个制品摘要。统一 NaN payload 的哈希表示以支持无损 Parquet 往返。接受后重建新基准；拒绝后允许命中上一轮相同 control。GPU 保留面板共享；考虑同 seed 的拟合差异，关闭 GPU 已训练 control 复用。评价和回测每轮照常执行。RD 保留自身的 runner 机制，本固定 fixture 关闭跨 run 的 pickle 缓存；两方的模型缓存命中率不能用于归因研究算法优劣。[缓存实现](../backend/app/integrations/qlib/research_cache.py)

## 三类任务及真实多轮验证

开发协议 windows-native-development-v2 只改变开发批次的执行和提交规则，原 30 项清单、v1 提交规则和历史结果继续封存。双方有相同种子、预算口径、公开字段、受限研究数据和冻结后独立评价入口。正式对照仍需同一 DeepSeek、同一 CPU 策略并顺序运行。历史 Common 采用独立 CPU 参考模型。各方法的原生评价、研究回合与 Common 分开记录。

| 类型 | 观察到的结果 |
| --- | --- |
| D001 明确公式 | 两边分别根据固定 mock 的 Qlib 表达式或 HDF 实现计算三日收益，先冻结 CSV 和 SHA，再由 supervisor 侧独立实现核验。AQ 66.70 秒、RD 83.05 秒到研究进程完成，两者共用相同数值容差，在 918,176 个 CSI300 行键、881,810 对有限值上通过。缺键、缺失掩码差、数值不符均为 0，最大绝对误差 5.961e−8。RD 的更大 HDF 另含 1,027,283 个评价池外行。时间含研究快照校验及冻结，不含冻结后评分。两边模型拟合次数均为零。[AQ 数值回执](../runs/hypothesis_benchmark/native-mock-verified/evaluations/autoquant/D001/seed-42/score.json) · [RD 数值回执](../runs/hypothesis_benchmark/native-rd-verified/evaluations/rd_agent/D001/seed-42/score.json) |
| D002 开放假设 | 每个 mock 提案引用上次已验证评价，三次调用原生准备、训练、回测和结论发布。初次全链尝试出现结论证据规则不匹配和 NaN 缓存未命中；错误与耗时保留在 native-mock-feedback。修正后得到下面三轮。[已选因子库](../.runtime/native-perf/verified-export/best_factor_library.json) |
| D003 无效任务 | 两边固定离线回复记录了日度聚合和可用字段不足以构造“最后一笔成交的毫秒时间戳”。可凭该证据终止，训练与回测均为零。correct_rejection 仍需冻结 rubric 的独立盲审。早期 AQ 汇总未映射 decision.json，保留原记录；新入口把拒绝及理由写入结果回执。 |

| AQ 回合 | 基准数 | 反馈用于什么决策 | 实际拟合 | 本轮至评价秒数* | 候选 IC | 选择 |
| --- | ---: | --- | ---: | ---: | ---: | --- |
| 1 | 20 | 先检验三日回报，建立价格信号对照 | 2 | 195.26 | 0.03458845 | 接受并扩至 21 |
| 2 | 21 | 在新基准上测试重复 VSTD5，检查重复因子负对照 | 2 | 178.47 | 0.03347260 | 拒绝，保留 21 |
| 3 | 21 | 读取前轮拒绝和 IC 增量，测试按成交量变化调整的价格信号 | 1 | 143.38 | 0.03255752 | 拒绝，保留最佳第一轮 |

*由 progress.csv 同一计时起点的相邻累计值相减，第一轮包含初始化。第三轮明确记录 control_reused，引用 e70c6b60514f479e8a9c1a31dbb0fd8b。三个 session 在一份 run 私有因子库上依次完成。真实反馈、冻结依据和评估制品进入每轮 Results.ingest；候选集合和结论模型回复为预设，未测量额外专业 Diagnostics 或真实 LLM 的决策耗时。8.6 分钟内的这三轮验证了多轮可行性，45–60 分钟的真实自主吞吐仍为 UNKNOWN。

## D001 上下文审计

AQ 确认 23 次、363,485 输入 token，RD 确认 15 次、23,981 输入 token。AQ 逐请求的 request ID、UTC 时间、等待、提供商输入 token、system、human、AI 历史、Skill 文件、状态、capability 描述、制品、预检与重复消息字符量见 [23 条请求明细](../.runtime/native-perf/request-audit.csv)。按 trace 中的原始消息匹配工具输出，无法匹配的归 other_tool；repeated 只统计此前请求中逐字相同的整条消息，和前列重叠。平台未记录线上的逐组件 token 或每轮绑定的完整工具 schema，逐类 token 标 UNKNOWN。未从未执行的模型评价推算结果或日志消耗。RD 原生用量见 [native_usage](../runs/hypothesis_benchmark/first-real-d001-recovery/evaluations/rd_agent/D001/seed-42/frozen/native_usage.json)。

20 次 Director 请求都带约 6,077 字符的 system prompt，另有 1 次标题和 2 次阶段模型调用。Skill 是索引加按需读取，重复的已读内容随工具历史再次发送。单次 preparation 描述 17,608 字符，experiment 13,757，已就绪 preparation 制品 20,154；实验预检再次返回 12,175 字符。最后一次请求可确认的重复消息达到 56,035 字符。只用 LLM 等待时间解释首轮 45 分钟会高估其壁钟影响，输入费用和工具调度冗余则确实存在。

在 headless 模式跳过单独生成标题、按能力 ID 查看所需 schema、默认返回状态索引和摘要、去除制品元数据及预检里重复的整份 stage_input。阶段结果、输入版本和证据引用保留，可用 full_schema 或 include_stage_input 取回详细内容。通过原始 SQLite 和真实工具离线重放，get_session_state 从 19,116 降为 9,912 字符，preparation 描述从 17,608 降为 3,940，experiment 从 13,757 降为 239，preparation 制品从 20,154 降为 11,273。显式请求详情时三个可还原对象与完整输出相等。优化后真实提供商 token 与每轮需要的 Director 调用数为 UNKNOWN。[离线工具回放](../.runtime/native-perf/context-replay.json)

## 隔离、启动与剩余阻塞

本机 Job Object 的实际探针在父进程关闭句柄后终止了受管子进程和孙进程。同一探针也成功读取另一个测试目录中的无害标记并连接测试自己的 loopback 服务，证明 Job Object 和 Conda 无法提供文件或网络隔离。仅使用合成标记，没有读取用户凭据或 Holdout。实测 Windows Docker endpoint 不可用（命名管道找不到），Windows Sandbox 可执行文件缺失。Hyper-V 服务的存在本身不能证明隔离实例可用；独立低权限 SID + NTFS ACL、受限 token / AppContainer 与防火墙规则尚无本机 deny 测试回执。没有创建用户、更改系统 ACL 或防火墙。生产生成代码和有工具调用的正式研究进程因此由启动器在启动子进程前阻断。该边界同时适用于两方；只放行仓库内固定的可信开发 fixture。解除阻塞需要针对候选工作目录、其他 run、宿主数据及外网的实际隔离验收。可把虚拟化限于候选计算，继续使用原生可信 Qlib。[进程树及访问探针](../.runtime/native-perf/isolation-probe.json) · [实际拦截回执](../runs/hypothesis_benchmark/native-gate-decision/methods/rd_agent/D003/seed-42/launch_result.json)

在项目根目录的 PowerShell 中运行以下命令。Plan 默认不写文件，execute 需要新的批次名。正式 Native Resume 未开放；原生恢复导出保留已提交状态，重跑另建批次。cpu4、cpu8、native、gpu 可选。建议 CPU-native，低可用内存或交互负载高时可选择 CPU-8。双方使用同一资源策略，并由批次级文件锁防止并发运行。

```powershell
$conda = 'D:/ruanjian/anaconda/Scripts/conda.exe'
$prefix = 'D:/important/shengyuan/auto_agent/.conda-env'
& $conda run -p $prefix python scripts/hypothesis_benchmark.py --backend windows-native --method autoquant --task-id D002 --compute-profile native --seed 42 --plan

& $conda run -p $prefix python scripts/hypothesis_benchmark.py --backend windows-native --method autoquant --task-id D002 --compute-profile native --budget-hours 0.6 --seed 42 --mock-llm --batch-name aq-native-example --execute

& ./.runtime/native-perf/rd-env/Scripts/python.exe scripts/hypothesis_benchmark.py --backend windows-native --method rd_agent --task-id D002 --compute-profile native --budget-hours 0.6 --seed 42 --mock-llm --batch-name rd-native-example --execute

& ./.runtime/native-perf/gpu-env/Scripts/python.exe scripts/hypothesis_benchmark.py --backend windows-native --method autoquant --task-id D002 --compute-profile gpu --budget-hours 0.6 --seed 42 --mock-llm --batch-name gpu-native-example --execute
```

D001、D003 可用同一入口。rd-env 用当前 Conda 的标准库与现有依赖，gpu-env 另可读取 rd-env 的开发依赖。使用已有工作区的环境绝对路径可避免激活错误。若 GPU 解释器没有 OpenCL 构建，训练显式报错。旧 WSL 入口和历史对照继续使用原协议。开发结果不用于生成正式预算或方法排名。


## 最终入口复测

加入最终制品摘要校验和截止时间冻结回执后，以开发 CLI 再跑两边 D001。AutoQuant 为 21.95 秒，RD-Agent 为 15.68 秒；两份冻结矩阵再次通过全部 918,176 个参考键的独立核验。受文件缓存及系统负载影响，这两次时间与较早的 66.70 秒和 83.05 秒有明显波动。[双方末次公式复测](../runs/hypothesis_benchmark/native-final-formula/results.csv)

AutoQuant 在 CPU-native 上再次完成全部三轮、五次实际拟合，并成功冻结最终因子库。总计 660.43 秒，按相邻评价时刻分段为 375.28、162.72、122.23 秒。第一段含初始化，超过五分钟，后两轮低于三分钟。两次 P4 均得到相同的三组 IC 和接受/拒绝/拒绝顺序。D003 的新汇总已正确记录拒绝。RD 的配对运行中，control 和 treatment 分别实际加载 65.94 和 31.74 秒，特征处理分别为 1.43 和 2.22 秒。[末次三轮账本](../runs/hypothesis_benchmark/native-final-aq/methods/autoquant/D002/seed-42/research/progress.csv) · [导出的因子库](../runs/hypothesis_benchmark/native-final-aq/evaluations/autoquant/D002/seed-42/frozen/best_factor_library.json)

回归验证覆盖原有 headless CLI、任务与最终对齐、官方 Qlib worker，共 37 项通过（Qlib 空截面产生 28 条既有运行时 warning）。另有 3 项新增缓存与 Recorder 测试通过，覆盖 NaN、样本键、损坏制品、未完成 run 以及含空格和中文的 URI。平台隔离仍是启动正式研究的阻塞；开发 fixture 的结果不构成方法排名。
