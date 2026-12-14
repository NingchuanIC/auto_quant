# Supplementary materials

The lightweight source distribution includes the tables and receipts below. The three optional archives are distributed separately. Extract the evidence ZIPs together to obtain a single portable evidence tree.

| Artifact | Contents |
| --- | --- |
| [research_evidence.zip](research_evidence.zip) | The original formal report and F001–F008 task reports, all structured statistics and round tables, task and workflow configurations, frozen libraries and evaluation receipts, AutoQuant per-round evidence, and archived RD-Agent Python implementations and workspace notes. |
| [traces_F001_F004.zip](traces_F001_F004.zip) | Both agents’ complete normalized event streams for F001–F004, with timestamps and original source links. |
| [traces_F005_F008.zip](traces_F005_F008.zip) | Both agents’ complete normalized event streams for F005–F008. |
| [data](data/) | Full-precision Common and Holdout results, category and overall statistics, paired task contrasts, research counts, and iterations. |
| [receipts](receipts/) | Evaluation receipts for all 64 rows, with workstation paths normalized. |
| [verification.json](verification.json) | Full-source manifest reconciliation, audit totals, and a hash per ZIP. |

## Trace reconstruction

Begin with a task report under tasks/ in the main ZIP. Use tables/research_iterations.csv for round boundaries and tables/experiment_metrics.csv for saved training or workspace scores. The candidate table preserves all recorded candidate expressions, including RD-Agent's historical code versions, with workspace and native-loop references. Join AutoQuant proposal, execution, and artifact IDs to the diagnostic output, reflection and handoff records in tables/tool_usage.csv and the extracted traces/autoquant/ tree. For RD-Agent, follow the native loop and original archive path in traces/rd_agent/. Its native workspace metric receipts can be read separately from its feedback checkpoint decisions. Replay rows point to the independently evaluated frozen library. They should be kept distinct from research-time metrics.

The full native archive is stored separately. Its layout is documented in [docs/final_experiment](../../final_experiment/README.md). ARCHIVE_MANIFEST.json in the main ZIP identifies the physical location and digest of each retained source file and records the disposition of storage-intensive artifacts. The portable ZIPs include normalized logs and selected native text evidence; the original archive retains the larger recorder trees, binary checkpoints, generated outputs, and SQLite files. Paths beginning with ./ refer to the original repository root. The embedded manifest and source digests refer to the original bytes before path normalization. Use the portable archive hashes in verification.json to verify the published ZIPs. No raw HTTP capture or hidden provider reasoning is implied by application-layer logs.

## Implementation references

| Topic | Repository entry points |
| --- | --- |
| Director, stage registration, and durable execution | [agent.py](../../../backend/app/research_v2/agent.py), [runtime.py](../../../backend/app/research_v2/runtime.py), [store.py](../../../backend/app/research_v2/store.py), [registered_stages.py](../../../backend/app/research_v2/registered_stages.py) |
| Wall-clock scheduling, admission, and library promotion | [runner.py](../../../backend/app/cli/runner.py), [budget_mode.py](../../../backend/app/cli/budget_mode.py), [result.py](../../../backend/app/cli/result.py), [policy.py](../../../backend/app/cli/policy.py) |
| Factor validation and guarded arithmetic | [expressions.py](../../../backend/app/integrations/qlib/expressions.py), [guarded_ops.py](../../../backend/app/integrations/qlib/guarded_ops.py), [seed_lineage.py](../../../backend/app/research_v2/seed_lineage.py) |
| Registered diagnostic workers | [factor_diagnostic_worker.py](../../../backend/app/research_v2/stages/factor_diagnostic_worker.py), [experiment_check_worker.py](../../../backend/app/research_v2/stages/experiment_check_worker.py), [walk-forward stage](../../../backend/app/research_v2/stages/walk_forward/stage.py) |
| Guided RD-Agent integration and independent replay | [rd_agent_guided.py](../../../benchmarks/factor_research_v2/rd_agent_guided.py), [rd-agent-overlay.patch](../../../benchmarks/factor_research_v2/rd-agent-overlay.patch), [holdout.py](../../../benchmarks/factor_research_v2/holdout.py), [native metric keys](../../../backend/app/cli/metrics.py) |
