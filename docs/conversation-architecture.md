# 对话研究架构

## 边界

右侧聊天使用真实 Deep Agents `create_deep_agent` 运行。DeepSeek 通过 Anthropic 兼容接口接入 `ChatAnthropic`；Skills 从 `backend/app/agent/skills/` 的受限只读虚拟文件空间加载。文件中间件只提供 `ls`、`read_file`、`glob`、`grep`，模型配置还排除文件修改、shell 和子 Agent 工具。工具绑定当前请求已认证的 `ResearchService` 和 `FactorLibrary`，不接受模型传入的账户路径。

原有 `ResearchService`、五阶段 LangGraph、Qlib 子进程、因子表达式白名单、股票和期货配置、计算队列及历史快照仍是业务执行层。Agent 不能直接改写图状态。聊天按钮与自然语言操作都调用这些服务，并使用当前研究状态校验阶段和版本。说明性问题没有写入授权；创建、审批、确认设置、停止训练和因子库修改需要用户当轮明确表达操作意图。

## 数据与协议

- `Research State`：`ResearchService` 和原 LangGraph 的真实状态；`<QUANT_STATE_ROOT>/research/` 保存历史快照。
- `Conversation State`：本地 `<QUANT_STATE_ROOT>/conversations.sqlite3`，试用账号各自的 `accounts/<user>/conversations.sqlite3`。SQLite 存消息、完整模型/工具消息上下文、回合事件和幂等 ID。
- `Pending Interaction`：由最新研究状态生成的审批、实验设置和停止计算卡片；实验设置草稿单独保存，并与研究 ID 和状态 revision 绑定。
- `Execution State`：原计算队列和 Qlib 子进程。停止 Agent 回复仅取消聊天任务；停止实际计算调用原 `ResearchService.stop_training`。

开始页保留新建研究、历史研究、Feature 和因子库入口；打开研究后才加载聊天。等待设置时，聊天先提供默认配置摘要和确认操作，实验参数及对照因子分别在弹窗中编辑。DeepSeek Key 只缓存在当前浏览器标签页，并在退出账号时清除；聊天记录与研究状态分别由服务端持久化。

开始页的自动审批按用户选定的轮次运行，直接使用已校验的当前实验配置，不会在实验设置阶段再次要求人工确认。人工审批研究如果在聊天中明确授权“后续全部自动迭代”，服务会以原计划轮次（未指定时至少三轮）或用户明确指定的目标轮次为界，逐项调用原有 `configure_preparation` 和 `approve` 接口。自动确认仅存在于当前服务进程，不构成研究检查点；“停止自动迭代”停止后续自动确认，已经启动的训练须另行使用停止计算操作。数据、表达式或阶段校验失败时，自动流程不会跳过失败。聊天中的“进行下一步研究”与按钮调用同一审批接口，仍以实际待审批阶段为准。

聊天请求带当前工作区的研究 ID 和所选迭代轮次；Agent 查询该轮真实记录后再解释“这个研究”“这次实验”。左侧显示研究 ID，实验阶段分别显示实验组与对照组实际 Qlib 实验 ID、记录器 ID；训练前不生成占位 ID。

`POST /api/chat/conversations/{id}/turns/start` 创建后台 Agent 回合，`GET /api/chat/conversations/{id}/turns/{request_id}/events` 通过 SSE 发送已持久化的真实文本、thinking、工具、可访问研究引用和完成事件。事件有递增 ID，可在断线后重放；引用与消息一同持久化，可跳回左侧研究工作区。卡片通过 `GET .../interaction` 获取当前结构化状态，`POST .../actions` 用 action ID 和状态 revision 防重复与拒绝过期操作。刷新时先恢复对话及待处理回合，再重新读取研究状态。

模型返回的 thinking 作为单独事件和消息字段展示，默认折叠；没有返回 thinking 时不会伪造。工具调用续接所需的完整模型消息（包括 thinking 块及签名）保存在账户内的 Agent 上下文中，不把仅供显示的文本重新构造为模型消息。

## 恢复边界

聊天记录和已完成 Agent 上下文可在服务重启后继续使用。重启时仍未完成的 Agent 回合会标记为中断。原 LangGraph 使用内存检查点，历史快照不能恢复未完成的研究工作流；Qlib 子进程也不能凭聊天记录恢复。UI 和 Agent 必须分别查询真实研究状态与计算状态，不能把聊天恢复描述成研究执行恢复。

## 本地验证

安装 `backend/requirements.txt`，其中新增 Deep Agents 与 LangChain Anthropic 适配器；前端运行 `npm ci`。运行后端与前端的方法见根目录 README。自动化测试使用临时数据库、模拟模型和隔离的训练样本，不使用已有研究数据启动训练。后端源码修改不会自动加载新接口；重启前应确认没有正在执行或等待人工操作的研究。

真实 DeepSeek thinking、工具循环和股票/期货完整训练链路需要在可控环境中分别验收。不得在生产数据上用自动化测试启动耗时训练。期货仍是研究性收益模拟，不是完整期货交易回测。
