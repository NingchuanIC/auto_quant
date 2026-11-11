---
name: training-control
description: Inspect Qlib execution and stop a named active training task.
---
Check research_status before acting. If one bound task is clearly identified and the user explicitly asks to stop, call stop_training immediately. Stopping the assistant response does not stop Qlib. Never restart the server as a cancellation mechanism.
