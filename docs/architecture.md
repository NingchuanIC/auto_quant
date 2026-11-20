# 旧版架构与解耦边界

当前网页入口使用 V2 Research Session。V2 的实际组件、审批链路及 Worker 复用范围见 [AutoAgent V2 架构与迁移记录](agent-v2-migration.md)。

本项目采用前后端分离、阶段契约与独立计算子进程。此次整理集中解除文件路径、行情与个人状态、开发环境与运行依赖之间的耦合；保留现有接口与研究算法。

```mermaid
flowchart TD
    UI[React 工作区] -->|HTTP / SSE| API[FastAPI]
    API --> Agent[Deep Agents 对话与工具]
    Agent --> Research[ResearchService]
    API --> Research
    Research --> Graph[LangGraph 阶段编排]
    Graph --> Modules[假设 → 准备 → 实验 → 评估 → 反思]
    Modules --> LLM[LLM Gateway / DeepSeek]
    Modules --> Qlib[Qlib 适配层]
    Qlib --> Workers[训练 / 评估子进程]
    Workers --> Market[股票 / 期货行情]
    Workers --> Artifacts[模型 / 预测 / 图表]
    Research --> State[研究快照 / 因子库]
    Agent --> Chat[聊天数据库]
```

## 职责与依赖方向

| 层 | 目录 | 负责 | 变更约束 |
|---|---|---|---|
| UI | frontend/src | 展示、交互、typed API、事件消费 | 不访问本地数据库，不实现研究算法 |
| HTTP | backend/app/main.py | 请求校验、路由、事件流、静态文件、试用认证 | 业务委托给服务与 Agent |
| Agent | app/agent | Deep Agents、受限 Skills、typed tools、聊天存储与审批交互 | 通过工具调用已有研究能力 |
| 业务服务 | app/services | 研究生命周期、历史、因子库、队列、账号 | 可注入阶段实现与存储路径 |
| 编排 | app/orchestration | 工作流状态、阶段输入转换、审批与迭代路由 | 不实现 Qlib 算法 |
| 阶段 | app/modules | 每阶段 contracts.py、module.py 与 LLM 路由 | 阶段之间通过契约传递，不相互调用 |
| 计算适配 | app/integrations/qlib | 数据准备、表达式约束、模型、训练与评估 | JSON 协议连接可取消子进程 |
| LLM | app/llm | provider、gateway、共享提示词 | 密钥不进入快照和事件 |
| 配置 | app/core/config.py | 环境变量、.env、统一绝对路径 | 不创建数据库，不依赖业务模块 |

实际主流程为假设、准备、实验、评估、反思五阶段。`implementation`、`validation` 是既有扩展占位，保留以兼容导入，但不是当前执行阶段。`app/contracts/research.py` 保留旧契约导入路径。

## 文件系统边界

所有数据与状态路径由 `core/config.py` 一次解析。Feature catalog、准备器、训练 worker、评估 worker、图表 API、因子库和维护脚本都消费配置；期货不再通过股票目录的父目录推断位置。子进程继承环境，且独立读取同一根目录 `.env`。

`datasets` 只存行情，`.runtime` 存个人状态与运行产物；`models/README.md` 和 Agent Skills 是源码资产，不随数据包移动。前端生产产物可单独配置位置，开发请求使用 Vite `/api` 代理。

## 已保留的行为

股票与期货分别校验字段、日历、标的池；实验组与对照组保留共同样本及标签边界；保存因子使用迭代快照；模型参数与股票/期货默认日期不变。训练和评估仍使用当前 Python 解释器启动独立进程，可停止并回收。试用模式账号隔离与 FIFO 单槽计算队列不变。

## 持久化与并发限制

聊天存在 SQLite，研究历史保存 JSON，模型/预测/标签由 Qlib 的 MLflow Recorder 管理，曲线保存 JSON。LangGraph 检查点、运行任务、事件缓冲、队列和会话并非全部持久化；历史快照不代表可以恢复未完成工作。研究事件最多保留 500 条，SSE 重连带事件 ID 并提示回放缺口。

必须单后端进程运行。常规模式无登录认证，默认只监听本机；Windows 试用模式额外提供登录与账号隔离。系统没有分布式计算队列，也没有宣称所有存储均支持跨机器热迁移。

后续扩展原则见 [extension-guide.md](extension-guide.md)，完整模块输入输出见 [module-contracts.md](module-contracts.md)。
