# 量化研究工作台

基于 React、FastAPI、Deep Agents、LangGraph 与 Microsoft Qlib 的本地研究应用。通过聊天提出假设、确认实验方案、审批迭代，比较实验组与对照组，并保存因子和历史研究。

## 功能

- 股票与普通期货独立的数据、字段目录和交易日历；股票默认 `test250`，期货默认 `main_dev` 开发池。
- 聊天工作区、流式回复、结构化实验设置、人工审批、自动迭代、历史与诊断查询。
- 因子沙盒：内置因子、手工表达式、研究结果保存；按迭代冻结对照因子快照。
- LightGBM、XGBoost、LinearModel、MLP 四种模型；可停止的训练和评估子进程。
- 股票 Qlib 信号分析与组合回测；期货信号分析与研究性收益模拟。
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

收到 `auto-agent-datasets.zip` 后，使用下面的命令校验并解压到一个**空目录**。`datasets` 默认位于项目内且被 Git 忽略；也可以放在项目外，并在 `.env` 中设置 `QUANT_DATASETS_ROOT=D:/quant-data`。

```powershell
.\.venv\Scripts\python.exe scripts/release.py unpack D:/Downloads/auto-agent-datasets.zip --target datasets
.\.venv\Scripts\python.exe scripts/doctor.py
npm --prefix frontend ci
npm --prefix frontend run build
powershell -ExecutionPolicy Bypass -File scripts/start.ps1
```

打开 [本地工作台](http://127.0.0.1:8000/)。DeepSeek API Key 在网页弹窗输入；仅缓存在当前标签页 `sessionStorage` 和服务端运行内存。完整 AI 聊天、假设与反思需要可访问 DeepSeek 的网络和自己的 Key。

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

必要回归测试保留在开发层，运行应用无需安装 pytest。测试使用隔离的状态目录与字段元信息，不需要行情 ZIP，不调用付费 LLM。数据采集测试另需 `requirements-data.txt`。可选真实 LLM 评估脚本仍保留，只有显式执行才会请求模型。

## 功能边界

- 默认标签是 `Ref($close, -2) / Ref($close, -1) - 1`，即 t+1 收盘至 t+2 收盘的单日收益；训练、验证、测试区间末尾各剔除两个交易日。
- 期货目前是研究性收益模拟，未实现保证金、合约乘数、每日结算、真实换月交易与完整手续费模型。
- LangGraph 检查点和队列在内存中。重启后可以查看已保存历史，但不能继续未完成研究。停止 Agent 回复与停止实际计算是两个操作。
- 受限 Qlib 表达式不执行模型生成的任意 Python；实验组与对照组必须使用相同的预测日期和标的范围。
- 数据抽样检查、回归测试通过不等于全部行情无缺漏或策略具有投资收益。

## 文档

| 文档 | 内容 |
|---|---|
| [环境配置](docs/setup.md) | 安装、开发启动、模型依赖、故障处理 |
| [数据交付](docs/data-distribution.md) | ZIP 校验、外部路径、原始数据与个人状态 |
| [架构与解耦](docs/architecture.md) | 层次职责、调用方向、配置边界 |
| [模块契约](docs/module-contracts.md) | 阶段输入输出 |
| [对话架构](docs/conversation-architecture.md) | 聊天状态、Agent 工具、恢复边界 |
| [GitHub 发布](docs/github-publishing.md) | 干净源码包与上传命令 |
| [交付验证](docs/release-validation.md) | 本次验证范围与限制 |
| [贡献说明](CONTRIBUTING.md) | 团队分工与修改约定 |

本项目未指定开源许可证；不要擅自替作者添加许可。行情的使用与转发范围以原数据源授权为准。
