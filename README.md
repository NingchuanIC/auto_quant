# 量化研究工作台

写下一句市场假设，即可建立可审计的量化实验。研究助手根据个人偏好、可用行情和已有证据选择下一项操作。工作台把实验设置、对照结果、证据来源和审批记录放在每个阶段内。React、FastAPI、Deep Agents 与 Microsoft Qlib 分别承担展示、编排、规划和计算。

## 功能

- 股票与普通期货独立的数据、字段目录和交易日历；股票默认 `test250`，期货默认 `main_dev` 开发池。
- 首页支持单句启动和每批最多 100 个独立假设，可保存个人研究偏好。默认自主推进、最多 3 轮，也可逐项审批，或在非试用环境按证据收敛。实验中可以接管后续提案、核查和修改参数。
- 阶段随研究实际进展出现。助手可在训练后检查验证样本的分段 Rank IC 或训练与验证损失差，也可根据证据结束、撰写报告或产生下一轮假设。数据、执行和契约错误会留下可追踪的中止原因。
- 各实验独立规划。单机默认同时执行 1 项 Qlib 计算，其余任务排队。可按机器容量设置 `QUANT_COMPUTE_SLOTS`，试用账户共享一个槽位。
- 因子沙盒：内置因子、手工表达式、研究结果保存；按迭代冻结对照因子快照。
- LightGBM、XGBoost、LinearModel、MLP 四种模型；可停止的训练和评估子进程。
- 沿用原评估模块的测试窗、IC、Rank IC、风险收益指标和曲线，支持股票 Qlib 组合回测与期货研究性收益模拟。
- Windows 可选试用模式：独立账号、私有研究空间、全局计算队列、子进程回收。

## 项目布局

```text
auto_agent/
├── backend/
│   ├── app/                 API、Agent、阶段契约、编排、服务、Qlib 适配
│   ├── scripts/             数据维护与试用管理
│   ├── tests/               离线回归测试与最小字段元信息
│   ├── requirements*.txt    运行 / 开发 / 数据采集依赖
│   └── constraints-windows-py312.txt
├── frontend/                React 源码、构建配置与依赖锁
├── scripts/                 启动、环境诊断、数据与源码打包
├── docs/                    安装、数据、架构、协作、发布说明
├── models/README.md         四种模型的参数说明（不是模型权重）
├── .env.example             路径配置模板
├── datasets/                本地行情；忽略，不上传 Git
├── .runtime/                个人数据库、历史、模型和图表；忽略
└── .dist/                   独立交付包；忽略
```

## 组员快速开始（Windows / PowerShell）

先安装 **Python 3.12 x64、Node.js 22.12+ 和 Git**。在克隆的项目根目录执行；不需要原作者的 Conda 环境。完整说明见 [环境配置](docs/setup.md)。

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install "torch==2.15.0+cpu" --index-url https://download.pytorch.org/whl/cpu
.\.venv\Scripts\python.exe -m pip install -r backend/requirements.txt -c backend/constraints-windows-py312.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

