# Factor Research Benchmark V2

Benchmark 从仓库根目录通过 Python 模块启动。AutoQuant 对照复用后端的无界面研究引擎和 Qlib 评价接口，RD-Agent 通过独立 Windows Python 进程运行。研究和评价输出位于 `runs/factor_research_v2/<batch>`。前端构建及 Web API 使用原来的入口。

## 离线检查

```powershell
python -X utf8 -m benchmarks.factor_research_v2 plan --task D001 D002 D003 --seed 42
python -X utf8 -m benchmarks.factor_research_v2 verify
python -X utf8 -m benchmarks.factor_research_v2 verify runs/factor_research_v2/development-pilot-01
python -X utf8 -m benchmarks.factor_research_v2 test
```

`verify` 检查任务和候选池指纹。传入已完成批次时会读取已有回执，核验任务覆盖、模型配置、前缀审计和 Holdout 矩阵指纹。`test` 使用工作区临时目录和固定模型响应，覆盖任务计划、模型请求、顺序调度、种子传递、配对评分、候选限制和导出恢复。测试依赖 pytest 和 AutoQuant 的离线依赖。

## 研究和独立评价

使用现有 Windows Conda 环境。已验证环境的关键版本为 Python 3.12、Qlib 0.9.7 和 LightGBM 4.7.0。协议使用 12 个逻辑处理器及 2 个 Qlib worker。原生 RD-Agent Python 默认路径为 `.runtime/native-perf/rd-env/Scripts/python.exe`，检出路径为 `external/RD-Agent`。行情、截断研究视图、投影和本地嵌入沿用原来的目录及版本。使用 `ready` 验证行情和本地适配文件的指纹。RD-Agent 适配留有 [参考补丁](rd-agent-overlay.patch)，以清单中实际检出的文件指纹为准。

本机使用 `D:/important/shengyuan/auto_agent/.conda-env` 作为主 Conda 前缀。调度、AutoQuant 和独立评价使用工作区下的 `.runtime/native-perf/aq-conda-env`。它继承主 Conda 的 Qlib 和 LightGBM，OpenAI 适配器按项目依赖约束装在派生环境中。RD-Agent 由调度器通过单独的 `rd-env` 自动启动。

每个批次的所有方法共用一组提供商、模型和推理强度。使用 `plan` 预览实际配置，`run` 将它写入 `task_manifest.json`，`evaluate` 会沿用该记录。比较不同模型或推理强度时分别创建批次，复用同一份任务列表、方法、种子和预算。

OpenAI 批次可以用 `--max-output-tokens` 设置每次请求的输出上限，包含推理 token，默认 8192。此值同样写入批次清单。

| `--provider` | `--model` | `--reasoning-effort` | 凭据环境变量 |
| --- | --- | --- | --- |
| `deepseek`（默认） | `deepseek-flash`（默认）、`deepseek-v4-pro` | `none`（默认）、`low`、`high`、`max` | `DEEPSEEK_API_KEY` |
| `openai` | `gpt-5.4-mini`（默认）、`gpt-5.4` | `none`（默认）、`low`、`medium`、`high`、`xhigh` | `OPENAI_API_KEY` |

`run` 从进程环境读取所选提供商的密钥，或在交互终端通过隐藏输入读取。Web 工作台的弹窗配置保存在浏览器标签页，Benchmark 使用自己的批次参数和终端凭据。

以 OpenAI 的开发 Pilot 为例，先预检，再执行已获授权的模型调用。

```powershell
$condaPython = 'D:/ruanjian/anaconda/python.exe'
$condaPrefix = 'D:/important/shengyuan/auto_agent/.conda-env'
$benchmarkPython = Join-Path $PWD '.runtime/native-perf/aq-conda-env/Scripts/python.exe'
function Invoke-FactorBenchmark {
    & $condaPython -m conda run --no-capture-output -p $condaPrefix $benchmarkPython -X utf8 -m benchmarks.factor_research_v2 @args
}

$batch = 'development-openai-mini-medium-01'
$output = Join-Path $PWD "runs/factor_research_v2/$batch"
$options = @('--batch', $batch, '--task', 'D001', 'D002', 'D003', '--method', 'autoquant', 'rd_agent',
             '--minutes', '30', '--seed', '42', '--provider', 'openai', '--model', 'gpt-5.4-mini',
             '--reasoning-effort', 'medium')
Invoke-FactorBenchmark ready
Invoke-FactorBenchmark verify
Invoke-FactorBenchmark test
Invoke-FactorBenchmark plan @options
Invoke-FactorBenchmark run @options
Invoke-FactorBenchmark evaluate $output
Invoke-FactorBenchmark verify $output
```

批次名用于防止覆盖已有研究。研究预算可选 30、60、180、360 分钟，种子可选 42–46。`evaluate` 冻结因子、验证前缀、重算 Holdout，并运行独立的 Qlib 评价。已有完整评价可复用。`evaluate <批次> --attempt <id>` 为部分写入或失败的评价建立新的输出目录，沿用原研究回执。使用 `verify <批次> --attempt <id>` 核验该次独立评价。

本地数据准备入口为 `python -m benchmarks.factor_research_v2.data_view --help` 与 `python -m benchmarks.factor_research_v2.projection --help`，二者使用已有行情。历史数据下载工具与研究调度独立。

### 预算驱动研究

通过上文的 Windows Conda 函数启动单项 30 分钟研究。省略 `--research-mode` 时使用 Adaptive。该选项控制 AutoQuant。

```powershell
$options = @('--batch', 'budget-research-f001-01', '--split', 'formal', '--task', 'F001',
             '--method', 'autoquant', '--research-mode', 'budget_driven', '--minutes', '30',
             '--seed', '42', '--provider', 'deepseek', '--model', 'deepseek-flash', '--reasoning-effort', 'none')
Invoke-FactorBenchmark plan @options
Invoke-FactorBenchmark run @options
Invoke-FactorBenchmark verify runs/factor_research_v2/budget-research-f001-01
```

中断后可使用原命令追加 `--resume`。继续已有任务的原预算，已产生终态回执的任务会跳过。研究模式和实际模型参数写入批次与运行清单。 [预算模式和运行制品](../../docs/BUDGET_DRIVEN_RESEARCH_MODE.md)

## 后续实验

- 因子发现支持 AutoQuant、RD-Agent、Vanilla LLM（`vanilla_llm`）和 LLM + Backtest（`deepseek_backtest`）。活动任务为 D001–D003。正式任务文件保留冻结门槛和当前状态。`--split formal` 要求通过开发 Pilot、冻结任务清单及 Holdout 窗口，并登记正式 Seed 参考实现。
- `selection --public` 输出共同候选说明，`selection --prepare <输出目录>` 生成截断研究矩阵和三个简单对照。提供独立持仓评价及原生选择回执后，`selection --score <回执>` 计算选择指标。
- `scaling <批次目录...>` 对比已评价预算批次，核对任务、方法、种子、数据、模型和窗口的一致性。
- 原生固定候选池选择与自主终止／强制继续的同检查点分叉仍待接入。已有设计和真实结果见汇总报告。

[报告汇总及历史索引](../../docs/FACTOR_RESEARCH_BENCHMARK_V2.md) · [任务及协议清单](manifest.json) · [归档任务](../hypothesis/README.md)
