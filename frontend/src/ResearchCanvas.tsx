import {DataView} from './DataView';
import {lazy, Suspense, useEffect, useLayoutEffect, useRef, useState, type KeyboardEvent, type PointerEvent as ReactPointerEvent, type ReactNode} from 'react';
import {Button} from 'antd';
import {FileTextOutlined} from '@ant-design/icons';
import {researchApi, type CriterionCheck, type CriterionObservation, type CriterionReceipt, type Execution, type Proposal, type ResearchArtifact, type ResearchConclusion, type ResearchEvent, type ResearchNode,
  type ResearchState} from './researchApi';
import RegisteredStageView, {stageTitles, type RegisteredStage} from './RegisteredStageView';
import {stageUI} from './stages/registry';
import {ResearchIterationSummary} from './ResearchEvidence';
import WorkflowDemoArtifact from './WorkflowDemoArtifact';
import {MeasurementEstimates} from './Measurement';
import {canRetryExecution, recoveryFor, RecoveryNotice} from './ResearchRecovery';
import './researchNote.css';

const PortfolioCurves = lazy(() => import('./PortfolioCurves'));

function registeredStage(capability: string) {
  const stage = capability.slice(6);
  return capability.startsWith('stage.') && Object.hasOwn(stageTitles, stage) ? stage as RegisteredStage : undefined;
}

export const statuses: Record<string, string> = {active: '进行中', archived: '已归档', stopped: '已结束', queued: '排队中',
  running: '执行中', completed: '已完成', failed: '失败', canceled: '已取消',
  approved: '已批准', rejected: '已拒绝', pending: '待审批', superseded: '已替换',
  current: '当前', upcoming: '未开始', ended: '分支已终止'};

const labels: Record<string, string> = {FactorSpec: '因子定义', ValidatedFactor: 'Qlib 因子验证',
  PredictionSet: '模型与验证集预测', SignalEvaluation: '信号评估', BacktestResult: '组合结果',
  FitDiagnostics: '拟合诊断', RobustnessResult: '分窗稳健性', RegimeResult: '滞后波动率分层', ResearchReport: '研究报告',
  BranchRecord: '分支终止记录', SavedFactor: '因子入库记录'};



type SignalStats = {window: {start: string; end: string}; shared_rows: number; days: number;
  scores: Record<string, {ic: number; rank_ic: number; icir: number | null; rank_icir: number | null}>;
  rank_ic_delta: number};

function ResultFacts({items}: {items: [string, unknown][]}) {
  return <dl className="v2-result-facts">{items.filter(([, value]) => value !== undefined && value !== null)
    .map(([label, value]) => <div key={label}><dt>{label}</dt>
      <dd>{typeof value === 'number' ? value.toLocaleString('zh-CN', {maximumSignificantDigits: 8}) : String(value)}</dd></div>)}</dl>;
}

function Signals({value, title}: {value: SignalStats; title: string}) {
  return <section className="v2-signal">
    <div className="v2-signal-head"><div><h4>{title}</h4>
      <p>{value.window.start} 至 {value.window.end} · {value.days} 日 · {value.shared_rows.toLocaleString()} 条共同样本</p></div>
      <span className="v2-status">Rank IC 增量 {value.rank_ic_delta.toFixed(4)}</span></div>
    <div className="v2-table-scroll"><table><thead><tr><th scope="col">组别</th><th scope="col">IC</th>
      <th scope="col">Rank IC</th><th scope="col">ICIR</th><th scope="col">Rank ICIR</th></tr></thead>
      <tbody>{Object.entries(value.scores).map(([group, row]) => <tr key={group}>
        <th scope="row">{group === 'control' ? '对照组' : '实验组'}</th>
        {[row.ic, row.rank_ic, row.icir, row.rank_icir].map((metric, index) => <td key={index}>{metric?.toFixed(4) ?? '—'}</td>)}
      </tr>)}</tbody></table></div>
  </section>;
}

function ArtifactInspector({id, value}: {
  id: string; value: ResearchArtifact;
}) {
  const content = value.content;
  const factor = (value.type === 'FactorSpec' ? content : content.factor) as {name: string; expression: string; description: string} | undefined;
  return <article className="v2-artifact">
    <div className="v2-artifact-head"><h3>{labels[value.type] ?? value.type}</h3>
    </div>
    {factor && <div className="v2-factor-definition"><h4>{factor.name}</h4><p>{factor.description}</p>
      <code className="v2-formula">{factor.expression}</code></div>}
    {value.type === 'ValidatedFactor' && <ResultFacts items={[
      ['有限值', content.finite_rows], ['总样本', content.total_rows], ['交易日', content.trading_days], ['Qlib 版本', content.qlib_version],
    ]} />}
    {value.type === 'PredictionSet' && <ResultFacts items={[
      ['验证集预测条数', content.rows], ['标的数', content.instruments],
    ]} />}
    {['SignalEvaluation', 'RobustnessResult', 'RegimeResult'].includes(value.type) &&
      <>{!!content.overall && <Signals value={content.overall as SignalStats} title="整体表现" />}
        {(content.subperiods as SignalStats[] | undefined)?.map((period, index) =>
          <Signals key={period.window.start} value={period} title={`时间窗 ${index + 1}`} />)}
        {Object.entries((content.regimes ?? {}) as Record<string, SignalStats>).map(([name, stats]) =>
          <Signals key={name} value={stats} title={name === 'low_volatility' ? '低波动' : '高波动'} />)}</>}
    {value.type === 'BacktestResult' && <Suspense fallback={<p>加载组合曲线…</p>}>
      <PortfolioCurves id={id} artifactId={value.id} />
    </Suspense>}
  </article>;
}

