# 制作公开源码包

在仓库根目录执行。打包脚本需要 Git 和 Python 3.12，读取工作区里受版本控制及未被忽略的新文件。未提交的改动也可能进入源码包，请先检查文件清单。

~~~powershell
git status --short
git diff --check
$python = ".\.venv\Scripts\python.exe"
& $python scripts/release.py source --output .dist/AutoQuant-source.zip
& $python scripts/release.py verify .dist/AutoQuant-source.zip
Get-FileHash .dist/AutoQuant-source.zip -Algorithm SHA256
~~~

压缩包内的 `MANIFEST.json` 列出本次打包文件、字节数与 SHA-256。旁边的 `.sha256` 文件用于校验整个 ZIP。脚本拒绝覆盖已有文件，如需重复打包请更换输出名。仓库根目录的旧清单仅对应最初的交付快照。

## 发布前核对

1. 运行[贡献指南中的测试与构建](../CONTRIBUTING.md#本地验证)。核对两版 README、报告 PDF 和 CSV 一致。
2. 解压到新目录，确认没有密钥、行情、私人状态、模型、原始调用结果或本机配置。按[快速开始](../README.md#快速开始)启动模拟研究。
3. 源码包包含基准程序、报告、图表与精选结果。体积较大的三个补充 ZIP、原始归档与时间线单独管理。报告中的原始证据链接需要相应附件。行情分发见[数据说明](data-distribution.md)。
4. 直接公开 Git 仓库时，另行检查已跟踪文件和提交历史。忽略规则和 ZIP 筛选不会从 Git 历史移除文件。特别检查历史工具输出及含研究请求的附件。重新生成实验材料后，请在发布前将本机路径转为相对路径，核对 64 行回放指标，并更新 verification.json 中的分发包校验值。
5. 原创软件采用 [Apache 2.0](../LICENSE)。保留 [NOTICE](../NOTICE) 及引用文件，并单独确认报告、第三方组件和数据的再分发范围。

打包与校验只在本地执行，不会创建远程仓库、提交代码或上传文件。
