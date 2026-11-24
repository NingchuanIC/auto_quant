import {lazy, Suspense, useEffect, useRef, useState, type KeyboardEvent, type ReactNode} from 'react';
import {Button} from 'antd';
import {FileTextOutlined} from '@ant-design/icons';
import {researchApi, type Execution, type Proposal, type ResearchArtifact, type ResearchEvent, type ResearchNode,
  type ResearchState} from './researchApi';
import RegisteredStageView, {stageTitles, type RegisteredStage} from './RegisteredStageView';
import {ResearchComparison} from './ResearchEvidence';
import WorkflowDemoArtifact from './WorkflowDemoArtifact';
import {canRetryExecution, recoveryFor, RecoveryNotice} from './ResearchRecovery';
import './researchNote.css';

const PortfolioCurves = lazy(() => import('./PortfolioCurves'));

function registeredStage(capability: string) {
  const stage = capability.slice(6);
  return capability.startsWith('stage.') && Object.hasOwn(stageTitles, stage) ? stage as RegisteredStage : undefined;
}

export const statuses: Record<string, string> = {active: '进行中', archived: '已归档', queued: '排队中',
  running: '执行中', completed: '已完成', failed: '失败', canceled: '已取消',
  approved: '已批准', rejected: '已拒绝', pending: '待审批', superseded: '已替换',
  current: '当前', upcoming: '未开始', ended: '分支已终止'};

const labels: Record<string, string> = {FactorSpec: '因子定义', ValidatedFactor: 'Qlib 因子验证',
  PredictionSet: '模型与验证集预测', SignalEvaluation: '信号评估', BacktestResult: '组合结果',
  FitDiagnostics: '拟合诊断', RobustnessResult: '分窗稳健性', RegimeResult: '滞后波动率分层', ResearchReport: '研究报告',
  BranchRecord: '分支终止记录', SavedFactor: '因子入库记录'};

export function DataView({value}: {value: unknown}) {
  return <pre className="v2-data">{JSON.stringify(value, null, 2)}</pre>;
}

type SignalStats = {window: {start: string; end: string}; shared_rows: number; days: number;
  scores: Record<string, {ic: number; rank_ic: number; icir: number | null; rank_icir: number | null}>;
  rank_ic_delta: number};