function StageReceipt({artifact, evidence, onAnalyze}: {
  artifact: ResearchArtifact; evidence: ResearchState['evidence']; onAnalyze?: (id: string, type: string) => void;
}) {
  const observations = evidence.filter(item => item.artifact_id === artifact.id);
  const typeLabel = labels[artifact.type] ?? artifact.type;
  return <section className="lab-receipt" aria-label="阶段审计">
    <details className="v2-disclosure lab-audit-drawer">
      <summary className="lab-audit-summary">
        <span>阶段审计与原始产物</span>
        <span className="lab-receipt-meta">
          <span><code>{typeLabel}</code> · v<b>{artifact.version}</b></span>
          <span>关联证据 <b>{observations.length}</b></span>
        </span>
      </summary>
      <div className="lab-audit-body">
        {onAnalyze && <div className="lab-audit-actions">
          <Button size="small" type="link" onClick={() => onAnalyze(artifact.id, artifact.type)}>引用产物提问</Button>
        </div>}
        {observations.map(item => <div key={item.id} className="lab-audit-section">
          <h4>证据记录 <code>{item.id}</code></h4>
          <DataView value={item.observations} />
        </div>)}
        <div className="lab-audit-section">
          <h4>原始结果与数据血缘 <small className="v2-id">产物 {artifact.id} · Schema {artifact.schema_version}</small></h4>
          <DataView value={artifact.content} /><DataView value={artifact.metadata} />
          {artifact.provenance && <DataView value={artifact.provenance} />}
          {!!artifact.integrity?.length && <DataView value={artifact.integrity} />}
        </div>
      </div>
    </details>
  </section>;
}

const DAG_NODE_WIDTH = 236;
const DAG_NODE_HEIGHT = 68;
const DAG_COL_STEP = 288;
const DAG_ROW_STEP = 98;

function layout(nodes: ResearchNode[]) {
  const columns = new Map<string, {x: number; y: number; level: number}>();
  const rowCounts: number[] = [];
  for (const node of nodes) {
    const level = Math.max(0, ...node.parent_node_ids.map(parent => (columns.get(parent)?.level ?? -1) + 1));
    const row = rowCounts[level] ?? 0;
    rowCounts[level] = row + 1;
    columns.set(node.id, {level, x: 36 + level * DAG_COL_STEP, y: 34 + row * DAG_ROW_STEP});
  }
  const naturalWidth = 72 + Math.max(1, rowCounts.length) * DAG_COL_STEP;
  const naturalHeight = 68 + Math.max(1, ...rowCounts) * DAG_ROW_STEP;
  return {
    columns,
    width: Math.max(1080, naturalWidth),
    height: Math.max(300, naturalHeight),
  };
}

