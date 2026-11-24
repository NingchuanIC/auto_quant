import type {ApprovalMode, AssetType, CurvePoint} from './api';

type Data = Record<string, unknown>;
export type ResearchError = {code: string; message: string; retryable: boolean};
export type ResearchSession = {
  id: string; title: string | null; market: AssetType; status: 'active' | 'archived' | 'stopped'; stop_reason?: string;
  brief: string | null; active_turn: string | null; updated_at: string; holdout_start: string | null;
  approval_mode?: ApprovalMode; maximum_iterations?: number | null;
  plan: {summary: string; next_question: string; open_questions: string[]} | null;
};
export type Proposal = {
  id: string; title: string; research_question: string; rationale: string; skill: string;
  status: string; version: number; digest: string; capability_id: string;
  parameters: Data; preflight: Data; input_artifact_ids: string[]; parent_node_ids: string[];
  evidence_refs: string[]; expected_outputs: string[]; limitations: string[];
  preserved_settings: string[]; changed_conditions: string[]; success_criteria: string[]; failure_criteria: string[];
  created_at?: string; reused_execution?: boolean; execution_id?: string; confirmation_reason?: string | null; review_reason?: string;
};
export type ResearchNode = {
  id: string; title: string; status: string; capability_id: string; execution_id: string; proposal_id: string;
  input_artifact_ids: string[]; output_artifact_ids: string[]; parent_node_ids: string[];
  created_at?: string; updated_at: string; branch_ended?: boolean; round_completed?: boolean;
  iteration?: number | null;
};
export type ResearchArtifact = {
  id: string; type: string; version: number; schema_version: number; node_id: string;
  evidence_ids: string[]; metadata: Data; content: Data;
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
  artifacts: ResearchArtifact[]; executions: Execution[]; agent_error: ResearchError | null;
  evidence: {id: string; artifact_id: string; kind: string; observations: Data}[];
  activity: {name: string; skill?: string; status: string; turn_id: string}[];
  messages: {id: string; role: 'user' | 'assistant'; content: string; created_at: string}[];
  approvals: {id: string; proposal_id: string; version: number; decision: string; created_at: string; feedback: string; source?: ApprovalMode}[];
};

type ResearchSnapshotResponse = Omit<ResearchState, 'evidence'> & {
  evidence?: ResearchState['evidence'];
  evidences?: ResearchState['evidence'];
};

const root = '/api/research/sessions';
const sessionUrl = (id: string) => `${root}/${encodeURIComponent(id)}`;

async function request<T>(url: string, method = 'GET', body?: unknown): Promise<T> {
  const response = await fetch(url, {
    method, ...(body === undefined ? {} : {headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)}),
  });
  if (!response.ok) {
    const detail = await response.json().catch(() => null);
    const message = detail?.error?.message ?? detail?.detail?.[0]?.msg;
    throw new Error(message ?? `请求失败（${response.status}）`);
  }
  return response.status === 204 ? undefined as T : response.json();
}

export const researchApi = {
  list: () => request<ResearchSession[]>(root),
  modelAccess: () => request<{server_key_configured: boolean}>(`${root}/model-access`),
  create: (hypothesis: string, market: AssetType, deepseek_api_key: string, approval_mode: ApprovalMode,
    maximum_iterations?: number, request_id?: string) =>
    request<ResearchSession>(root, 'POST', {hypothesis, market, request_id, approval_mode, maximum_iterations,
      deepseek_api_key: deepseek_api_key || undefined}),
  snapshot: async (id: string): Promise<ResearchState> => {
    const {evidence, evidences, ...snapshot} = await request<ResearchSnapshotResponse>(sessionUrl(id));
    return {...snapshot, evidence: evidence ?? evidences ?? []};
  },
  status: (id: string, status: ResearchSession['status']) => request(`${sessionUrl(id)}/status/${status}`, 'POST'),
  message: (id: string, message: string, deepseek_api_key: string) =>
    request(`${sessionUrl(id)}/messages`, 'POST', {request_id: crypto.randomUUID?.() ?? `turn-${Date.now()}-${Math.random()}`,
      message, deepseek_api_key: deepseek_api_key || undefined}),
  cancelTurn: (id: string, turnId: string) => request(`${sessionUrl(id)}/turns/${turnId}/cancel`, 'POST'),
  decide: (id: string, proposal: Proposal, action: 'approve' | 'reject', feedback: string, key: string) =>
    request(`${sessionUrl(id)}/proposals/${proposal.id}/${action}`, 'POST',
      {version: proposal.version, digest: proposal.digest, deepseek_api_key: key || undefined, feedback}),
  edit: (id: string, proposal: Proposal, parameters: Data, feedback: string) =>
    request(`${sessionUrl(id)}/proposals/${proposal.id}`, 'PUT',
      {version: proposal.version, digest: proposal.digest, parameters, feedback}),
  rolling: (id: string, evaluationId: string, attempt: number, command: 'retry' | 'cancel') =>
    request(`${sessionUrl(id)}/artifacts/${evaluationId}/rolling/${command}?attempt=${attempt}`, 'POST'),
  cancel: (id: string, executionId: string) => request(`${sessionUrl(id)}/executions/${executionId}/cancel`, 'POST'),
  retry: (id: string, executionId: string) => request(`${sessionUrl(id)}/executions/${executionId}/retry`, 'POST'),
  logs: (id: string, executionId: string) => request<ResearchEvent[]>(`${sessionUrl(id)}/executions/${executionId}/events`),
  series: (id: string, artifactId: string) => request<Record<string, CurvePoint[]>>(`${sessionUrl(id)}/artifacts/${artifactId}/series`),
  saveStageFactor: (id: string, artifactId: string, factorId: string) =>
    request<{id: string}>(`${sessionUrl(id)}/artifacts/${artifactId}/factors/${encodeURIComponent(factorId)}`, 'POST'),
  stream: (id: string, after: number) => new EventSource(`${sessionUrl(id)}/stream?after=${after}`),
};