function ResultFacts({items}: {items: [string, unknown][]}) {
  return <dl className="v2-result-facts">{items.filter(([, value]) => value !== undefined && value !== null)
    .map(([label, value]) => <div key={label}><dt>{label}</dt>
      <dd>{typeof value === 'number' ? value.toLocaleString('zh-CN') : String(value)}</dd></div>)}</dl>;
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

function ArtifactInspector({id, value, onAnalyze}: {
  id: string; value: ResearchArtifact; onAnalyze?: (artifactId: string, type: string) => void;
}) {
  const content = value.content;
  const factor = (value.type === 'FactorSpec' ? content : content.factor) as {name: string; expression: string; description: string} | undefined;
  return <article className="v2-artifact">
    <div className="v2-artifact-head"><h3>{labels[value.type] ?? value.type}</h3>
      {onAnalyze && <Button size="small" onClick={() => onAnalyze(value.id, value.type)}>基于此产物提问</Button>}</div>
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
    <details className="v2-disclosure"><summary>原始结果与数据血缘</summary><div>
      <p className="v2-id">{value.id} · v{value.version} · Schema {value.schema_version}</p>
      {value.evidence_ids.map(evidence => <p className="v2-id" key={evidence}>证据 {evidence}</p>)}
      <DataView value={content} /><DataView value={value.metadata} />
      {value.provenance && <DataView value={value.provenance} />}
      {!!value.integrity?.length && <DataView value={value.integrity} />}
    </div></details>
  </article>;
}

function layout(nodes: ResearchNode[]) {
  const columns = new Map<string, {x: number; y: number; level: number}>();
  const rowCounts: number[] = [];
  for (const node of nodes) {
    const level = Math.max(0, ...node.parent_node_ids.map(parent => (columns.get(parent)?.level ?? -1) + 1));
    const row = rowCounts[level] ?? 0;
    rowCounts[level] = row + 1;
    columns.set(node.id, {level, x: 18 + level * 220, y: 18 + row * 86});
  }
  return {columns, width: 18 + rowCounts.length * 220, height: 18 + Math.max(1, ...rowCounts) * 86};
}

function Dag({nodes, artifacts, executions, selectedId, select}: {
  nodes: ResearchNode[]; artifacts: ResearchArtifact[]; executions: Execution[];
  selectedId: string | null; select: (id: string) => void;
}) {
  const {columns, width, height} = layout(nodes);
  const outputByNode = new Map(artifacts.map(artifact => [artifact.node_id, artifact]));
  const executionByNode = new Map(executions.map(execution => [execution.node_id, execution]));
  return <div className="v2-dag" aria-label="研究依赖图">
    <div style={{width, height}} className="v2-dag-content">
      <svg width={width} height={height} aria-hidden="true">
        {nodes.flatMap(node => node.parent_node_ids.map(parent => {
          const from = columns.get(parent), to = columns.get(node.id);
          if (!from || !to) return null;
          const x = from.x + 180, y = from.y + 30;
          const mid = (x + to.x) / 2;
          return <path key={parent + node.id} d={`M ${x} ${y} C ${mid} ${y}, ${mid} ${to.y + 30}, ${to.x} ${to.y + 30}`}
            stroke="#888888" strokeWidth="1.5" fill="none" />;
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

const stages = Object.keys(stageTitles) as RegisteredStage[];
type Step = 'origin' | RegisteredStage;
const stepNames = {origin: '原始假设', ...stageTitles};
const shortNames: Record<Step, string> = {origin: '起点', hypothesis: '假设', preparation: '准备',
  experiment: '执行', evaluation: '评估', report: '报告', reflection: '反思', iteration: '交接'};
const stageDescriptions: Record<RegisteredStage, string> = {
  hypothesis: '把研究想法写成可以检验的假设和因子公式。',
  preparation: '选择对照因子、标的范围，以及训练和验证的时间段。',
  experiment: '用历史数据运行对照组和实验组，比较加入新因子前后的表现。',
  evaluation: '比较两组的预测与回测结果，检查新因子是否有帮助。',
  report: '根据评估结果整理指标、发现和风险。',
  reflection: '回顾假设和证据，提出值得继续验证的改进。',
  iteration: '记录本轮结论，以及供下一轮研究使用的假设和因子。',
};

type FlowRecord = {
  key: string; stage?: RegisteredStage; round: number | null; status: string; title: string;
  node?: ResearchNode; proposal?: Proposal;
};
type FlowSelection = {step: Step | 'other'; round: number | null; recordKey?: string};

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
      {evidence.slice(-6).map(item => <details key={item.id}><summary>{item.kind} · {item.id}</summary>
        <DataView value={item.observations} /></details>)}
    </section>}
  </details>;
}

function FlowNavigation({steps, selectedStep, round, choose, children}: {
  steps: {key: Step; status: string; current: boolean; label: string}[];
  selectedStep: FlowSelection['step']; round: number | null; choose: (step: Step) => void; children: ReactNode;
}) {
  const rail = useRef<HTMLElement>(null);
  useEffect(() => {
    const nav = rail.current;
    const active = nav?.querySelector<HTMLButtonElement>('button[aria-pressed="true"]');
    if (!nav || !active || nav.scrollWidth <= nav.clientWidth) return;
    const bounds = nav.getBoundingClientRect();
    const button = active.getBoundingClientRect();
    if (button.left < bounds.left) nav.scrollLeft += button.left - bounds.left;
    else if (button.right > bounds.right) nav.scrollLeft += button.right - bounds.right;
  }, [selectedStep]);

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

  return <nav className="v2-flow" aria-label="流程节点" ref={rail} data-round={round ?? undefined}>
    <div className="v2-flow-track" role="toolbar" aria-label="切换研究步骤" aria-orientation="horizontal">
      <span className="v2-flow-line" aria-hidden="true" />
      {steps.map((step, index) =>
        <button key={step.key} type="button" className="v2-flow-step" aria-label={step.label} data-stage={step.key}
          aria-current={step.current ? 'step' : undefined} aria-pressed={selectedStep === step.key}
          data-status={step.status} tabIndex={selectedStep === step.key || (selectedStep === 'other' && index === 0) ? 0 : -1}
          onKeyDown={event => handleKey(event, index)} onClick={() => choose(step.key)}>
          <span className="v2-flow-dot" aria-hidden="true" />
          <span className="v2-flow-label" data-short={shortNames[step.key]}>{stepNames[step.key]}</span>
          <span className="v2-flow-status">{statusName(step.status)}</span>
        </button>)}
    </div>
    {children}
  </nav>;
}

export function ResearchCanvas({state, onAnalyze, onDraftRecovery, onSelectStep, children, mutate, busy}: {
  state: ResearchState; onAnalyze?: (id: string, type: string) => void;
  onDraftRecovery?: (draft: string) => void;
  onSelectStep?: () => void; children?: ReactNode;
  mutate: (action: () => Promise<unknown>) => void; busy: boolean;
}) {
  const [selection, setSelection] = useState<FlowSelection | null>(null);
  const {session, nodes, artifacts, executions} = state;
  const demo = session.workflow_demo;
  useEffect(() => {
    if (demo) setSelection(null);
  }, [demo?.step]);
  const records = flowRecords(state);
  const registered = records.filter(record => record.stage);
  const others = records.filter(record => !record.stage);
  const archived = session.status === 'archived';
  const reached = preferredRecord(records);
  const current = archived || demo?.finished ? undefined : reached;
  const rounds = [...new Set(registered.map(record => record.round))].sort((a, b) => (a ?? 0) - (b ?? 0));
  const defaultRound = reached?.stage ? reached.round : rounds.at(-1) ?? null;
  const round = selection && rounds.includes(selection.round) ? selection.round : defaultRound;
  const step = selection?.step ?? (reached ? reached.stage ?? 'other' : 'origin');
  const roundRecords = registered.filter(record => record.round === round);
  const attempts = roundRecords.filter(record => record.stage === step);
  const chosen = records.find(record => record.key === selection?.recordKey)
    ?? (step === 'other' ? preferredRecord(others) : preferredRecord(attempts));
  const node = chosen?.node;
  const selectedId = node?.id ?? null;
  const originCurrent = !archived && !records.length;
  const originStatus = originCurrent ? 'current' : session.brief ? 'completed' : archived ? 'archived' : 'upcoming';
  const steps = [{key: 'origin' as Step, status: originStatus, current: originCurrent,
    label: ['原始假设', statusName(originStatus), session.brief ? '研究起点' : '待输入'].join(' · ')},
    ...stages.map(key => {
      const record = preferredRecord(roundRecords.filter(item => item.stage === key));
      const isCurrent = !!current && current.key === record?.key;
      const status = record?.status ?? 'upcoming';
      const label = [stepNames[key], record && roundName(record.round), statusName(status),
        isCurrent && '当前阶段', record?.title !== stepNames[key] && record?.title,
        archived && '研究已归档'].filter(Boolean).join(' · ');
      return {key, status, current: isCurrent, label};
    })];
  function inspect(next: FlowSelection) {
    setSelection(next);
    onSelectStep?.();
  }
  function inspectRecord(record: FlowRecord) {
    inspect({step: record.stage ?? 'other', round: record.stage ? record.round : round, recordKey: record.key});
  }
  function selectNode(id: string) {
    const record = records.find(item => item.node?.id === id);
    if (record) inspectRecord(record);
  }
  const contentPane = useRef<HTMLElement>(null);
  useEffect(() => {
    if (contentPane.current) contentPane.current.scrollTop = 0;
  }, [selectedId, step, round, chosen?.key]);
  const execution = executions.find(item => item.id === node?.execution_id);
  const proposal = chosen?.proposal;
  const progress = execution?.progress;
  const outputs = artifacts.filter(item => node?.output_artifact_ids.includes(item.id));
  const stage = node ? registeredStage(node.capability_id) : undefined;
  const executing = node?.status === 'queued' || node?.status === 'running';
  const retryable = execution && canRetryExecution(execution);
  return <>
    <div className="research-flow-shell">
    <FlowNavigation steps={steps} selectedStep={step} round={round} choose={key => inspect({step: key, round})}>
      {(rounds.length > 1 || others.length > 0 || attempts.length > 1) && <div className="v2-flow-options">
        {rounds.length > 1 && <label>研究轮次<select aria-label="研究轮次" value={round ?? ''}
          onChange={event => inspect({step: step === 'other' ? 'origin' : step,
            round: event.target.value === '' ? null : Number(event.target.value)})}>
          {rounds.map(value => <option key={value ?? 'unknown'} value={value ?? ''}>{roundName(value)}</option>)}
        </select></label>}
        {attempts.length > 1 && <label>阶段记录<select aria-label="阶段记录" value={chosen?.key ?? ''}
          onChange={event => { const record = attempts.find(item => item.key === event.target.value); if (record) inspectRecord(record); }}>
          {attempts.map((item, index) => <option key={item.key} value={item.key}>
            {index + 1} · {item.title} · {statusName(item.status)}
          </option>)}
        </select></label>}
        {others.length > 0 && <label>其他研究操作<select aria-label="其他研究操作" value={step === 'other' ? chosen?.key ?? '' : ''}
          onChange={event => { const record = others.find(item => item.key === event.target.value); if (record) inspectRecord(record); }}>
          <option value="" disabled>选择操作（{others.length}）</option>
          {others.map(item => <option key={item.key} value={item.key}>
            {item.title} · {statusName(item.status)}{current?.key === item.key && ' · 当前'}
          </option>)}
        </select></label>}
      </div>}
    </FlowNavigation>
      <ResearchComparison key={session.id} state={state} onInspect={selectNode} />
    </div>
    {children}
    <section className="v2-canvas" aria-label="流程内容" ref={contentPane}><div className="v2-reading-column">
    {node && execution ? <section className="v2-node-detail">
      <div className="v2-node-heading">
        <div><h2>{stage ? stageTitles[stage] : node.title}</h2><p className="v2-muted">{stage ? node.title : node.capability_id}</p></div>
        <div className="v2-node-controls">
          <span className="v2-status" data-status={node.status}>{statuses[node.status] ?? node.status}</span>
          {!demo && session.status === 'active' && ((executing && (stage !== 'experiment' || node.status === 'queued')) || retryable) && <Button size="small" disabled={busy}
            onClick={() => mutate(() => executing ? researchApi.cancel(session.id, execution.id) : researchApi.retry(session.id, execution.id))}>
            {executing ? '取消执行' : '创建重试提案'}
          </Button>}
        </div>
      </div>
      {node.parent_node_ids.length > 0 && <div className="v2-node-dependencies"><span>依赖节点</span>
        {node.parent_node_ids.map(id => <Button size="small" key={id} onClick={() => selectNode(id)}>{nodes.find(item => item.id === id)?.title ?? id}</Button>)}
      </div>}
      {(execution.status === 'failed' || execution.status === 'canceled') && <RecoveryNotice
        guidance={recoveryFor(state, execution)} error={execution.error} onDraft={archived || demo ? undefined : onDraftRecovery} />}
      {executing && <div className="v2-progress"><p>{progress?.message || (node.status === 'queued' ? '等待执行资源' : '正在执行研究操作')}
        {progress?.group && ` · ${progress.group}`}</p>
        {!!progress?.total && <progress value={progress.current} max={progress.total} aria-label="训练进度" />}</div>}
      {demo && outputs.map(item => <WorkflowDemoArtifact key={item.id} artifact={item} />)}
      {!demo && stage && <RegisteredStageView key={node.id} stage={stage} state={state} node={node} execution={execution}
        proposal={proposal} result={outputs[0]} onStop={() => researchApi.cancel(session.id, execution.id)} />}
      {!demo && !stage && outputs.length > 0 && <div className="v2-output-list">
        {outputs.map(item => <ArtifactInspector key={item.id} id={session.id} value={item} onAnalyze={onAnalyze} />)}
      </div>}
      {proposal && <details className="v2-disclosure"><summary>输入与已批准配置</summary><div><DataView value={proposal.parameters} />
        {!!proposal.input_artifact_ids.length && <DataView value={proposal.input_artifact_ids} />}
        <DataView value={state.approvals.filter(item => item.proposal_id === proposal.id)} /></div></details>}
      {stage !== 'experiment' && <ExecutionLogs key={execution.id} sessionId={session.id} execution={execution} cursor={state.cursor} />}
    </section> : step !== 'origin' ? <section className="v2-node-detail">
      <div className="v2-node-heading"><h2>{step === 'other' ? chosen?.title : stepNames[step]}</h2>
        <span className="v2-status" data-status={chosen?.status ?? 'upcoming'}>{statusName(chosen?.status ?? 'upcoming')}</span></div>
      {step !== 'other' && <p>{stageDescriptions[step]}</p>}
      {proposal ? <div><h3>{proposal.title}</h3><p>{proposal.research_question}</p>
        {proposal.rationale !== proposal.research_question && <p>{proposal.rationale}</p>}</div> :
        <p className="v2-muted">{node ? '暂无执行详情。' : archived ? '归档时，这个阶段没有研究记录。' : '这个阶段尚未开始。'}</p>}
    </section> : <OriginalHypothesis session={session} messages={state.messages} />}
    {nodes.length > 0 && <details className="v2-graph-panel">
      <summary>查看依赖图</summary>
      <Dag nodes={nodes} artifacts={artifacts} executions={executions} selectedId={selectedId} select={selectNode} />
    </details>}
    <SessionRecords activity={state.activity} evidence={state.evidence} />
    </div></section>
  </>;
}