function Dag({nodes, artifacts, executions, selectedId, select}: {
  nodes: ResearchNode[]; artifacts: ResearchArtifact[]; executions: Execution[];
  selectedId: string | null; select: (id: string) => void;
}) {
  const {columns, width, height} = layout(nodes);
  const outputByNode = new Map(artifacts.map(artifact => [artifact.node_id, artifact]));
  const executionByNode = new Map(executions.map(execution => [execution.node_id, execution]));
  const viewportRef = useRef<HTMLDivElement>(null);
  const [panning, setPanning] = useState(false);
  const didDragRef = useRef(false);

  useEffect(() => {
    const el = viewportRef.current;
    if (!el || !selectedId) return;
    const centerOnSelected = () => {
      const pt = columns.get(selectedId);
      if (!pt || el.clientWidth <= 0) return;
      el.scrollLeft = Math.max(0, pt.x + DAG_NODE_WIDTH / 2 - el.clientWidth / 2);
    };
    centerOnSelected();
    const observer = new ResizeObserver(centerOnSelected);
    observer.observe(el);
    return () => observer.disconnect();
  }, [selectedId, nodes.length]);

  function startPan(event: ReactPointerEvent<HTMLDivElement>) {
    if (event.button !== 0) return;
    const el = viewportRef.current;
    if (!el) return;
    const startX = event.clientX;
    const startY = event.clientY;
    const originLeft = el.scrollLeft;
    const originTop = el.scrollTop;
    didDragRef.current = false;

    const move = (next: PointerEvent) => {
      const dx = next.clientX - startX;
      const dy = next.clientY - startY;
      if (!didDragRef.current && Math.hypot(dx, dy) > 5) {
        didDragRef.current = true;
        setPanning(true);
      }
      if (didDragRef.current) {
        el.scrollLeft = originLeft - dx;
        el.scrollTop = originTop - dy;
      }
    };
    const stop = () => {
      setPanning(false);
      window.removeEventListener('pointermove', move);
      window.removeEventListener('pointerup', stop);
      window.removeEventListener('pointercancel', stop);
    };
    window.addEventListener('pointermove', move);
    window.addEventListener('pointerup', stop);
    window.addEventListener('pointercancel', stop);
  }

  return <div
    ref={viewportRef}
    className="v2-dag"
    data-panning={panning ? 'true' : undefined}
    aria-label="研究依赖图"
    onPointerDown={startPan}
    onClickCapture={event => {
      if (didDragRef.current) {
        event.stopPropagation();
        event.preventDefault();
        didDragRef.current = false;
      }
    }}
  >
    <div style={{width, height}} className="v2-dag-content">
      <svg width={width} height={height} aria-hidden="true">
        {nodes.flatMap(node => node.parent_node_ids.map(parent => {
          const from = columns.get(parent), to = columns.get(node.id);
          if (!from || !to) return null;
          const x = from.x + DAG_NODE_WIDTH, y = from.y + DAG_NODE_HEIGHT / 2;
          const tx = to.x, ty = to.y + DAG_NODE_HEIGHT / 2;
          const mid = (x + tx) / 2;
          return <g key={parent + node.id}>
            <path d={`M ${x} ${y} C ${mid} ${y}, ${mid} ${ty}, ${tx} ${ty}`}
              stroke="#6b8f84" strokeWidth="1.75" fill="none" />
            <circle cx={tx} cy={ty} r="3" fill="#6b8f84" />
          </g>;
        }))}
      </svg>
      {nodes.map(node => {
        const point = columns.get(node.id)!;
        const type = outputByNode.get(node.id)?.type;
        const progress = executionByNode.get(node.id)?.progress;
        const summary = node.branch_ended ? '分支已终止' :
          type ? labels[type] ?? type : node.status === 'running' && progress?.total ? `${progress.current}/${progress.total}` : '';
        return <button type="button" key={node.id} className="v2-node" style={{left: point.x, top: point.y}}
          onClick={() => select(node.id)} aria-pressed={selectedId === node.id} title={node.title}>
          <span className={`v2-dot ${node.status}`} /><strong>{node.title}</strong>
          <small>{statuses[node.status] ?? node.status}{summary && ` · ${summary}`}</small>
        </button>;
      })}
    </div>
  </div>;
}

function ExecutionLogs({sessionId, execution, cursor}: {sessionId: string; execution: Execution; cursor: number}) {
  const [open, setOpen] = useState(false);
  const [logs, setLogs] = useState<ResearchEvent[]>([]);
  const [error, setError] = useState('');
  useEffect(() => {
    if (!open) return;
    let live = true;
    researchApi.logs(sessionId, execution.id).then(items => { if (live) { setLogs(items); setError(''); } })
      .catch(e => { if (live) setError(e.message); });
    return () => { live = false; };
  }, [open, sessionId, execution.id, cursor]);
  return <details className="v2-disclosure" onToggle={e => setOpen(e.currentTarget.open)}><summary>执行日志</summary><div>
    {error ? <p role="alert">{error}</p> : logs.length ? <ol className="v2-logs">
      {logs.map(item => <li key={item.sequence}><time dateTime={item.timestamp}>{new Date(item.timestamp).toLocaleTimeString('zh-CN')}</time>
        <span>{String(item.payload.message ?? item.type)}</span></li>)}
    </ol> : <p className="v2-muted">暂无日志。</p>}
    </div>
  </details>;
}

type FlowRecord = {
  key: string; stage?: RegisteredStage; round: number | null; status: string; title: string;
  node?: ResearchNode; proposal?: Proposal;
};
type FlowSelection = {key: string; round: number | null};

function flowRecords({nodes, proposals, artifacts}: ResearchState): FlowRecord[] {
  const proposalById = new Map(proposals.map(item => [item.id, item]));
  const artifactByNode = new Map(artifacts.filter(item => item.metadata.iteration != null).map(item => [item.node_id, item]));
  const executed = new Set(nodes.map(node => node.proposal_id));
  function roundOf(...values: unknown[]) {
    return values.find((value): value is number => typeof value === 'number' && Number.isInteger(value) && value > 0) ?? null;
  }
  return [
    ...nodes.map(node => {
      const proposal = proposalById.get(node.proposal_id);
      return {key: proposal ? 'proposal:' + proposal.id : 'node:' + node.id, stage: registeredStage(node.capability_id), title: node.title, node, proposal,
        round: roundOf(node.iteration, proposal?.preflight.iteration, artifactByNode.get(node.id)?.metadata.iteration),
        status: node.branch_ended ? 'ended' : node.status};
    }),
    ...proposals.filter(item => !executed.has(item.id)).map(proposal => ({
      key: 'proposal:' + proposal.id, stage: registeredStage(proposal.capability_id), title: proposal.title,
      round: roundOf(proposal.preflight.iteration), status: proposal.status, proposal,
    })),
  ];
}

