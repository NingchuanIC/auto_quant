# 贡献指南

请先阅读[快速开始](README.md#快速开始)。使用独立的 `.env` 和 `.runtime`，将本地绝对路径留在配置文件中。报告问题时请提供操作系统、Python 和 Node.js 版本、最小复现步骤、预期结果与实际结果。涉及私密数据时先阅读[安全说明](SECURITY.md)。

## 从哪里开始读代码

| 要排查的问题 | 阅读顺序 |
| --- | --- |
| 页面为什么没有刷新 | [工作台](frontend/src/ResearchWorkbench.tsx) → [客户端](frontend/src/researchApi.ts) → [会话 API](backend/app/research_v2/api.py) → [事件与快照](backend/app/research_v2/store.py) |
| 下一步实验怎样产生 | [规划器](backend/app/research_v2/agent.py) → [阶段注册](backend/app/research_v2/registered_stages.py) → [阶段定义与实现](backend/app/research_v2/stages/) |
| 谁批准了哪个版本 | [请求契约](backend/app/research_v2/contracts.py) → [提案、审批与执行](backend/app/research_v2/runtime.py) |
| 特征、标签和回测怎样计算 | [Qlib 适配层](backend/app/integrations/qlib/) → [离线回归](backend/tests/) |
| 命令行与论文评测如何连接 | [CLI](backend/app/cli/) → [基准程序](benchmarks/factor_research_v2/) → [报告](docs/final_report/) |

工作台由 [main.tsx](frontend/src/main.tsx) 挂载。后端 [main.py](backend/app/main.py) 同时服务当前会话接口与旧版运行接口。修改公共契约时请检查两端消费者。研究运行时对 `CODE_FILES` 的文件内容计算版本摘要，单纯格式化这些文件也会改变摘要。

## 本地验证

在项目根目录执行。常规回归使用隔离状态和测试字段，不需要付费模型调用。

~~~powershell
$python = ".\.venv\Scripts\python.exe"
& $python -m pip install -r backend/requirements-dev.txt -r backend/requirements-data.txt -c backend/constraints-windows-py312.txt
& $python -m pip check
& $python -m pytest -c backend/pytest.ini backend/tests
npm --prefix frontend test
npm --prefix frontend run build
~~~

- 开发 UI 时，保持后端在 8000 端口运行，另开终端执行 `npm --prefix frontend run dev -- --port 5173 --strictPort`。访问 [Vite 页面](http://127.0.0.1:5173/)，请求通过代理送到后端。
- 涉及试用模式时，另开 PowerShell，设置 `$env:QUANT_TRIAL_MODE = "1"` 后运行 `.\.venv\Scripts\python.exe -m pytest -c backend/pytest.ini backend/tests/test_trial_access.py`。
- 修改行情、标签或对齐逻辑时，补充边界样例，并使用有权访问的行情做小规模核对。记录数据版本与日期范围。

## 提交改动

在独立分支提交，每个 PR 说明动机、行为变化、验证结果和已知限制。界面改动可附脱敏截图。请检查 `git diff --check` 和 `git status --short`，排除凭据、行情、个人数据库、模型、原始调用记录和无关格式化。修改研究统计时请同时注明任务集合、时间窗和指标口径。
