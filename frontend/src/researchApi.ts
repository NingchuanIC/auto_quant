import type {ApprovalMode, AssetType, CurvePoint} from './api';
import type {MeasurementEstimate} from './Measurement';
import {modelAccessBody, type ModelAccess} from './modelAccess';

type Data = Record<string, unknown>;
export type ResearchError = {code: string; message: string; retryable: boolean; reason?: string};
export type ResearchExampleId = 'momentum' | 'volume' | 'stability';
export type WorkflowDemo = {
  session_id: string;
  source_id: string | null;
  step: number;
  total_steps: number;
  completed_stages: number;
  stage: string;
  phase: 'origin' | 'pending' | 'running' | 'completed';
  finished: boolean;
  source_brief?: string | null;
  example_brief?: string;
  example_id?: ResearchExampleId;
};
export type ActivityStatus = 'planning' | 'pending_review' | 'queued' | 'running' | 'blocked' | 'idle' | 'archived' | 'concluded';
export type CriterionReceipt = {
  criterion_id: string; evidence_id: string; iteration: number | null; kind: 'success' | 'failure'; index: number;
  text: string; source_sha256: string; status: CriterionStatus;
  author_status: CriterionStatus; independent_status: CriterionStatus;
  stop_scope: 'none' | 'line' | 'study' | 'as_written' | 'undetermined';
  evidence_refs: string[]; independent_evidence_refs: string[];
  observations: CriterionObservation[]; independent_observations: CriterionObservation[];
  verification_issues?: Partial<Record<'assessor' | 'verifier', {code: string; message: string}>>;
  logic?: {operator: 'and' | 'or'; premise: string; consequence: string; atoms: CriterionAtom[]};
};
export type CriterionObservation = {evidence_id: string; path: string; value: unknown};
export type CriterionStatus = 'met' | 'not_met' | 'undetermined';
export type CriterionAtom = {
  atom_id: string; text: string; status: CriterionStatus; assessor_status: CriterionStatus; verifier_status: CriterionStatus;
  method: 'numeric_threshold' | 'paired_reading' | 'unresolved';
  observations: CriterionObservation[]; independent_observations: CriterionObservation[];
  comparison?: {op: 'lt' | 'le' | 'gt' | 'ge' | 'eq'; threshold: number; unit: string};
};
export type CriterionCheck = {criteria: CriterionReceipt[]; stop_refs: string[]};
export type ResearchConclusion = {
  outcome: 'supported' | 'contradicted' | 'mixed' | 'inconclusive'; answer: string; stop_reason: string;
  evidence_refs: string[]; limitations: string[]; turn_id: string; created_at: string;
  validation?: {measurement_check: {comparisons: (MeasurementEstimate & {evidence_id: string})[]} | null;
    criterion_check?: CriterionCheck | null};
};
export type IterationSummary = {
  rank_ic: number | null;
  cumulative_return: number | null;
  max_drawdown: number | null;
  assessment: string | null;
};
export type ResearchSession = {
  activity_status?: ActivityStatus;
  latest_stage_title?: string | null;
  id: string;
  title: string | null;
  market: AssetType;
  status: 'active' | 'archived' | 'stopped';
  stop_reason?: string;
  stop_report_id?: string;
  brief: string | null;
  active_turn: string | null;
  updated_at: string;
  holdout_start: string | null;
  approval_mode?: ApprovalMode;
  maximum_iterations?: number | null;
  research_preferences?: string;
  workflow_demo?: WorkflowDemo | null;
  iteration_summaries?: Record<string, IterationSummary>;
  conclusion?: ResearchConclusion | null;
  plan: {
    summary: string;
    next_question: string;
    open_questions: string[];
  } | null;
};
export type Proposal = {
  id: string;
  title: string;
  research_question: string;
  rationale: string;
  skill: string;
  status: string;
  version: number;
  digest: string;
  capability_id: string;
  parameters: Data;
  preflight: Data;
  input_artifact_ids: string[];
  parent_node_ids: string[];
  evidence_refs: string[];
  expected_outputs: string[];
  limitations: string[];
  preserved_settings: string[];
  changed_conditions: string[];
  success_criteria: string[];
  failure_criteria: string[];
  created_at?: string;
  confirmation_reason?: string | null;
  review_reason?: string;
};
export type ResearchNode = {
  id: string;
  title: string;
  status: string;
  capability_id: string;
  execution_id: string;
  proposal_id: string;
  input_artifact_ids: string[];
  output_artifact_ids: string[];
  parent_node_ids: string[];
  updated_at: string;
  created_at?: string;
  branch_ended?: boolean;
  iteration?: number | null;
};
export type ResearchArtifact = {
  id: string; type: string; version: number; schema_version: number; node_id: string;
  evidence_ids: string[]; metadata: Data; content: Data;
  quality?: 'verified' | 'failed' | 'synthetic';
  provenance?: Data; integrity?: {name: string; size: number; sha256: string}[];
};
export type Execution = {
  id: string; node_id: string; status: string; error: ResearchError | null;
  stage_notice?: boolean;
  progress: {message: string; group?: string; current?: number; total?: number; metrics?: Data} | null;
};
export type ResearchEvent = {sequence: number; type: string; timestamp: string; payload: Data};
export type ResearchState = {
  session: ResearchSession; cursor: number; nodes: ResearchNode[]; proposals: Proposal[];
  proposal_history?: Proposal[];
  conclusion_versions?: (ResearchConclusion & {version: number})[];
  conclusion_revision?: {status: string; error: ResearchError | null} | null;
  retryable_event_turn_id?: string | null;
  artifacts: ResearchArtifact[]; executions: Execution[]; agent_error: ResearchError | null;
  evidence: {id: string; artifact_id: string; kind: string; observations: Data}[];
  activity: {name: string; skill?: string; status: string; turn_id: string}[];
  messages: {id: string; turn_id?: string; role: 'user' | 'assistant'; content: string; created_at: string}[];
  approvals: {id: string; proposal_id: string; version: number; decision: string; created_at: string; feedback: string; source?: ApprovalMode | 'demo' | 'walk_forward_closeout'}[];
};