function activeRecord(records: FlowRecord[]) {
  for (const status of ['running', 'queued', 'pending']) {
    const matching = records.filter(record => record.status === status).at(-1);
    if (matching) return matching;
  }
}

function preferredRecord(records: FlowRecord[]) {
  const active = activeRecord(records);
  if (active) return active;
  const executed = records.filter(record => record.node);
  const history = executed.length ? executed : records;
  let latest: FlowRecord | undefined;
  for (const record of history) {
    const time = record.node?.updated_at ?? record.proposal?.created_at;
    const lastTime = latest?.node?.updated_at ?? latest?.proposal?.created_at;
    // The snapshot preserves insertion order for older records without a timestamp.
    if (!latest || !time || !lastTime || Date.parse(time) >= Date.parse(lastTime)) latest = record;
  }
  return latest;
}

const roundName = (round: number | null) => round === null ? '轮次未记录' : `第 ${round} 轮`;
const statusName = (status: string) => statuses[status] ?? status;

function OriginalHypothesis({session, messages}: Pick<ResearchState, 'session' | 'messages'>) {
  const {brief, plan} = session;
  const submitted = brief ? messages.find(item => item.role === 'user' && item.content === brief)?.created_at : undefined;
  const date = submitted ? new Date(submitted) : null;
  return <article className="research-note" aria-label="原始假设">
    <div className="research-note-heading">
      <h2><FileTextOutlined aria-hidden="true" />原始假设</h2>
    </div>
    {brief ? <figure className="research-note-source">
      <blockquote>{brief}</blockquote>
      {date && !Number.isNaN(date.getTime()) && <figcaption>提出于 <time dateTime={submitted}>
        {date.toLocaleDateString('zh-CN', {year: 'numeric', month: 'long', day: 'numeric'})}
      </time></figcaption>}
    </figure> : <p className="research-note-empty">在对话中发送第一条研究假设后，原文会显示在这里。</p>}
    {session.research_preferences && <section className="research-note-plan"><h3>本次研究偏好</h3>
      <p>{session.research_preferences}</p></section>}
    {plan && <section className="research-note-plan"><h3>当前计划</h3>
      {plan.summary && <p>{plan.summary}</p>}
      {plan.next_question && <div><h4>下一步</h4><p>{plan.next_question}</p></div>}
      {!!plan.open_questions.length && <div><h4>待解决的问题</h4><ul>
        {plan.open_questions.map((item, index) => <li key={index}>{item}</li>)}
      </ul></div>}
    </section>}
    {session.holdout_start && <p className="research-note-holdout">保留测试集自 <time dateTime={session.holdout_start}>
      {session.holdout_start}</time> 起</p>}
  </article>;
}

function SessionRecords({activity, evidence}: Pick<ResearchState, 'activity' | 'evidence'>) {
  if (!activity.length && !evidence.length) return null;
  return <details className="research-records">
    <summary>本次研究记录明细</summary>
    {activity.length > 0 && <section><h3>工具与 Skill 活动</h3><ul className="v2-activity">
      {activity.map((event, i) => <li key={event.turn_id + i}><code>{event.name}</code> {event.skill} · {event.status}</li>)}
    </ul></section>}
    {evidence.length > 0 && <section><h3>已验证的研究观察</h3>
      {evidence.map(item => <details key={item.id}><summary>{item.kind} · {item.id}</summary>
        <DataView value={item.observations} /></details>)}
    </section>}
  </details>;
}

const outcomeLabels: Record<ResearchConclusion['outcome'], string> = {
  supported: '支持假设', contradicted: '与假设相反', mixed: '证据不一致', inconclusive: '证据不足',
};

