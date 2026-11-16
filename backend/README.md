# 后端结构

研究按五个阶段运行。每个阶段在 `app/modules/<阶段>/` 下维护自己的输入、输出契约和阶段实现，编排层负责连接它们，不负责实现因子或运行 Qlib。

```text
app/
  main.py                    HTTP API、事件流和服务入口
  agent/                     Deep Agents Runtime、受限 Skills、Typed Tools、对话存储与结构化交互
  modules/
    hypothesis/              研究请求解析、因子和实验设置
    preparation/             实验设置、数据和模型准备
    experiment/              实验组与对照组训练
    evaluation/              信号分析与回测
    reflection/              根据结果提出下一轮方案
    implementation/          预留实现阶段（当前主流程未使用）
    validation/              预留验证阶段（当前主流程未使用）
  orchestration/             工作流状态、阶段输入、审批与迭代路由
  services/                  研究任务、内存密钥和历史快照生命周期
  integrations/qlib/         Qlib 数据、模型、训练及评估适配
  llm/                       DeepSeek 网关及共享提示资料
  contracts/                 共享基础契约及旧导入路径的兼容导出
  core/                      统一路径配置、事件总线等共享能力
```

阶段目录中的 `contracts.py` 定义输入与输出，`module.py` 定义阶段接口及模拟或真实实现；假设和反思还包含 LLM 实现与路由。`preparation/settings.py` 负责合并解析出的实验设置。`orchestration/stage_inputs.py` 是工作流状态到阶段输入的转换边界，`graph.py` 管理执行顺序和审批。Deep Agents 用这些现有业务能力作为工具，自主处理聊天，不把五阶段 Graph 当作每条消息的总控制器。

Qlib 训练和回测仍通过原有子进程入口运行；统一路径由 `app/core/config.py` 解析；研究快照格式、API 和旧的 `app.contracts.research` 导入保持兼容。历史研究使用内存工作流检查点，服务重启后不能恢复未完成研究；调试时先检查是否有运行中或等待审批的研究。API 密钥只存于运行中的服务内存，不放入快照或日志。

测试与运行命令见项目根目录的说明。修改阶段行为时，同时检查相应契约、工作流测试和真实 Qlib 子进程边界。