type ResearchSnapshotResponse = Omit<ResearchState, 'evidence'> & {
  evidence?: ResearchState['evidence'];
  evidences?: ResearchState['evidence'];
};

const root = '/api/research/sessions';
const sessionUrl = (id: string) => `${root}/${encodeURIComponent(id)}`;
export const artifactSeriesUrl = (id: string, artifactId: string) => `${sessionUrl(id)}/artifacts/${encodeURIComponent(artifactId)}/series`;

export class ResearchHttpError extends Error {
  readonly status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function request<T>(url: string, method = 'GET', body?: unknown): Promise<T> {
  const response = await fetch(url, {
    method, ...(body === undefined ? {} : {headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)}),
  });
  if (!response.ok) {
    const detail = await response.json().catch(() => null);
    const message = detail?.error?.message ?? detail?.detail?.[0]?.msg;
    throw new ResearchHttpError(response.status, message ?? `请求失败（${response.status}）`);
  }
  return response.status === 204 ? undefined as T : response.json();
}

export type StageDefinition = {
  id: string;
  name: string;
  category: string;
  when: string;
  review: string;
  inputs: string[];
  description: string;
  skill: string;
  artifact_type: string;
  input_schema: Data;
  module_input_schema: Data;
  output_schema: Data;
  executor: string;
  preflight: string;
  result_card: string;
  approval_card: string;
};
export const researchApi = {
  stageCatalog: () => request<StageDefinition[]>(root + '/stage-catalog'),
  openExample: (example: ResearchExampleId, restartOf?: string) =>
    request<ResearchSession>(`${root}/examples/${example}`, 'POST', restartOf ? {restart_of: restartOf} : undefined),
  startWorkflowDemo: (sourceId: string | null, restartOf?: string) =>
    request<WorkflowDemo>('/api/research/workflow-demo', 'POST', {source_id: sourceId, restart_of: restartOf}),
  advanceWorkflowDemo: (id: string, expectedStep: number) =>
    request<WorkflowDemo>(`/api/research/workflow-demo/${encodeURIComponent(id)}/advance`, 'POST', {expected_step: expectedStep}),
  list: () => request<ResearchSession[]>(root),
  deleteSession: (id: string) => request<void>(sessionUrl(id), 'DELETE'),
  modelAccess: () => request<{server_key_configured: boolean; trial_mode?: boolean; compute_slots?: number}>(`${root}/model-access`),
  create: (
    hypothesis: string,
    market: AssetType,
    access: ModelAccess,
    approval_mode: ApprovalMode,
    maximum_iterations?: number,
    request_id?: string,
    research_preferences?: string,
  ) => request<ResearchSession>(root, 'POST', {
    hypothesis,
    market,
    request_id,
    approval_mode,
    maximum_iterations,
    research_preferences,
    ...modelAccessBody(access),
  }),
  snapshot: async (id: string): Promise<ResearchState> => {
    const {evidence, evidences, ...snapshot} = await request<ResearchSnapshotResponse>(sessionUrl(id));
    return {...snapshot, evidence: evidence ?? evidences ?? []};
  },
  updatePolicy: (id: string, approval_mode: ApprovalMode, maximum_iterations?: number) =>
    request<ResearchSession>(`${sessionUrl(id)}/policy`, 'PATCH', {approval_mode, maximum_iterations}),
  status: (id: string, status: 'active' | 'archived') => request(`${sessionUrl(id)}/status/${status}`, 'POST'),
  message: (id: string, message: string, access: ModelAccess, request_id: string) =>
    request(`${sessionUrl(id)}/messages`, 'POST', {request_id,
      message, ...modelAccessBody(access)}),
  retryTurn: (id: string, turnId: string, access: ModelAccess) =>
    request(`${sessionUrl(id)}/turns/${encodeURIComponent(turnId)}/retry`, 'POST', modelAccessBody(access)),
  cancelTurn: (id: string, turnId: string) => request(`${sessionUrl(id)}/turns/${turnId}/cancel`, 'POST'),
  // Bind each decision to the exact proposal shown to the reviewer.
  decide: (id: string, proposal: Proposal, action: 'approve' | 'reject', feedback: string, access: ModelAccess) =>
    request(`${sessionUrl(id)}/proposals/${proposal.id}/${action}`, 'POST',
      {version: proposal.version, digest: proposal.digest, ...modelAccessBody(access), feedback}),
  edit: (id: string, proposal: Proposal, parameters: Data, feedback: string) =>
    request(`${sessionUrl(id)}/proposals/${proposal.id}`, 'PUT',
      {version: proposal.version, digest: proposal.digest, parameters, feedback}),
  cancel: (id: string, executionId: string) => request(`${sessionUrl(id)}/executions/${executionId}/cancel`, 'POST'),
  retry: (id: string, executionId: string) => request(`${sessionUrl(id)}/executions/${executionId}/retry`, 'POST'),
  logs: (id: string, executionId: string) => request<ResearchEvent[]>(`${sessionUrl(id)}/executions/${executionId}/events`),
  series: (id: string, artifactId: string) => request<Record<string, CurvePoint[]>>(artifactSeriesUrl(id, artifactId)),
  saveStageFactor: (id: string, artifactId: string, factorId: string) =>
    request<{id: string}>(`${sessionUrl(id)}/artifacts/${artifactId}/factors/${encodeURIComponent(factorId)}`, 'POST'),
  stream: (id: string, after: number) => new EventSource(`${sessionUrl(id)}/stream?after=${after}`),
};
