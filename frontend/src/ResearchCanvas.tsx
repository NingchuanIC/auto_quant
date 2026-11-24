import {lazy, Suspense, useEffect, useMemo, useRef, useState} from 'react';
import {researchApi, type Execution, type ResearchArtifact, type ResearchEvent, type ResearchNode,
  type ResearchState} from './researchApi';
import RegisteredStageView, {stageTitles, type RegisteredStage} from './RegisteredStageView';

import {RollingStatus, type RollingCheck} from './RollingStatus';

const PortfolioCurves = lazy(() => import('./PortfolioCurves'));

function registeredStage(capability: string) {
  const stage = capability.slice(6);
  return capability.startsWith('stage.') && Object.hasOwn(stageTitles, stage) ? stage as RegisteredStage : undefined;
}

export const statuses: Record<string, string> = {active: '进行中', stopped: '研究已停止', invalidated: '已失效', archived: '已归档', queued: '排队中',
  running: '执行中', completed: '已完成', failed: '失败', canceled: '已取消',
  approved: '已批准', rejected: '已拒绝', pending: '待审批', superseded: '已替换'};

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
      {onAnalyze && <button type="button" onClick={() => onAnalyze(value.id, value.type)}>基于此产物提问</button>}</div>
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

function workflowOrder(nodes: ResearchNode[]) {
  const byId = new Map(nodes.map(node => [node.id, node]));
  const visited = new Set<string>();
  const ordered: ResearchNode[] = [];
  function visit(node: ResearchNode) {
    if (visited.has(node.id)) return;
    visited.add(node.id);
    for (const id of node.parent_node_ids) {
      const parent = byId.get(id);
      if (parent) visit(parent);
    }
    ordered.push(node);
  }
  // Creation time preserves the order of independent branches and retries.
  // Parent links also work for older snapshots without creation timestamps.
  const chronological = [...nodes].sort((a, b) => (a.created_at ?? '').localeCompare(b.created_at ?? ''));
  chronological.forEach(visit);
  return ordered;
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
            stroke="#7c8ca5" strokeWidth="1.5" fill="none" />;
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

export function ResearchCanvas({state, onAnalyze, mutate, busy}: {
  state: ResearchState; onAnalyze?: (id: string, type: string) => void;
  mutate: (action: () => Promise<unknown>) => void; busy: boolean;
}) {
  const [selectedId, select] = useState<string | null>(null);
  const contentPane = useRef<HTMLElement>(null);
  useEffect(() => {
    if (contentPane.current) contentPane.current.scrollTop = 0;
  }, [selectedId]);
  const {session, artifacts, executions, proposals} = state;
  const nodes = useMemo(() => workflowOrder(state.nodes), [state.nodes]);
  const node = nodes.find(item => item.id === selectedId);
  const execution = executions.find(item => item.id === node?.execution_id);
  const proposal = proposals.find(item => item.id === node?.proposal_id);
  const progress = execution?.progress;
  const outputs = artifacts.filter(item => node?.output_artifact_ids.includes(item.id));
  const stage = node ? registeredStage(node.capability_id) : undefined;
  const rolling = stage === 'evaluation' ? (outputs[0]?.content.metadata as {walk_forward?: RollingCheck})?.walk_forward : undefined;
  const executing = node?.status === 'queued' || node?.status === 'running';
  const retryable = node?.status === 'failed' || node?.status === 'canceled';
  return <>
    <aside className="v2-flow" aria-label="研究流程">
      <div className="v2-pane-head"><h2>研究流程</h2><span>{nodes.length} 个操作</span></div>
      <nav aria-label="流程节点">
        <button type="button" className="v2-flow-step" aria-pressed={selectedId === null} onClick={() => select(null)}>
          <span className="v2-step-icon" aria-hidden="true">◇</span>
          <span className="v2-step-copy"><strong>原始假设</strong><small>{session.brief ? '研究起点' : '待输入'}</small></span>
        </button>
        {nodes.map(item => {
          const itemStage = registeredStage(item.capability_id);
          const handoff = itemStage === 'iteration';
          return <button type="button" className={`v2-flow-step${handoff ? ' v2-iteration-step' : ''}`} key={item.id} title={item.title}
          aria-pressed={selectedId === item.id} onClick={() => select(item.id)}>
          <span className="v2-step-icon" aria-hidden="true">{handoff ? '⚑' : <span className={`v2-dot ${item.status}`} />}</span>
          <span className="v2-step-copy"><strong>{itemStage ? stageTitles[itemStage] : item.title}</strong>
            <small>{item.iteration && `第 ${item.iteration} 轮 · `}{item.branch_ended ? '分支已终止' : statuses[item.status] ?? item.status}</small></span>
          </button>;
        })}
      </nav>
      {nodes.length === 0 && <p className="v2-flow-empty">批准提案后，操作会出现在这里。</p>}
    </aside>
    <section className="v2-canvas" aria-label="流程内容" ref={contentPane}><div className="v2-reading-column">
    {node && execution ? <section className="v2-node-detail">
      <div className="v2-node-heading">
        <div><h2>{stage ? stageTitles[stage] : node.title}</h2><p className="v2-muted">{stage ? node.title : node.capability_id}</p></div>
        <div className="v2-node-controls">
          <span className="v2-status" data-status={node.status}>{statuses[node.status] ?? node.status}</span>
          {session.status === 'active' && ((executing && (stage !== 'experiment' || node.status === 'queued')) || retryable) && <button type="button" disabled={busy}
            onClick={() => mutate(() => executing ? researchApi.cancel(session.id, execution.id) : researchApi.retry(session.id, execution.id))}>
            {executing ? '取消执行' : '创建重试提案'}
          </button>}
        </div>
      </div>
      {node.parent_node_ids.length > 0 && <div className="v2-node-dependencies"><span>依赖节点</span>
        {node.parent_node_ids.map(id => <button key={id} onClick={() => select(id)}>{nodes.find(item => item.id === id)?.title ?? id}</button>)}
      </div>}
      {execution.error && <div className="v2-error" role="alert"><p>{execution.error.message}</p><small>{execution.error.code}</small></div>}
      {executing && <div className="v2-progress"><p>{progress?.message || (node.status === 'queued' ? '等待执行资源' : '正在执行研究操作')}
        {progress?.group && ` · ${progress.group}`}</p>
        {!!progress?.total && <progress value={progress.current} max={progress.total} aria-label="训练进度" />}</div>}
      {rolling && <RollingStatus check={rolling} busy={busy} onAction={session.status === 'active' ?
        command => mutate(() => researchApi.rolling(session.id, outputs[0].id, rolling.attempt, command)) : undefined}/>}
      {stage && <RegisteredStageView key={node.id} stage={stage} state={state} node={node} execution={execution}
        proposal={proposal} result={outputs[0]} onStop={() => researchApi.cancel(session.id, execution.id)} />}
      {!stage && outputs.length > 0 && <div className="v2-output-list">
        {outputs.map(item => <ArtifactInspector key={item.id} id={session.id} value={item} onAnalyze={onAnalyze} />)}
      </div>}
      {proposal && <details className="v2-disclosure"><summary>输入与已批准配置</summary><div><DataView value={proposal.parameters} />
        {!!proposal.input_artifact_ids.length && <DataView value={proposal.input_artifact_ids} />}
        <DataView value={state.approvals.filter(item => item.proposal_id === proposal.id)} /></div></details>}
      {stage !== 'experiment' && <ExecutionLogs key={execution.id} sessionId={session.id} execution={execution} cursor={state.cursor} />}
    </section> : <section className="v2-node-detail">
      <div className="v2-node-heading"><h2>原始假设</h2></div>
      {session.brief ? <p className="v2-hypothesis">{session.brief}</p> :
        <p className="v2-empty">在右侧发送第一条假设后，原文会显示在这里。</p>}
      {session.plan && <section className="v2-plan"><h3>当前计划</h3>
        <p>{session.plan.summary}</p>
        {session.plan.next_question && <p><strong>下一步</strong> {session.plan.next_question}</p>}
        {!!session.plan.open_questions.length && <ul>{session.plan.open_questions.map((item, index) => <li key={index}>{item}</li>)}</ul>}
      </section>}
      {session.holdout_start && <p className="v2-muted">保留测试集自 {session.holdout_start} 起</p>}
    </section>}
    {nodes.length > 0 && <details className="v2-graph-panel">
      <summary>查看依赖图</summary>
      <Dag nodes={nodes} artifacts={artifacts} executions={executions} selectedId={selectedId} select={select} />
    </details>}
    </div></section>
  </>;
}
