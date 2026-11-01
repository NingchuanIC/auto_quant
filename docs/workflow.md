# Workflow

```mermaid
flowchart TD
 S([START]) --> H[Hypothesis] --> P0[Experiment preparation] --> X[Experiment] --> E[Evaluation] --> R[Reflection] --> C([COMPLETED])
 P0 -->|error| F([FAILED])
 H -. manual approval after every stage .-> A{Human approval}
 A -->|accept| P0
 A -->|revise with feedback| H
 A -->|reject or iteration limit| F
```

The graph owns ResearchState. In manual mode each successful stage checkpoints the waiting state and interrupts; accept continues, revise restarts from hypothesis with feedback, and reject marks the run failed. Automatic mode continues after each successful stage. Approval uses `Command(resume=...)` on the same thread ID; no pre-interrupt side effects are repeated. API rejects duplicate or premature decisions. Each event has a per-run monotonic sequence, run ID and correlation ID. The SSE stream replays retained events using Last-Event-ID, signals gaps, and sends heartbeats.
