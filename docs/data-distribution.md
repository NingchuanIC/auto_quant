# 数据分离与组内交付

## 三类资源

| 类别 | 默认位置 | Git | 共享给组员 |
|---|---|---|---|
| 源码、文档、提示词、Agent Skills、模型参数说明 | backend / frontend / docs / models / scripts | 是 | GitHub 仓库 |
| 股票、期货行情与数据集元信息 | datasets/stock、datasets/futures | 否 | 独立行情 ZIP |
| 聊天、研究快照、因子库、账号、模型、图表 | .runtime | 否 | 各自生成，单独备份 |

测试用字段定义位于 `backend/tests/fixtures`，只是契约元信息，无行情和账号；生产代码从实际数据集读取目录，不回退到测试 fixtures。

## 配置

| 变量 | 默认值 | 职责 |
|---|---|---|
| QUANT_DATASETS_ROOT | datasets | 共享数据根目录 |
| QUANT_STOCK_DATA_ROOT | 数据根/stock | 股票数据，可独立覆盖 |
| QUANT_FUTURE_DATA_ROOT | 数据根/futures | 期货数据，可独立覆盖 |
| QUANT_STATE_ROOT | .runtime | 聊天、历史快照与试用账号 |
| QUANT_ARTIFACT_ROOT | 状态根/outputs | MLflow 模型、预测、标签、图表 |
| QUANT_FACTOR_DB | 状态根/factor_sandbox.sqlite3 | 个人因子库 |
| QUANT_FRONTEND_DIST | frontend/dist | 前端静态构建产物 |

行情可以由多人共享读取，个人状态和计算产物必须分别配置。数据导入和开发池重建是显式维护操作，会写行情目录；不要与研究计算同时修改数据。

## 用公开日线样本运行股票研究

在仓库根目录，用已安装后端依赖的 Python 执行以下命令。第一条命令下载约 197 MB 的历史行情，核对 SHA-256 后安装到配置的股票数据目录（默认 `datasets/stock`）。第二条检查开发池的每只股票、每个字段和每个交易日。

```shell
python scripts/install_stock_sample.py
python backend/scripts/verify_test250.py
```

也可以从[上游 Qlib 日线快照](https://github.com/SunsetWolf/qlib_dataset/releases/download/v2/qlib_data_cn_1d_latest.zip)取得 ZIP，再用 `python scripts/install_stock_sample.py --archive <ZIP路径>` 离线安装。脚本会保留已有行情目录。需要并存时，用 `--target` 指定新目录，再将 `QUANT_STOCK_DATA_ROOT` 指向它。

样本包含复权开高低收、成交量、日涨跌幅和复权因子。它保留上游交易日历和股票池，并生成供默认设置使用的 `test250`。开发池取 2017-07-03 至 2019-04-26 全部交易日基础字段均完整的 A 股，按代码的稳定哈希排序选 250 只。这个事后筛选有存续偏差，适合验证研究流程。涉及估值、流通股本或期货的研究需要另行提供对应数据。

## 行情包内容

```text
auto-agent-datasets.zip
├── MANIFEST.json                  每个文件的路径、字节数、SHA-256
├── stock/
│   ├── features/                  16 个字段的 field-first Qlib 二进制及定义
│   ├── qlib_cn/                   日历、股票池与 test250 元信息
│   └── extra_features/            原有额外字段，完整保留
└── futures/
    ├── features/                  15 个字段的二进制及定义
    ├── qlib_cn/                   独立日历、全部合约与 main_dev 开发池
    ├── raw/                       原始日历、合约、分年度日线
    ├── conversion/                转换检查结果
    ├── development_pool/          开发池逐日选择与元信息
    ├── contracts.csv / .parquet
    ├── instrument_mapping.parquet
    ├── data_quality.json / manifest.json
    └── README.md
```

数据包包含所有现有行情和期货原始资料；不包含模型、聊天数据库、账号、研究快照、采集 Token、临时下载进度或缓存。原股票采集脚本已移至 `backend/scripts/import_tushare_daily_basic.py`。

ZIP 是标准 ZIP64/Deflate。打包程序在完成前重新读取 ZIP，逐文件核验大小与 SHA-256；只有验证通过才把 `.partial` 改名为正式文件。传输时把旁边的 `.sha256` 文件一起发送。校验和用于完整性检查，不提供来源签名。

## 组员接收

可先用 PowerShell `Get-FileHash 文件.zip -Algorithm SHA256` 与收到的 `.sha256` 核对，再用项目脚本完整校验并解压：

```powershell
python scripts/release.py unpack D:/Downloads/auto-agent-datasets.zip --target D:/quant-data
```

目标必须为空，脚本拒绝覆盖已有行情。然后在根目录 `.env` 设置：

```dotenv
QUANT_DATASETS_ROOT=D:/quant-data
QUANT_STATE_ROOT=.runtime
```

运行 `python scripts/doctor.py` 和 `python backend/scripts/verify_test250.py` 检查连接。

## 维护者重新打包

```powershell
python scripts/release.py data --root datasets --output .dist/auto-agent-datasets-v2.zip
python scripts/release.py verify .dist/auto-agent-datasets-v2.zip
python scripts/release.py source --output .dist/auto-agent-source-v2.zip
```

打包程序使用显式数据目录清单和源码清单，拒绝覆盖已有交付包。源码导出读取 Git 已跟踪及未忽略文件，包含当前未提交修改，不携带 `.git` 历史。输出目录和数据目录被 `.gitignore` 排除。不要 `git add -f datasets` 或 `git add -f .dist`。

## 本机旧记录兼容

本次工作站保留 `cache/research`、`cache/conversations.sqlite3`、`cache/trial`、`data/mlruns`、`data/charts`、`data/factor_sandbox.sqlite3` 的原位置，并写入本机 `.env` 明确映射。新组员不收到此 `.env`，使用模板会自动创建自己的状态空间。

MLflow 的部分元信息和历史快照含原始绝对 artifact URI，因此没有直接移动或改写既有模型记录。备份个人状态时要同时保留 `.env` 对应目录；停服务后备份 SQLite、历史和模型，不能只备份聊天库。

清理目录名带 `cache` 的内容前必须区分持久化记录；本次只清理旧打包探针、测试临时目录、浏览器预览缓存等可再生内容，必要回归源码仍保留。
