# 量化研究工作台

本地 Web 应用：通过 Deep Agents 驱动的 AI Research Assistant 讨论假设、设置实验、审批、查询历史和控制训练；底层仍由原研究服务、LangGraph 阶段模块和 Microsoft Qlib 执行量化研究。支持股票与期货研究、因子沙盒和人工审批。架构及恢复边界见 [对话研究架构](docs/conversation-architecture.md)。

## 本地运行

当前本机 `.conda-env` 使用 Python 3.12；前端使用 Node.js 22.12 或更新版本（测试使用 Vitest 5）。从项目根目录启动后端：

```powershell
cd backend
& '..\.conda-env\python.exe' -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

开发前端另开终端：

```powershell
cd frontend
npm ci
npm run dev -- --port 5173 --strictPort
```

开发页面为 http://127.0.0.1:5173/，健康检查为 http://127.0.0.1:8000/api/health。启动前检查端口，避免重复启动。后端重启会中断未完成研究，确认没有运行中或等待审批的研究后再重启。

## 构建后的本地运行

在 `frontend/` 执行 `npm ci` 和 `npm run build`，将生成的 `frontend/dist/` 保留在项目中。然后按上面的后端命令启动单个服务，打开 http://127.0.0.1:8000/；后端在构建产物存在时同时提供页面和 API。开发服务器仍可单独使用。

本项目尚未提供独立安装程序或自动打包脚本。发布时需另行确定 Python/Node 环境和数据交付方式；不要把 `.conda-env`、密钥、用户数据库、模型、历史快照、日志或原始行情数据直接打进公开发行包。仅复制源码和前端构建产物不能提供完整行情数据。

如需新建 Python 环境，可先运行 `python -m pip install -r backend/requirements.txt`，新增依赖包括 Deep Agents 与 LangChain Anthropic 适配器。MLP 使用 PyTorch CPU，安装包体积较大；新环境的安装、Qlib 与各模型仍需在目标机器验证。项目当前开发环境并非完整依赖锁定文件。

## 对话研究模式

开始页保留新建研究、选择历史研究、查看 Feature 和因子库入口；打开研究后才显示左侧研究工作区与右侧聊天。DeepSeek API Key 在弹窗中设置，可更改或清除，仅缓存在当前浏览器标签页的 `sessionStorage`，切换页面及刷新时无需重复输入。方案审批与实验配置在聊天内完成；实验参数和对照因子先显示摘要，再按需打开编辑弹窗。聊天中“停止 Agent 回复”只停止当前回复；“停止实际计算”作用于原计算队列或 Qlib 子进程。

## 研究与数据

- 在因子沙盒中管理内置、手动和研究所得因子。实验准备时选择对照组因子并确认，实验组使用相同对照因子并加入本轮新因子。已确认的选择按研究和迭代保存快照。
- 股票与期货使用各自的字段目录和日历。股票行情位于根目录 `data/`；期货普通合约数据位于 `data_future/`，期货开发池的选择方式见 `data_future/development_pool/README.md`。
- 默认预测标签是 `Ref($close, -2) / Ref($close, -1) - 1`，即 t+1 收盘至 t+2 收盘的单日收益。训练、验证、测试区间末尾分别剔除两个交易日标签。不支持自动替换为其他持有期标签。
- 股票使用 Qlib 的 TopkDropoutStrategy 评估。期货当前只提供明确标注的研究性收益模拟，尚未实现保证金、合约乘数、到期和真实换月交易等期货回测规则。抽样数据检查不保证全部合约和日期完整。
- 因子表达式仅允许使用当前市场注册的字段和受限 Qlib 算子；不会执行模型生成的任意 Python。实验组与对照组的预测日期和标的范围必须一致。
- 模型和实验记录保存在 `data/mlruns/`，曲线在 `data/charts/`，因子库在 `data/factor_sandbox.sqlite3`，历史快照在 `cache/research/`。这些都是本地用户数据，应按需备份。LangGraph 检查点在内存中，重启后历史可查看但未完成研究不能继续。
- DeepSeek API Key 在当前浏览器标签页临时缓存，后端仅在服务进程内存中用于该研究，不写入研究快照。请勿将密钥、Token 或包含密钥的文件提交、打包或打印。

## 验证

```powershell
cd backend
& '..\.conda-env\python.exe' -m pytest -q tests
```

```powershell
cd frontend
npm test
npm run build
```

仅有源码中的测试通过不代表真实行情完整、期货回测已经实现或目标机器上的打包和安装已经验证。
