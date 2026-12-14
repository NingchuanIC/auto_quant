# 环境配置与运行

## 支持基线

推荐使用 Windows x64、Python 3.12 x64、Node.js 22.12+ 和 npm 10+。新机器不复制 `.conda-env`、`.deps` 或 `node_modules`。

`requirements.txt` 描述运行依赖；`requirements-dev.txt` 添加 pytest；`requirements-data.txt` 添加 Tushare 与 Parquet 支持。`constraints-windows-py312.txt` 固定本机依赖闭包版本，降低组内版本漂移；它不是跨平台、带下载哈希的 lockfile。前端用 `package-lock.json` 和 `npm ci` 固定依赖。其他操作系统的二进制包需要独立验证，试用模式仅支持 Windows。

## 创建环境

以下命令均在项目根目录执行，不依赖 PowerShell 激活脚本。

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install "torch==2.15.0+cpu" --index-url https://download.pytorch.org/whl/cpu
.\.venv\Scripts\python.exe -m pip install -r backend/requirements.txt -c backend/constraints-windows-py312.txt
.\.venv\Scripts\python.exe -m pip check
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

CPU PyTorch 可运行 MLP，无需 CUDA。不要省略 Torch 或其他三种模型依赖，否则会损失模型功能。若当前镜像没有约束文件中的版本，先检查 Python 版本、官方包源和网络，不要直接删除约束后混用未经验证的包。

需要维护数据时：

```powershell
.\.venv\Scripts\python.exe -m pip install -r backend/requirements-data.txt -c backend/constraints-windows-py312.txt
```

环境配置由 `backend/app/core/config.py` 统一加载：**操作系统环境变量 > 根目录 `.env` > 内置默认值**。相对路径始终以仓库根目录为准，主进程、子进程和命令行工具一致。修改配置后重启后端；不要在研究运行中修改数据目录。

## 放置数据并启动

初次体验请按[快速开始](../README.md#快速开始)打开模拟演示，或安装[公开股票样本](data-distribution.md#用公开日线样本运行股票研究)。以下命令适用于已有完整行情包且目标目录为空的情况。

```powershell
.\.venv\Scripts\python.exe scripts/release.py unpack .dist/auto-agent-datasets.zip --target datasets
.\.venv\Scripts\python.exe scripts/doctor.py
npm --prefix frontend ci
npm --prefix frontend run build
powershell -ExecutionPolicy Bypass -File scripts/start.ps1
```

`start.ps1` 依次选择 `.venv`、本机遗留 `.conda-env`、PATH 中的 Python，也可显式传入 `-Python .venv/Scripts/python.exe -Port 8001`。只启动后端前台进程，Ctrl+C 结束。构建后的页面由 FastAPI 一并提供，访问 `http://127.0.0.1:8000/`；常规模式 API 文档在 `/docs`，健康检查在 `/api/health`。

也可以手动运行：

```powershell
Set-Location backend
..\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1
```

不要使用多个 worker：研究、检查点、事件、试用队列与会话都有进程内状态。重启会中断未完成研究；应用没有承诺断点续跑。

## 前端开发

后端启动后，另开终端：

```powershell
npm --prefix frontend ci
npm --prefix frontend run dev -- --port 5173 --strictPort
```

访问 `http://127.0.0.1:5173/`。后端换端口时，在启动 Vite 的终端设置 `$env:API_PROXY_TARGET='http://127.0.0.1:8001'`。该变量由 Vite 配置读取，不由后端 `.env` 加载。前端通过同源 `/api` 调用，不写死后端绝对地址。生产构建包含全部 UI 功能。

## 数据维护入口

- `python backend/scripts/import_tushare_daily_basic.py --help`：Tushare 每日指标导入、断点续传与字段发布。Token 从 shell 环境 `TUSHARE_TOKEN` 或隐藏输入读取。只运行现有行情不需要 Token。
- `python backend/scripts/build_future_pool.py`：从期货原始数据生成主力开发池；读取上一交易日持仓量，保留原始数据。
- `python backend/scripts/scan_stock_quality.py`：从股票原始字段重建完整性掩码，输出到状态目录 `maintenance`。
- `python backend/scripts/build_stock_pool.py`：根据上述掩码重建固定 test250 开发池；已有池文件时拒绝覆盖。该池使用回溯完整性筛选，存在幸存者与完整性选择偏差，不代表无偏股票全集。
- `python backend/scripts/verify_test250.py`：只读检查默认股票池所有字段、标的与日期。
- `python scripts/doctor.py`：依赖一致性、路径、字段文件和前端构建状态检查；不替代全量行情质量审计。

## 验证

```powershell
.\.venv\Scripts\python.exe -m pip install -r backend/requirements-dev.txt -c backend/constraints-windows-py312.txt
.\.venv\Scripts\python.exe -m pytest -c backend/pytest.ini backend/tests
npm --prefix frontend test
npm --prefix frontend run build
$env:QUANT_TRIAL_MODE='1'
.\.venv\Scripts\python.exe -m pytest -c backend/pytest.ini backend/tests/test_trial_access.py
Remove-Item Env:QUANT_TRIAL_MODE
```

测试不会读取个人状态，临时目录结束后清理。主回归使用假的 LLM 和字段元信息；数据采集测试未安装 Tushare 时跳过。显式付费翻译评估见 `backend/tests/evaluate_hypothesis_translation.py`，不属于默认测试命令。

## 常见问题

| 现象 | 处理 |
|---|---|
| 页面 404 | 先 `npm --prefix frontend run build`，再启动后端 |
| `/api/health` 正常但模型不可用 | 运行 doctor 和 pip check；检查是否选错 Python |
| 字段为空或目录缺失 | 检查解压后是 `数据根/stock`、`数据根/futures`，不要多套 ZIP 文件名目录 |
| 端口被占用 | 保留正在运行的服务，或用 `-Port` 指定其他端口 |
| DeepSeek 请求失败 | 在网页设置 Key，检查网络；不要把 Key 写入 Git |
| MLP 很慢 | CPU 训练调整步数、批大小和样本区间，保持实验组与对照组条件一致 |
| 异步测试卡在 socketpair | 检查执行器是否禁止本机回环 socket；需允许本机通信，不是业务代码超时 |
| 新训练提示 Run not found | 输出路径的任一上级目录不能命名为 `artifacts`；当前 MLflow 会拒绝该位置，使用默认 `outputs` |
| 旧模型找不到 artifact | 恢复旧 `QUANT_ARTIFACT_ROOT`；MLflow 元信息含绝对路径，不能直接搬目录 |

试用账号与临时 HTTPS 隧道说明见 [试用模式](trial-access-design.md)。本次整理未替用户开启对外服务。
