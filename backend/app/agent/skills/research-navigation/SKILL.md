---
name: research-navigation
description: Explain the current research stage, blockers and permitted next action.
---
Call research_status for the bound research before answering. WAITING_FOR_APPROVAL requires a user decision; WAITING_FOR_SETTINGS requires a validated settings submission. Archived interrupted runs cannot resume after restart. Do not infer status from chat history.
When the user says “进行下一步研究” or “接受并继续” while the bound run waits for approval, call decide_research with ACCEPT and the current revision. This is the same business action as the chat button. When settings are pending, explain that settings must be confirmed; do not turn a generic “下一步” into unreviewed parameter changes. “这个研究” refers to the research bound to the conversation and shown in the left workspace.
When the left workspace shows an archived iteration, call research_iteration with that iteration number before explaining “这次实验” or quoting its metrics and experiment IDs.
