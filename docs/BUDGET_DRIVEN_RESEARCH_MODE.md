# Budget-Driven Research Mode

AutoQuant 的 Headless CLI 和 Factor Research Benchmark V2 支持 `adaptive` 与 `budget_driven`。Adaptive 是默认模式，沿用既有终止和迭代设置。预算驱动模式默认分配 30 分钟。研究过程中，拒绝、接受和证据不足都可以为下一轮提供输入。

## Windows Conda 启动

先激活用于基准评测的 Conda 环境，再在仓库根目录执行。运行前将凭据设置在当前 PowerShell 进程的 `DEEPSEEK_API_KEY` 环境变量中。

```powershell
$conda = Join-Path (conda info --base) 'python.exe'
$prefix = $env:CONDA_PREFIX
$python = Join-Path $PWD '.runtime/native-perf/aq-conda-env/Scripts/python.exe'
$env:PYTHONPATH = Join-Path $PWD 'backend'
$env:QUANT_DEEPSEEK_MODEL = 'deepseek-flash'
$env:QUANT_DEEPSEEK_API_BASE = 'https://api.deepseek.com'
$env:QUANT_DEEPSEEK_THINKING = 'disabled'
$env:QUANT_DEEPSEEK_TEMPERATURE = '0.2'
$env:QUANT_DEEPSEEK_MAX_TOKENS = '8192'

& $conda -m conda run --no-capture-output -p $prefix $python -X utf8 -m app.cli research `
    --research-mode budget_driven --minutes 30 --seed 42 `
    --request '检验20日价格动量经成交量过滤后是否提供增量信息'
```

正式任务使用 Benchmark CLI 冻结 Alpha20、行情、训练和模型参数。执行同一批次的 `plan` 可预览配置。研究终态落盘后，`verify` 可以独立检查研究制品。单独的 `evaluate` 命令才会使用独立 Holdout。

```powershell
$batch = 'budget-research-f001-01'
$options = @('--batch', $batch, '--split', 'formal', '--task', 'F001', '--method', 'autoquant',
             '--research-mode', 'budget_driven', '--minutes', '30', '--seed', '42',
             '--provider', 'deepseek', '--model', 'deepseek-flash', '--reasoning-effort', 'none',
             '--max-output-tokens', '8192')
& $conda -m conda run --no-capture-output -p $prefix $python -X utf8 -m benchmarks.factor_research_v2 plan @options
& $conda -m conda run --no-capture-output -p $prefix $python -X utf8 -m benchmarks.factor_research_v2 run @options
& $conda -m conda run --no-capture-output -p $prefix $python -X utf8 -m benchmarks.factor_research_v2 verify "runs/factor_research_v2/$batch"
```

Benchmark 工作进程异常退出且摘要尚未提交时，监督进程沿用原截止时间自动重启一次，尝试记录位于 `supervisor_attempts.jsonl`。连续中断可使用相同 Benchmark 参数追加 `--resume`，或用 Headless CLI 的 `research --resume <运行目录>` 恢复单次研究。恢复核对冻结配置，使用 SQLite 中已提交的产物；重启前已经完成的阶段仍有独立回执。未提交的运行中阶段带中断标记，可按批准的契约重新发起。恢复使用相同代码、模型与数据。

## 运行策略

验证合法输入后，Director 通过注册阶段持续推进假设、准备、训练、评价、专业诊断、Reflection 和 StageIteration。提案包括实际参数和产物引用。失败恢复优先保留上轮评估，必要时换诊断或反思方向。相同冻结设置及规范化表达式的实验复用已有证据。支持的可选诊断沿用各自的样本和参数契约。

每轮准备冻结自己的对照库。训练和评估仍使用冻结的配对条件及接受阈值。运行从初始库开始，只把历史最佳已验证组合设为当前库。可选择从对照中移除研究新增项并检验替换方案。候选和原始 Seed 的版本、诊断、接受决定及较早库快照保存在研究制品中。验证库排序使用原生接受指标，独立 Holdout 在研究终止后计算。

进程内使用单调时钟。预算包括真实模型调用、训练、诊断和重试。剩余预算容不下拟议操作时，优先使用已验证实验的录制结果完成仍能负担的新诊断，并为报告留出时间。消融和 Walk-forward 的额度估算包含原生重训。模型结论仍经证据审核，最终摘要始终从已提交记录重建。预算模式的终态包括 `BUDGET_EXHAUSTED`、`INSUFFICIENT_REMAINING_BUDGET`、`CORRECT_REJECTION`、`UNRECOVERABLE_FAILURE` 和 `CANCELLED`。Adaptive 的自主收尾仍使用原有的 `COMPLETED` 回执。

`worker.log` 和 `research/progress_status.json` 提供阶段、分支轮次、耗时、子进程 PID、候选和最佳库进度。状态输出每 25 秒发送一次，`Snapshot Age` 显示最近一次读取阶段和制品状态距今多久。阶段更新如果正在等待同步落盘，预算计时仍照常刷新。最终库、实验批次及事件分别见 `best_factor_library.json`、`accepted_factors.json`、`rejected_factors.json` 和 `events.jsonl`。
