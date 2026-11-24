# 注册研究阶段

每个子目录对应一个稳定的能力 ID。例如，`experiment/` 对应 `stage.experiment`，已保存的提案和研究节点都引用这个 ID。

1. 在 `stage.json` 填写名称、适用条件、输入产物组合、审批要点、Skill 和是否调用模型。阶段表和 Agent 工具共用这份描述。排序字段 `order` 只影响阶段表的展示顺序。
2. 在同目录的 `stage.py` 导出 `stage = define_stage(...)`。分别提供提案参数、冻结后的运行输入、输出的 Pydantic 模型，以及预检和执行函数。预检负责检查输入的数量、类型、来源、轮次和样本范围。执行函数消费审批时冻结的输入并返回 `Result`。
3. 在 `frontend/src/stages/<同名目录>/` 提供 `Result.tsx` 和 `Approval.tsx` 的默认导出。审批组件通过 `onEdit` 和 `onDecide` 提交操作，可复用 `ApprovalFrame`。正式页面绑定版本化审批接口，阶段表的沙盒绑定本地状态。`example.ts` 可提供沙盒示例。
4. 独立分析阶段可在 define_stage 中设置 artifact_type="StageReport"。聚合报告按产物类型接收同轮、同假设的报告或模型回测，并保留来源 ID。

后端在启动时发现阶段，前端在构建时发现卡片。单次审批的版本、摘要、执行队列和结果存储继续由研究运行时统一管理。

需要更新研究迭代汇总的阶段可通过 `define_stage(iteration_update=...)` 返回 `IterationSummary` 的局部更新。运行时按已审批输入的轮次，在同一事务内提交产物和汇总。模型回测记录测试窗内实验组的 Rank IC、累计收益和最大回撤。迭代交接从冻结的反思输入记录本轮假设评价。同一轮反复执行时，每个阶段以最后成功提交的结果更新自己负责的字段。
