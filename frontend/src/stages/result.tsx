import type {Detail, PreparationSettings, Run} from '../api';
import type {Execution, Proposal, ResearchArtifact, ResearchNode, ResearchState} from '../researchApi';

export type ResultProps = {
  stage: string; state: ResearchState; node: ResearchNode; execution: Execution;
  proposal?: Proposal; result?: ResearchArtifact; onStop: () => Promise<unknown>;
};

function moduleDetail(artifact: ResearchArtifact): Detail {
  return {input: artifact.metadata.stage_input, output: artifact.content, metadata: artifact.metadata};
}

type TestExposure = {window: {start: string; end: string}; status: 'first_observation' | 'overlapping_window'; prior_artifact_ids: string[]};
export function TestExposureNote({artifact}: {artifact?: ResearchArtifact}) {
  const exposure = artifact?.metadata.test_exposure as TestExposure | undefined;
  if (!exposure) return null;
  return <section className="lab-test-exposure" aria-label="测试样本使用记录">
    <strong>{exposure.status === 'overlapping_window' ? '测试窗口与既有结果重叠' : '本研究首次观察该测试窗口'}</strong>
    <p>{exposure.window.start} 至 {exposure.window.end}</p>
    {exposure.status === 'overlapping_window' && <details><summary>查看重叠的既有产物（{exposure.prior_artifact_ids.length}）</summary>
      <p>本次结果再次使用已观察的测试区间，不能作为独立样本验证。</p>
      {exposure.prior_artifact_ids.map(id => <code key={id}>{id}</code>)}</details>}
  </section>;
}

export function resultContext({stage, state, node, execution, proposal, result}: ResultProps) {
  const {session} = state;
  const input = result?.metadata.stage_input ?? proposal?.preflight.stage_input;
  const values = input as {settings?: PreparationSettings; hypothesis?: unknown; preparation?: {settings?: PreparationSettings}} | undefined;
  const settings = values?.settings ?? values?.preparation?.settings;
  const iteration = Number(result?.metadata.iteration ?? proposal?.preflight.iteration ?? 1);
  const lineage = result?.metadata.stage_lineage as Record<string, string> | undefined;
  const details: Record<string, Detail> = {};
  if (result) details[stage] = moduleDetail(result);
  for (const [name, ref] of Object.entries(lineage ?? {})) {
    const artifact = state.artifacts.find(item => item.id === ref);
    if (artifact) details[name] = moduleDetail(artifact);
  }
  const run: Run = {
    run_id: node.execution_id, asset_type: session.market, user_request: session.brief ?? '', current_stage: stage,
    run_status: node.status === 'canceled' ? 'CANCELLED' : node.status.toUpperCase(),
    iteration_number: iteration, maximum_iterations: iteration,
    pending_approval: false, outcome: null, error: execution.error?.message ?? null,
    preparation_settings: settings, module_details: details,
  };

  return {run, settings, values, iteration};
}