function ApprovedCriteria({check}: {check: CriterionCheck}) {
  const stops = new Set(check.stop_refs);
  const cited = check.criteria.filter(item => stops.has(item.criterion_id));
  const remaining = check.criteria.filter(item => !stops.has(item.criterion_id));
  const statuses = {met: '已满足', not_met: '未满足', undetermined: '无法判定'};
  const scopes = {none: '无预设停止动作', line: '停止当前研究方向', study: '停止整个研究',
    as_written: '仅限条款原文所述动作', undetermined: '停止范围待定'};
  const comparators = {lt: '<', le: '≤', gt: '>', ge: '≥', eq: '='};
  function observationValues(items: CriterionObservation[]) {
    return items.map(obs => <div key={obs.evidence_id + obs.path}>
      <code>{obs.evidence_id}{obs.path}</code> · <b>{typeof obs.value === 'string' ? obs.value : JSON.stringify(obs.value)}</b>
    </div>);
  }
  function showClause(item: CriterionReceipt) {
    return <li key={item.criterion_id}>
      <div className="lab-criterion-heading">
        <strong>{item.iteration != null && `第 ${item.iteration} 轮 · `}{item.kind === 'success' ? '成功判据' : '失败判据'} {item.index}</strong>
        <span>{item.verification_issues ? '系统未核证' : statuses[item.status]}</span>
        <span>{scopes[item.stop_scope]}</span>
      </div>
      <p className="v2-message-text">{item.text}</p>
      {item.verification_issues && <dl aria-label="未核证原因">{Object.entries(item.verification_issues).map(([role, issue]) =>
        <div key={role} className="lab-criterion-issue"><dt>{role === 'assessor' ? '首次核对' : '独立复核'}</dt>
          <dd>{issue.message} <code>{issue.code}</code></dd></div>)}</dl>}
      {item.logic && <details><summary>分项核验 · {item.logic.operator === 'or' ? '任一项满足（或）' : '各项均满足（且）'}</summary>
        <ol>{item.logic.atoms.map(atom => <li key={atom.atom_id}>
          <strong>{atom.text}</strong><span> · {statuses[atom.status]}</span>
          <dl>
            <dt>核验方式</dt><dd>{{numeric_threshold: '数值比较', paired_reading: '两次独立核对', unresolved: '待定'}[atom.method]}</dd>
            {atom.comparison && <><dt>比较条件</dt><dd>{comparators[atom.comparison.op]} {atom.comparison.threshold} {atom.comparison.unit}</dd></>}
            <dt>首次核对判断</dt><dd>{statuses[atom.assessor_status]}</dd>
            {atom.observations.length > 0 && <><dt>观测值</dt><dd>{observationValues(atom.observations)}</dd></>}
            <dt>独立复核判断</dt><dd>{statuses[atom.verifier_status]}</dd>
            {atom.independent_observations.length > 0 && <><dt>独立核对值</dt><dd>{observationValues(atom.independent_observations)}</dd></>}
          </dl>
        </li>)}</ol>
        {item.logic.consequence && <p>原条款所述后果 · {item.logic.consequence}</p>}
      </details>}
      <details><summary>核对记录</summary><dl>
        <dt>判据编号</dt><dd><code>{item.criterion_id}</code></dd>
        <dt>登记来源</dt><dd><code>{item.evidence_id}</code></dd>
        <dt>首次核对判断</dt><dd>{statuses[item.author_status]}</dd>
        <dt>判定引用</dt><dd>{item.evidence_refs.join('、') || '无'}</dd>
        {!!item.observations.length && <><dt>观测值</dt><dd>{observationValues(item.observations)}</dd></>}
        <dt>独立核对引用</dt><dd>{item.independent_evidence_refs.join('、') || '无'}</dd>
        <dt>独立复核判断</dt><dd>{statuses[item.independent_status]}</dd>
        {!!item.independent_observations.length && <><dt>独立核对值</dt><dd>{observationValues(item.independent_observations)}</dd></>}
        <dt>原文指纹</dt><dd><code>{item.source_sha256}</code></dd>
      </dl></details>
    </li>;
  }
  return <section className="lab-criteria" aria-label="预设判据核验">
    <h3>预设判据核验</h3>
    {cited.length ? <><h4>停止所依据的条款</h4><ul>{cited.map(showClause)}</ul></>
      : <p>研究者自主决定停止，本版未引用预设停止条款。</p>}
    {!!remaining.length && <details><summary>{cited.length ? '其余预设判据' : '已登记的判据'}（{remaining.length}）</summary>
      <ul>{remaining.map(showClause)}</ul>
    </details>}
  </section>;
}

