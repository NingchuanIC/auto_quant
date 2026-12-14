<p align="center"><img src="frontend/public/logo.png" width="88" alt="AutoQuant"></p>
<h1 align="center">AutoQuant</h1>
<p align="center"><strong>从一句市场假设，到一份能逐步核查的因子研究报告</strong></p>
<p align="center">
  简体中文 · <a href="README.en.md">English</a> ·
  <a href="https://www.youtube.com/watch?v=_JiHgfZzS7U">▶ 视频演示</a> ·
  <a href="docs/final_report/AutoQuant_Research_Report.pdf">研究报告 PDF</a> ·
  <a href="#快速开始">快速开始</a> · <a href="#实验结果">实验结果</a>
</p>

> 最近 5 日成交量相对过去 60 日放大，能否在已有量价因子之外，改善对下一期股票收益的排序？

AutoQuant 是一个在本地运行的量化研究工作台。输入这样的问题后，语言模型会提出因子表达式和实验计划，工作台检查可用字段、时间窗口与审批版本，再由 Microsoft Qlib 训练对照组和实验组。你可以沿着结论回看每轮用了什么公式、与谁比较、为什么保留或放弃候选因子。

[![观看 AutoQuant 工作台演示](https://img.youtube.com/vi/_JiHgfZzS7U/hqdefault.jpg)](https://www.youtube.com/watch?v=_JiHgfZzS7U)

[在 YouTube 观看演示](https://www.youtube.com/watch?v=_JiHgfZzS7U) · [启动服务后体验本地模拟研究](http://127.0.0.1:8000/#demo)

## 快速开始

| 你想做什么 | 需要准备什么 |
| --- | --- |
| 看一次完整研究 | 上方视频，无需安装 |
| 操作工作台，查看审批和报告 | 按下方步骤启动，模拟演示无需行情和密钥 |
| 检验自己的假设 | 另备对应市场的行情和 DeepSeek 或 OpenAI API Key |
| 检查论文数字 | 直接查看[结果表](docs/final_experiment/tables/overall_results.csv)和[补充材料](docs/final_report/supplementary/)，无需运行模型 |

### 1. 启动工作台

以下命令适用于 **Windows PowerShell、Python 3.12 x64、Node.js 22.12+、npm 10+ 和 Git**。已有源码时从项目根目录执行，跳过前两行。

~~~powershell
git clone https://github.com/NingchuanIC/auto_quant.git
Set-Location auto_quant
py -3.12 -m venv .venv
$python = ".\.venv\Scripts\python.exe"
& $python -m pip install --upgrade pip
& $python -m pip install "torch==2.15.0+cpu" --index-url https://download.pytorch.org/whl/cpu
& $python -m pip install -r backend/requirements.txt -c backend/constraints-windows-py312.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
npm --prefix frontend ci
npm --prefix frontend run build
powershell -ExecutionPolicy Bypass -File scripts/start.ps1
~~~

保持终端运行，打开 [本地演示](http://127.0.0.1:8000/#demo)。演示使用固定随机种子生成 50 只股票的模拟价格，比较过去 10 日涨幅不同的股票随后 5 日的收益。试着暂停演示，打开提案检查分组规则，再批准运行，观察前后两段的结果是否一致。演示与下文的 CSI300 实验相互独立。

### 2. 安装公开 A 股样本

如需运行自己的实验，先按 `Ctrl+C` 停止服务，再在根目录执行。已有行情的用户请直接按[数据配置说明](docs/data-distribution.md)设置路径。

~~~powershell
.\.venv\Scripts\python.exe scripts/install_stock_sample.py
.\.venv\Scripts\python.exe backend/scripts/verify_test250.py
powershell -ExecutionPolicy Bypass -File scripts/start.ps1
~~~

脚本下载约 197 MB 的日线快照，校验 SHA-256，生成并检查 `test250` 股票池。选股要求 2017-07-03 至 2019-04-26 的基础字段完整，存在存续偏差。这个样本适合验证工作流，无法复现报告中的 CSI300 实验。期货、估值和股本等数据需另行准备。

### 3. 运行第一项研究

1. 打开[量化实验室](http://127.0.0.1:8000/)，在 API Key 弹窗选择服务商并保存密钥。单机也可以在启动前设置 `DEEPSEEK_API_KEY`。真实模型调用可能产生费用，研究文本和结果摘要会发给所选服务商。
2. 选择股票，在「实验设置」中选择「逐项审批」，粘贴下面的假设，点击「开始研究」。

   > 在 test250 股票池上，用 LightGBM 比较加入 10 日价格动量因子前后的预测效果。保持训练、验证和测试日期一致，报告 Rank IC、换手和最大回撤，并说明哪些结果不支持假设。

3. 审批前核对公式、标签和时间窗。10 日动量可以写成 `$close / Ref($close, 10) - 1`。默认标签 `Ref($close, -2) / Ref($close, -1) - 1` 衡量信号发出后第一个收盘到第二个收盘的收益。
4. 打开评估卡，对照相同日期和标的上的两组表现。若排序改善但交易成本升高，可以要求助手检查分段表现或与原有因子的相关性。确认值得复用后，将因子保存到沙盒。

## 实验结果

[正式研究报告](docs/final_report/AutoQuant_Research_Report.pdf)选取沪深 300 的 8 项价格、动量、成交量与流动性任务。两个智能体每项各有 30 分钟。AutoQuant 完成 **39 次训练实验、35 次正式配对评估，接纳 13 个候选因子**，其中 5 个是首轮之后提出的变体。

独立回放使用相同的评估协议。**Common** 是研究期间可见的窗口（2017-01-01 至 2020-08-01），**Holdout** 是研究期间对智能体隐藏的后续窗口（2025-09-30 至 2026-09-14）。表中为八项任务均值，粗体标出每列最高值。

| 方法 | Common IC | Rank IC | ARR | Holdout IC | Rank IC | ARR |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| Alpha20 | 0.0301 | 0.0333 | 4.72% | 0.0136 | 0.0103 | **3.61%** |
| Alpha20 + Original Seed | 0.0311 | 0.0338 | 4.93% | **0.0161** | **0.0118** | 2.71% |
| Guided RD-Agent | 0.0311 | 0.0341 | **6.88%** | 0.0149 | 0.0107 | 1.89% |
| **AutoQuant** | **0.0314** | **0.0343** | 5.63% | 0.0160 | 0.0109 | 2.19% |

IC 衡量预测与实际收益的相关性，Rank IC 衡量排序相关性。ARR 是扣除交易成本后的年化超额收益。Alpha20 固定使用 20 个因子，Original Seed 在此基础上加入独立实现的任务原始因子。

**如何解读**　AutoQuant 在 Common 的平均 IC 和 Rank IC 最高，Holdout 的 ARR 由 Alpha20 领先。AutoQuant 比 Guided RD-Agent 的 Holdout ARR 高 0.30 个百分点，逐任务各胜 4 次，配对自助法 95% 区间为 −4.01 至 +4.50 个百分点。八项任务是观察结果后选出的，共享同一留出窗口，项目早期实验也看过该时段，现有结果不足以证明稳定的收益优势。

**案例 F005**　首次加入成交量因子时，配对实验的 Common IC 从 0.02659 升至 0.03128，但 Rank IC 下降，换手和成本上升。把短窗口从 5 日改到 3 日后，两种信号的日均排名相关性达到 0.925。下一轮因此改测去趋势后的成交量比值。这个案例展示了诊断结果如何改变下一步实验。[候选序列图](docs/final_report/figures/case_f005.pdf) · [逐任务结果](docs/final_experiment/tables/holdout_results.csv) · [配对统计](docs/final_experiment/tables/statistical_summary.json)

## 工作台与扩展

| 场景 | 支持的操作 |
| --- | --- |
| 研究规划 | 单条或每批最多 100 条独立假设，可自主推进、逐项审批或在非试用模式按证据收敛 |
| 对照实验 | 冻结基准因子，使用 LightGBM、XGBoost、LinearModel 或 MLP，可取消训练与评估 |
| 结果复核 | 查看逐日曲线、分段 Rank IC、因子相关性、滚动验证、审批记录和跨轮结论 |
| 数据与执行 | A 股组合回测、普通期货研究模拟、因子沙盒、可配置计算队列、Windows 试用模式 |
| 自动化 | [无界面 CLI](docs/HEADLESS_RESEARCH_CLI.md) 支持启动与恢复，[因子基准](docs/FACTOR_RESEARCH_BENCHMARK_V2.md)用于独立评测 |

期货模拟未完整建模保证金、合约乘数、逐日结算、真实换月与手续费。历史回放和模拟结果仅供研究。

## 配置与排错

- **页面无法打开**　检查[服务状态](http://127.0.0.1:8000/api/health)和 `frontend/dist`。端口占用时在启动命令末尾加 `-Port 8001`，同步更换浏览器端口。
- **找不到字段**　核对[配置模板](.env.example)和行情目录。运行 `.\.venv\Scripts\python.exe scripts/doctor.py` 会同时检查两个市场，仅安装股票时会报告缺少期货文件。
- **状态与隐私**　`datasets/` 存放行情，`.runtime/` 保存研究历史、因子库和产物。请备份后者。默认服务仅供本机使用，无账号认证。浏览器密钥暂存于当前标签页，切勿写入研究文本或提交到 Git。参见[安全说明](SECURITY.md)。

## 开发与贡献

从 [React 工作台](frontend/src/ResearchWorkbench.tsx) 跟到 [HTTP 接口](backend/app/research_v2/api.py)、[研究运行时](backend/app/research_v2/runtime.py)和 [Qlib 适配层](backend/app/integrations/qlib/)。新增研究能力可从[阶段目录](backend/app/research_v2/stages/)入手。

[开发环境](docs/setup.md) · [贡献指南与测试命令](CONTRIBUTING.md) · [模型参数](models/README.md) · [源码打包](docs/github-publishing.md)

## 学术引用

如果在论文或基准测试中使用 AutoQuant，欢迎引用下列报告，并注明软件的 Git 提交、数据版本及评估窗口。引用是学术建议，不是额外的许可条件。

> AutoQuant Project. (2026, December). [*AutoQuant: A Trace-Based Framework for Autonomous Quantitative Factor Discovery*](docs/final_report/AutoQuant_Research_Report.pdf).

[BibTeX](CITATION.bib) · [GitHub 引用元数据](CITATION.cff)

## 金融风险声明

本项目仅供研究和教学，不提供投资建议、交易指令或收益保证。模型可能生成有误的公式或解释。回测可能受样本选择、过拟合、数据缺失、流动性和交易成本影响，历史表现无法保证未来收益。实际交易可能损失本金。请独立核验数据、代码和结论，并自行承担投资决策风险。

## 许可证

AutoQuant 原创软件采用 [Apache License 2.0](LICENSE)。再分发时请遵循许可证条款并保留适用的[归属声明](NOTICE)。第三方代码、外部项目补丁、行情、研究报告、图表和实验档案按各自权利与授权处理，不随软件一并授予使用权。
