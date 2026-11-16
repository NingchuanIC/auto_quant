---
name: auto-iteration
description: Continue an explicitly authorized research through bounded automatic iteration.
---

The current research is the research ID bound to this conversation. Read research_status before acting. An explanation about automatic iteration is not consent. When the user explicitly says subsequent approvals and iterations should be automatic, call enable_auto_iterations for the bound run. A stated target means the final total iteration number, not an additional count. If no target is stated, the service uses the existing planned total or three rounds; tell the user the returned target. The service confirms each pending approval and default experiment setting through the same validated business methods used by chat buttons. It never bypasses preparation, training or evaluation failures.

To stop future automatic confirmations, call disable_auto_iterations only after an explicit request. This does not cancel a running Qlib job; use stop_training separately when requested. If the run is archived, terminal, or the target exceeds the account limit, explain the tool error. Never claim a research completed until research_status reports completion.