仅运行 A 股基础行情研究时，可在已安装后端依赖的环境运行 `python scripts/install_stock_sample.py`，下载并校验公开日线样本，再生成默认的 250 只股票开发池。覆盖区间和字段见[股票样本安装说明](docs/data-distribution.md#用公开日线样本运行股票研究)。

收到 `auto-agent-datasets.zip` 后，使用下面的命令校验并解压到一个**空目录**。`datasets` 默认位于项目内且被 Git 忽略；也可以放在项目外，并在 `.env` 中设置 `QUANT_DATASETS_ROOT=D:/quant-data`。

```powershell
.\.venv\Scripts\python.exe scripts/release.py unpack D:/Downloads/auto-agent-datasets.zip --target datasets
.\.venv\Scripts\python.exe scripts/doctor.py
npm --prefix frontend ci
npm --prefix frontend run build
powershell -ExecutionPolicy Bypass -File scripts/start.ps1
```

打开 [本地工作台](http://127.0.0.1:8000/)，先通过网页 API Key 弹窗配置 DeepSeek，再输入首条研究假设并选择股票或期货。提交后自动开始 Agent 回合，DeepSeek 根据假设生成会话标题。单机部署也可配置服务端环境变量 `DEEPSEEK_API_KEY`。浏览器传入的密钥仅缓存在当前标签页的 `sessionStorage` 和服务端运行内存。

开发前端：另开终端运行 `npm --prefix frontend run dev -- --port 5173 --strictPort`，访问 [开发页面](http://127.0.0.1:5173/)。Vite 将 `/api` 代理到后端 8000 端口。后端始终只运行一个 worker。

## 数据与状态

行情包包含股票 / 期货二进制行情、字段定义、股票池、交易日历、期货原始数据及质量元信息。**不包含**个人聊天、研究历史、模型权重、账号、浏览器缓存或密钥。详见 [数据交付与目录说明](docs/data-distribution.md)。

已有开发工作站的 `.env` 可把 `QUANT_STATE_ROOT` 指向旧 `cache`、`QUANT_ARTIFACT_ROOT` 指向旧 `data`、`QUANT_FACTOR_DB` 指向旧因子库。它们是私有持久化记录，不是可随意清理的缓存。新克隆默认使用 `.runtime`，不依赖旧目录。

## 验证与协作

```powershell
.\.venv\Scripts\python.exe -m pip install -r backend/requirements-dev.txt -c backend/constraints-windows-py312.txt
.\.venv\Scripts\python.exe -m pytest -c backend/pytest.ini backend/tests
npm --prefix frontend test
npm --prefix frontend run build
```

常规回归使用隔离的状态目录与字段元信息。数据采集测试另需 `requirements-data.txt`。可显式运行 `backend/tests/live_registered_stages.py`，用本地行情和真实 DeepSeek 验证完整迭代。

## 功能边界

- 默认标签是 `Ref($close, -2) / Ref($close, -1) - 1`，即 t+1 收盘至 t+2 收盘的单日收益。实验阶段使用审批中固定的训练、验证和测试窗口，评估使用该次实验的测试预测。
- 期货目前是研究性收益模拟，未实现保证金、合约乘数、每日结算、真实换月交易与完整手续费模型。
- V2 持久化会话、对话、审批、队列状态、事件和产物索引。重启后恢复排队操作，标记已开始且中断的计算，可审批后重试。
- 受限 Qlib 表达式不执行模型生成的任意 Python；实验组与对照组必须使用相同的预测日期和标的范围。
- 数据抽样检查、回归测试通过不等于全部行情无缺漏或策略具有投资收益。

## 文档

| 文档 | 内容 |
|---|---|
| [评估报告与迭代汇总](docs/research-evaluation/README.md) | 单次评估证据、跨轮比较口径与前端验证 |
| [因子 Benchmark](docs/FACTOR_RESEARCH_BENCHMARK_V2.md) | 独立运行入口、复现命令、V2 Pilot 与历史报告索引 |
| [环境配置](docs/setup.md) | 安装、开发启动、模型依赖、故障处理 |
| [数据交付](docs/data-distribution.md) | ZIP 校验、外部路径、原始数据与个人状态 |
| [V2 架构与迁移记录](docs/agent-v2-migration.md) | 运行链路、契约、扩展方式与测试记录 |
| [旧版架构](docs/architecture.md) | 旧五阶段流程与迁移兼容 |
| [模块契约](docs/module-contracts.md) | 阶段输入输出 |
| [对话架构](docs/conversation-architecture.md) | 聊天状态、Agent 工具、恢复边界 |
| [GitHub 发布](docs/github-publishing.md) | 干净源码包与上传命令 |
| [交付验证](docs/release-validation.md) | 本次验证范围与限制 |
| [贡献说明](CONTRIBUTING.md) | 团队分工与修改约定 |

本项目未指定开源许可证；不要擅自替作者添加许可。行情的使用与转发范围以原数据源授权为准。