function Conclusion({conclusion, state, selectNode, selectVersion}: {
  conclusion: ResearchConclusion; state: ResearchState; selectNode: (id: string) => void; selectVersion: (id: string) => void;
}) {
  const versions = state.conclusion_versions ?? [];
  const revision = state.conclusion_revision;
  const currentVersion = versions.find(item => item.turn_id === state.session.conclusion?.turn_id)?.version;
  return <article className="research-note lab-conclusion" aria-label="研究结论">
    <div className="v2-node-heading"><h2>研究结论</h2><span className="v2-status">{outcomeLabels[conclusion.outcome]}</span></div>
    {(revision?.status === 'failed' || revision?.status === 'running') &&
      <div className="lab-revision-status" data-status={revision.status} role="status" aria-label="结论复核状态">
        <strong>{revision.status === 'failed' ? '本次结论复核失败' : '正在复核结论'}</strong>
        <p>{currentVersion ? `当前采用第 ${currentVersion} 版结论。` : '当前采用上次保存的结论。'}</p>
        {revision.status === 'failed' && revision.error && <p>{revision.error.message}</p>}
      </div>}
    {versions.length > 1 && <label className="lab-conclusion-version">结论版本
      <select value={conclusion.turn_id} onChange={event => selectVersion(event.target.value)}>
        {versions.map(item => <option key={item.turn_id} value={item.turn_id}>
          第 {item.version} 版{item.turn_id === state.session.conclusion?.turn_id ? ' · 当前' : ''} · {outcomeLabels[item.outcome]}
        </option>)}
      </select>
    </label>}
    {state.session.brief && <blockquote>{state.session.brief}</blockquote>}
    <p className="v2-message-text">{conclusion.answer}</p>
    <section><h3>停止依据</h3><p className="v2-message-text">{conclusion.stop_reason}</p></section>
    {conclusion.validation?.criterion_check && <ApprovedCriteria check={conclusion.validation.criterion_check} />}
    {!!conclusion.limitations.length && <section><h3>结论的适用范围</h3><ul>{conclusion.limitations.map((item, i) => <li key={i}>{item}</li>)}</ul></section>}
    {!!conclusion.evidence_refs.length && <section><h3>引用证据</h3><ul className="lab-evidence-links">
      {conclusion.evidence_refs.map(id => {
        const evidence = state.evidence.find(item => item.id === id);
        const artifact = state.artifacts.find(item => item.id === evidence?.artifact_id);
        const node = state.nodes.find(item => item.id === artifact?.node_id);
        const estimates = conclusion.validation?.measurement_check?.comparisons.filter(item => item.evidence_id === id);
        return <li key={id}>{node ? <button type="button" onClick={() => selectNode(node.id)}>
          {node.title}<code>{id}</code></button> : <code>{id}</code>}
          {estimates && estimates.length > 0 && <details className="v2-disclosure">
            <summary>已核验的指标（{estimates.length}）</summary>
            <div className="lab-measurement"><MeasurementEstimates estimates={estimates} /></div>
          </details>}
        </li>;
      })}
    </ul></section>}
  </article>;
}

type NavigationStep = {key: string; name: string; status: string; current: boolean; label: string};

function FlowNavigation({steps, selectedStep, round, choose, children}: {
  steps: NavigationStep[]; selectedStep: string; round: number | null; choose: (key: string) => void; children: ReactNode;
}) {
  const rail = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const nav = rail.current;
    const active = nav?.querySelector<HTMLButtonElement>('button[aria-pressed="true"]');
    if (!nav || !active) return;
    const showSelected = () => {
      const bounds = nav.getBoundingClientRect();
      const button = active.getBoundingClientRect();
      if (button.left < bounds.left) nav.scrollLeft += button.left - bounds.left;
      else if (button.right > bounds.right) nav.scrollLeft += button.right - bounds.right;
    };
    showSelected();
    const observer = new ResizeObserver(showSelected);
    observer.observe(nav);
    nav.querySelectorAll('button').forEach(step => observer.observe(step));
    return () => observer.disconnect();
  }, [selectedStep, steps.length]);

  function handleKey(event: KeyboardEvent<HTMLButtonElement>, index: number) {
    let next: number;
    switch (event.key) {
      case 'ArrowLeft': next = Math.max(0, index - 1); break;
      case 'ArrowRight': next = Math.min(steps.length - 1, index + 1); break;
      case 'Home': next = 0; break;
      case 'End': next = steps.length - 1; break;
      default: return;
    }
    event.preventDefault();
    rail.current?.querySelectorAll<HTMLButtonElement>('.v2-flow-step')[next]?.focus({preventScroll: true});
    choose(steps[next].key);
  }

  return <nav className="v2-flow" aria-label="流程节点" data-round={round ?? undefined}>
    <div className="lab-flow-header">
      <h2>实验路径</h2>
      <div className="lab-flow-controls">{children}</div>
    </div>
    <div className="v2-flow-track" ref={rail} role="toolbar" aria-label="切换研究步骤" aria-orientation="horizontal">
      {steps.map((step, index) =>
        <button key={step.key} type="button" className="v2-flow-step" aria-label={step.label} title={step.label} data-stage={step.key}
          aria-current={step.current ? 'step' : undefined} aria-pressed={selectedStep === step.key}
          data-status={step.status} tabIndex={selectedStep === step.key ? 0 : -1}
          onKeyDown={event => handleKey(event, index)} onClick={() => choose(step.key)}>
          <span className="v2-flow-dot" aria-hidden="true" />
          <span className="v2-flow-label">{step.name}</span>
          <span className="v2-flow-status">{statusName(step.status)}</span>
        </button>)}
    </div>
  </nav>;
}

