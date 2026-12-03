# Factor Research Benchmark V2

Benchmark 从仓库根目录通过 Python 模块启动。AutoQuant 对照复用后端的无界面研究引擎和 Qlib 评价接口，RD-Agent 通过独立 Windows Python 进程运行。研究和评价输出位于 `runs/factor_research_v2/<batch>`。前端构建及 Web API 使用原来的入口。

## 离线检查

```powershell
python -X utf8 -m benchmarks.factor_research_v2 plan --task D001 D002 D003 --seed 42
python -X utf8 -m benchmarks.factor_research_v2 verify
python -X utf8 -m benchmarks.factor_research_v2 verify runs/factor_research_v2/development-pilot-01
python -X utf8 -m benchmarks.factor_research_v2 test
```

`verify` 检查任务和候选池指纹。传入已完成批次时会读取已有回执，核验任务覆盖、前缀审计和 Holdout 矩阵指纹。`test` 使用工作区临时目录和固定模型响应，覆盖任务计划、顺序调度、种子传递、配对评分、候选限制和导出恢复。测试依赖 pytest 和 AutoQuant 的离线依赖。

## 研究和独立评价

使用现有 Windows Conda 环境。已验证环境的关键版本为 Python 3.12、Qlib 0.9.7 和 LightGBM 4.7.0。协议使用 12 个逻辑处理器及 2 个 Qlib worker。原生 RD-Agent Python 默认路径为 `.runtime/native-perf/rd-env/Scripts/python.exe`，检出路径为 `external/RD-Agent`。行情、截断研究视图、投影和本地嵌入沿用原来的目录及版本。使用 `ready` 验证行情和本地适配文件的指纹。RD-Agent 适配留有 [参考补丁](rd-agent-overlay.patch)，以清单中实际检出的文件指纹为准。

```powershell
$batch = 'development-pilot-02'
python -X utf8 -m benchmarks.factor_research_v2 ready
python -X utf8 -m benchmarks.factor_research_v2 run --batch $batch --minutes 30 --seed 42
python -X utf8 -m benchmarks.factor_research_v2 evaluate "runs/factor_research_v2/$batch"
```

`run` 从进程环境的 `DEEPSEEK_API_KEY` 或终端隐藏输入读取凭据，通过既有客户端直连供应商。批次名用于防止覆盖已有研究。可选择 `--task`、`--method`，以及 30、60、180、360 分钟预算和 42–46 的种子。研究结束后，`evaluate` 冻结因子、验证前缀、重算 Holdout，并运行独立的 Qlib 评价。已有完整评价可复用；`evaluate --attempt <id>` 为部分写入或失败的评价建立新的输出目录，沿用原研究回执。使用 `verify <批次> --attempt <id>` 核验该次独立评价。

本地数据准备入口为 `python -m benchmarks.factor_research_v2.data_view --help` 与 `python -m benchmarks.factor_research_v2.projection --help`，二者使用已有行情。历史数据下载工具与研究调度独立。

## 后续实验

- 因子发现支持 AutoQuant、RD-Agent、Vanilla DeepSeek 和 DeepSeek + Backtest。活动任务为 D001–D003。正式任务文件保留冻结门槛和当前状态。`--split formal` 要求通过开发 Pilot、冻结任务清单及 Holdout 窗口，并登记正式 Seed 参考实现。
- `selection --public` 输出共同候选说明，`selection --prepare <输出目录>` 生成截断研究矩阵和三个简单对照。提供独立持仓评价及原生选择回执后，`selection --score <回执>` 计算选择指标。
- `scaling <批次目录...>` 对比已评价预算批次，核对任务、方法、种子、数据、模型和窗口的一致性。
- 原生固定候选池选择与自主终止／强制继续的同检查点分叉仍待接入。已有设计和真实结果见汇总报告。

[报告汇总及历史索引](../../docs/FACTOR_RESEARCH_BENCHMARK_V2.md) · [任务及协议清单](manifest.json) · [归档任务](../hypothesis/README.md)