export function ResearchCanvas({state, onAnalyze, onDraftRecovery, onSelectStep, onReview, mutate, busy}: {
  state: ResearchState; onAnalyze?: (id: string, type: string) => void;
  onDraftRecovery?: (draft: string) => void;
  onSelectStep?: () => void; onReview?: () => void;
  mutate: (action: () => Promise<unknown>) => void; busy: boolean;
}) {
  const [selection, setSelection] = useState<FlowSelection | null>(null);
  const [selectedVersion, setSelectedVersion] = useState<string | null>(null);
  const {session, nodes, artifacts, executions} = state;
  const demo = session.workflow_demo;
  useEffect(() => {
    if (demo) setSelection(null);
  }, [demo?.step]);
  const records = flowRecords(state);
  const readOnly = session.status !== 'active';
  const closeout = artifacts.find(item => item.id === session.stop_report_id);
  const reached = (closeout && records.find(record => record.node?.id === closeout.node_id)) ?? preferredRecord(records);
  const {conclusion} = session;
  const displayedConclusion = state.conclusion_versions?.find(item => item.turn_id === selectedVersion) ?? conclusion;
  const current = readOnly || demo?.finished || conclusion ? undefined : reached;
  const rounds = [...new Set(records.map(record => record.round))].sort((a, b) => (a ?? 0) - (b ?? 0));
  const round = selection && rounds.includes(selection.round) ? selection.round : reached?.round ?? null;
  const roundRecords = records.filter(record => record.round === round).sort((a, b) => {
    const created = (record: FlowRecord) => record.proposal?.created_at ?? record.node?.created_at;
    const first = created(a), second = created(b);
    return first && second ? first.localeCompare(second) : 0;
  });
  const chosen = selection?.key === 'origin' ? undefined :
    roundRecords.find(record => record.key === selection?.key) ??
      (reached?.round === round ? reached : preferredRecord(roundRecords));
  const selectedKey = conclusion && (!selection || selection.key === 'conclusion') ? 'conclusion' : chosen?.key ?? 'origin';
  const node = chosen?.node;
  const selectedId = node?.id ?? null;
  const originCurrent = !readOnly && !records.length && !conclusion;
  const originStatus = originCurrent ? 'current' : session.brief ? 'completed' : 'archived';
  const steps: NavigationStep[] = [{key: 'origin', name: '原始假设', status: originStatus, current: originCurrent,
    label: ['原始假设', statusName(originStatus), session.brief ? '研究起点' : '待输入'].join(' · ')},
    ...roundRecords.map(record => {
      const isCurrent = record.key === current?.key;
      const name = record.stage && !stageUI[record.stage].use_proposal_title ? stageTitles[record.stage] : record.title;
      const label = [name, roundName(record.round), statusName(record.status),
        isCurrent && '当前阶段', record.title !== name && record.title].filter(Boolean).join(' · ');
      return {key: record.key, name, status: record.status, current: isCurrent, label};
    }), ...(conclusion ? [{key: 'conclusion', name: '研究结论', status: 'completed', current: !readOnly, label: '研究结论 · 已收尾'}] : [])];
  function inspect(key: string, nextRound = round) {
    setSelection({key, round: nextRound});
    onSelectStep?.();
  }
  function selectNode(id: string) {
    const record = records.find(item => item.node?.id === id);
    if (record) inspect(record.key, record.round);
  }
  const contentPane = useRef<HTMLElement>(null);
  useEffect(() => {
    if (contentPane.current) contentPane.current.scrollTop = 0;
  }, [selectedKey, round]);
  const execution = executions.find(item => item.id === node?.execution_id);
  const proposal = chosen?.proposal;
  const progress = execution?.progress;
  const outputs = artifacts.filter(item => node?.output_artifact_ids.includes(item.id));
  const stage = node ? registeredStage(node.capability_id) : undefined;
  const executing = node?.status === 'queued' || node?.status === 'running';
  const retryable = execution && canRetryExecution(execution);
  return <div className="lab-research-pane">
    <FlowNavigation steps={steps} selectedStep={selectedKey} round={round} choose={key => inspect(key)}>
      {rounds.length > 1 ? <label className="lab-round">研究轮次<select aria-label="研究轮次" value={round ?? ''}
        onChange={event => {
          const nextRound = event.target.value === '' ? null : Number(event.target.value);
          inspect(preferredRecord(records.filter(record => record.round === nextRound))?.key ?? 'origin', nextRound);
        }}>{rounds.map(value => <option key={value ?? 'unknown'} value={value ?? ''}>{roundName(value)}</option>)}</select></label> :
        round !== null && <span>{roundName(round)}</span>}
      <ResearchIterationSummary key={session.id} state={state} onInspect={selectNode} />
    </FlowNavigation>
    <section className="v2-canvas" aria-label="流程内容" ref={contentPane}><div className="v2-reading-column">
    {selectedKey === 'conclusion' && displayedConclusion ? <Conclusion conclusion={displayedConclusion} state={state}
      selectNode={selectNode} selectVersion={setSelectedVersion} /> :
    node && execution ? <section key={selectedKey} className="v2-node-detail">
      <div className="v2-node-heading">
        <div><h2>{stage && !stageUI[stage].use_proposal_title ? stageTitles[stage] : node.title}</h2><p className="v2-muted">{stage && !stageUI[stage].use_proposal_title && stageTitles[stage] !== node.title ? node.title : node.capability_id}</p></div>
        <div className="v2-node-controls">
          <span className="v2-status" data-status={node.status}>{statuses[node.status] ?? node.status}</span>
          {!demo && session.status === 'active' && ((executing && (!stageUI[stage ?? '']?.owns_execution_logs || node.status === 'queued')) || retryable) && <Button size="small" disabled={busy}
            onClick={() => mutate(() => executing ? researchApi.cancel(session.id, execution.id) : researchApi.retry(session.id, execution.id))}>
            {executing ? '取消执行' : '创建重试提案'}
          </Button>}
        </div>
      </div>
      {node.parent_node_ids.length > 0 && <div className="v2-node-dependencies"><span>依赖节点</span>
        {node.parent_node_ids.map(id => <Button size="small" key={id} onClick={() => selectNode(id)}>{nodes.find(item => item.id === id)?.title ?? id}</Button>)}
      </div>}
      {(execution.status === 'failed' || execution.status === 'canceled') && <RecoveryNotice
        guidance={recoveryFor(state, execution)} error={execution.error} onDraft={readOnly || demo ? undefined : onDraftRecovery} />}
      {executing && <div className="v2-progress"><p>{progress?.message || (node.status === 'queued' ? '等待执行资源' : '正在执行研究操作')}
        {progress?.group && ` · ${progress.group}`}</p>
        {!!progress?.total && <progress value={progress.current} max={progress.total} aria-label="训练进度" />}</div>}
      {demo && outputs.map(item => <WorkflowDemoArtifact key={item.id} artifact={item} />)}
      {!demo && stage && <RegisteredStageView key={node.id} stage={stage} state={state} node={node} execution={execution}
        proposal={proposal} result={outputs[0]} onStop={() => researchApi.cancel(session.id, execution.id)} />}
      {!demo && !stage && outputs.length > 0 && <div className="v2-output-list">
        {outputs.map(item => <ArtifactInspector key={item.id} id={session.id} value={item} />)}
      </div>}
      {proposal && <details className="v2-disclosure"><summary>决策依据与已批准配置</summary><div>
        <p>{proposal.rationale}</p>
        <dl className="lab-criteria">{([['成功条件', proposal.success_criteria], ['失败条件', proposal.failure_criteria],
          ['引用证据', proposal.evidence_refs], ['已知限制', proposal.limitations]] as const)
          .filter(([, values]) => values.length).map(([label, values]) => <div key={label}><dt>{label}</dt><dd>{values.join('、')}</dd></div>)}</dl>
        <DataView value={proposal.preflight.stage_input ?? proposal.parameters} />
        {!!proposal.input_artifact_ids.length && <DataView value={proposal.input_artifact_ids} />}
        <DataView value={state.approvals.filter(item => item.proposal_id === proposal.id)} /></div></details>}
      {outputs.map(output => <StageReceipt key={output.id} artifact={output} evidence={state.evidence} onAnalyze={onAnalyze} />)}
      {!stageUI[stage ?? '']?.owns_execution_logs && <ExecutionLogs key={execution.id} sessionId={session.id} execution={execution} cursor={state.cursor} />}
    </section> : chosen ? <section key={selectedKey} className="v2-node-detail">
      <div className="v2-node-heading"><h2>{chosen.stage ? stageTitles[chosen.stage] : chosen.title}</h2>
        <span className="v2-status" data-status={chosen.status}>{statusName(chosen.status)}</span></div>
      {proposal && <>
        {chosen.stage && <h3>{proposal.title}</h3>}
        <p>{proposal.research_question}</p>
        {proposal.rationale !== proposal.research_question && <p>{proposal.rationale}</p>}
        <dl className="lab-criteria">
          {([['成功条件', proposal.success_criteria], ['失败条件', proposal.failure_criteria], ['已知限制', proposal.limitations]] as const)
            .filter(([, values]) => values.length).map(([label, values]) =>
              <div key={label}><dt>{label}</dt><dd>{values.join('、')}</dd></div>)}
        </dl>
        {onReview && proposal.status === 'pending' && !readOnly &&
          <Button className="lab-review-link" type="primary" onClick={onReview}>审阅提案与设置</Button>}
        <details className="v2-disclosure"><summary>执行参数与预检</summary><div>
          <DataView value={proposal.preflight.stage_input ?? proposal.parameters} />
        </div></details></>}
      {!proposal && <p className="v2-muted">暂无执行详情。</p>}
    </section> : <OriginalHypothesis session={session} messages={state.messages} />}
    {nodes.length > 0 && <details className="v2-graph-panel">
      <summary><span>查看依赖图</span><small className="v2-dag-hint">共 {nodes.length} 个节点 · 按住可左右拖动浏览</small></summary>
      <Dag nodes={nodes} artifacts={artifacts} executions={executions} selectedId={selectedId} select={selectNode} />
    </details>}
    <SessionRecords activity={state.activity} evidence={state.evidence} />
    </div></section>
  </div>;
}
