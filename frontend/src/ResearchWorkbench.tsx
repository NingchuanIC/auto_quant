import {lazy, Suspense, useEffect, useRef, useState, type FormEvent} from 'react';
import type {ApprovalMode, AssetType, PreparationSettings} from './api';
import {ApiKeyDialog} from './ApiKeyDialog';
import {AssetSelector} from './AssetSelector';
import {BaselinePicker} from './BaselinePicker';
import {PreparationSettingsForm} from './Preparation';
import {DataView, ResearchCanvas, statuses} from './ResearchCanvas';
import {researchApi, type Proposal, type ResearchSession, type ResearchState} from './researchApi';
import './researchWorkbench.css';

const FactorSandbox = lazy(() => import('./FactorSandbox').then(m => ({default: m.FactorSandbox})));
const AvailableFeatures = lazy(() => import('./AvailableFeatures').then(m => ({default: m.AvailableFeatures})));
const ChatMarkdown = lazy(() => import('./ChatMarkdown').then(m => ({default: m.ChatMarkdown})));

function useHash() {
  const [hash, setHash] = useState(window.location.hash);
  useEffect(() => {
    const listener = () => setHash(window.location.hash);
    window.addEventListener('hashchange', listener);
    return () => window.removeEventListener('hashchange', listener);
  }, []);
  return hash;
}

const goTo = (hash: string) => { window.location.hash = hash; };
const marketName = (market?: AssetType) => market === 'future' ? '普通期货' : 'A 股';
const showError = (error: unknown) => error instanceof Error ? error.message : String(error);
const sessionTitle = (session: ResearchSession) => session.title || (session.active_turn ? '正在拟定标题…' : '未命名研究');

type ResearchAccess = {apiKey: string; canResearch: boolean; configureKey: () => void};

function Home({apiKey, canResearch, configureKey}: ResearchAccess) {
  const [hypothesis, setHypothesis] = useState('');
  const [market, setMarket] = useState<AssetType>('stock');
  const [approvalMode, setApprovalMode] = useState<ApprovalMode>('manual');
  const [maximum, setMaximum] = useState('3');
  const [sessions, setSessions] = useState<ResearchSession[]>([]);
  const [search, setSearch] = useState('');
  const [status, setStatus] = useState('all');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const attempt = useRef<{settings: string; id?: string}>();
  const limit = approvalMode === 'auto' ? Number(maximum) : undefined;
  const validLimit = limit === undefined || (Number.isInteger(limit) && limit >= 1 && limit <= 100);
  const waitingForTitle = sessions.some(item => !item.title && item.active_turn);
  useEffect(() => {
    let current = true;
    const load = () => researchApi.list().then(result => { if (current) setSessions(result); })
      .catch(e => { if (current) setError(showError(e)); });
    void load();
    const timer = waitingForTitle ? window.setInterval(load, 4000) : undefined;
    return () => { current = false; window.clearInterval(timer); };
  }, [waitingForTitle]);
  async function create(event: FormEvent) {
    event.preventDefault();
    if (!canResearch) { configureKey(); return; }
    if (busy || !hypothesis.trim() || !validLimit) return;
    setBusy(true);
    setError('');
    try {
      const settings = JSON.stringify([hypothesis, market, approvalMode, limit]);
      if (attempt.current?.settings !== settings) attempt.current = {settings, id: crypto.randomUUID?.()};
      const session = await researchApi.create(hypothesis, market, apiKey, approvalMode, limit, attempt.current.id);
      goTo(`#research/${session.id}`);
    } catch (err) { setError(showError(err)); }
    finally { setBusy(false); }
  }
  const terms = search.trim().toLocaleLowerCase().split(/\s+/).filter(Boolean);
  const visible = sessions.filter(item => (status === 'all' || item.status === status) &&
    terms.every(term => [item.title, item.brief].some(value => value?.toLocaleLowerCase().includes(term))));
  return <main className="v2-home">
    <div className="v2-home-title"><h1>量化研究工作台</h1><p>从一个假设开始，检验因子与信号。</p></div>
    {error && <p className="v2-error" role="alert">{error}</p>}
    <form className="v2-card v2-create" onSubmit={create}>
      <label htmlFor="initial-hypothesis">研究假设</label>
      <textarea id="initial-hypothesis" value={hypothesis} onChange={e => setHypothesis(e.target.value)}
        required maxLength={4000} rows={4} placeholder="例如：异常放量后，短期价格更容易出现反转。" />
      <fieldset className="v2-approval-settings">
        <legend>审批方式</legend>
        <div className="v2-approval-options">{(['manual', 'auto'] as const).map(mode =>
          <label key={mode}><input type="radio" name="approval-mode" value={mode} checked={approvalMode === mode}
            onChange={() => setApprovalMode(mode)} />{mode === 'auto' ? '自动审批' : '人工审批'}</label>)}</div>
        {approvalMode === 'auto' && <label className="v2-iteration-limit">最大迭代轮次
          <input type="number" min={1} max={100} step={1} required value={maximum} onChange={event => setMaximum(event.target.value)} />
        </label>}
      </fieldset>
      <AssetSelector value={market} onChange={setMarket} />
      <div className="v2-create-actions">
        {canResearch ? <button type="submit" className="v2-primary" disabled={busy || !hypothesis.trim() || !validLimit}>
          {busy ? '正在开始…' : '开始研究'}
        </button> : <>
          <p className="v2-muted">开始研究前，请先配置 DeepSeek API Key。</p>
          <button type="button" className="v2-primary" onClick={configureKey}>配置 API Key</button>
        </>}
      </div>
    </form>
    <nav className="v2-home-tools" aria-label="研究工具">
      <a href="#factors"><span aria-hidden="true">◇</span>因子库 <span aria-hidden="true">→</span></a>
      <a href="#features"><span aria-hidden="true">◫</span>可用字段 <span aria-hidden="true">→</span></a>
    </nav>
    <section className="v2-history" aria-labelledby="v2-history-title">
      <div className="v2-history-heading">
        <h2 id="v2-history-title">研究会话</h2>
        <div className="v2-filters"><input type="search" aria-label="搜索研究标题或假设" placeholder="搜索标题或假设"
          value={search} onChange={e => setSearch(e.target.value)} />
          <select aria-label="按状态筛选" value={status} onChange={e => setStatus(e.target.value)}>
            <option value="all">全部状态</option><option value="active">进行中</option><option value="archived">已归档</option><option value="stopped">研究已停止</option>
          </select></div>
      </div>
      {visible.length ? <ul className="v2-session-list">{visible.map(item => <li key={item.id}>
        <a href={`#research/${item.id}`}>
          <span className="v2-session-marker" aria-hidden="true">{item.market === 'future' ? '◇' : '▤'}</span>
          <span className="v2-session-copy">
            <strong title={sessionTitle(item)}>{sessionTitle(item)}</strong>
            <span className="v2-session-brief">{item.brief || '尚无研究假设'}</span>
          </span>
          <span className="v2-session-meta">
            <span className="v2-status">{statuses[item.status]}</span>
            <small>{marketName(item.market)} · {new Date(item.updated_at).toLocaleDateString('zh-CN')}</small>
          </span>
          <span className="v2-session-arrow" aria-hidden="true">›</span>
        </a>
      </li>)}</ul> : <p className="v2-history-empty">{search || status !== 'all' ? '没有匹配的研究。' : '还没有研究会话。'}</p>}
    </section>
  </main>;
}

function ApprovalCard({sessionId, proposal, apiKey, busy, mutate, onDiscuss}: {
  sessionId: string; proposal: Proposal; apiKey: string; busy: boolean;
  mutate: (action: () => Promise<unknown>) => void; onDiscuss: () => void;
}) {
  const [editor, setEditor] = useState<'baseline' | 'settings' | null>(null);
  const [parameters, setParameters] = useState(JSON.stringify(proposal.parameters, null, 2));
  const approvedInput = proposal.preflight.stage_input as {settings?: PreparationSettings} | undefined;
  const preparation = proposal.capability_id === 'stage.preparation' && approvedInput?.settings;
  const reviewReason = proposal.review_reason || proposal.confirmation_reason;
  const [settings, setSettings] = useState(approvedInput?.settings);
  const [feedback, setFeedback] = useState('');
  const [error, setError] = useState('');
  function edit() {
    setError('');
    if (preparation && settings) {
      if (!settings.baseline_factor_ids?.length) {
        setError('请为对照组选择至少一个因子。');
        return;
      }
      const {baseline_factors, ...selected} = settings;
      mutate(() => researchApi.edit(sessionId, proposal, {settings: selected}, feedback));
      return;
    }
    try {
      const value: unknown = JSON.parse(parameters);
      if (typeof value !== 'object' || value === null || Array.isArray(value)) throw new Error('参数须为 JSON 对象');
      mutate(() => researchApi.edit(sessionId, proposal, value as Record<string, unknown>, feedback));
    } catch (err) { setError(showError(err)); }
  }
  function openEditor(section: 'baseline' | 'settings') {
    setSettings(approvedInput?.settings);
    setParameters(JSON.stringify(proposal.parameters, null, 2));
    setError('');
    setEditor(section);
  }
  const scope = [
    ['输入产物', proposal.input_artifact_ids], ['证据引用', proposal.evidence_refs],
    ['保留设置', proposal.preserved_settings], ['改变的条件', proposal.changed_conditions],
  ] as const;
  const review = [
    ['预计产物', proposal.expected_outputs], ['成功条件', proposal.success_criteria],
    ['失败条件', proposal.failure_criteria], ['限制', proposal.limitations],
  ] as const;
  return <article className="v2-proposal" aria-label="待审批提案">
    <div className="v2-proposal-heading">
      <small className="v2-muted">版本 {proposal.version}</small>
      <h3>{proposal.title}</h3>
      <p>{proposal.research_question}</p>
      {proposal.rationale !== proposal.research_question && <p className="v2-proposal-rationale">{proposal.rationale}</p>}
    </div>
    {reviewReason && <div className="v2-review-reason">
      <p>{reviewReason}</p><button type="button" onClick={onDiscuss}>在对话中回复</button>
    </div>}
    {preparation && !editor &&
      <div className="prep-settings-summary">
        <div><span>模型</span><strong>{preparation.model}</strong></div>
        <div><span>标的池</span><strong>{preparation.market}</strong></div>
        <div><span>对照因子</span><strong>{preparation.baseline_factor_ids?.length ?? 0} 个已选</strong>
          <button type="button" className="v2-baseline-choose" disabled={busy} onClick={() => openEditor('baseline')}>选择对照因子</button></div>
        <div><span>训练区间</span><strong>{preparation.train_start} 至 {preparation.train_end}</strong></div>
        <div><span>验证区间</span><strong>{preparation.valid_start} 至 {preparation.valid_end}</strong></div>
        <div><span>测试区间</span><strong>{preparation.test_start} 至 {preparation.test_end}</strong></div>
      </div>}
    <dl className="v2-scope">{review.filter(([, values]) => values.length).map(([name, values]) =>
      <div key={name}><dt>{name}</dt><dd><ul>{values.map((value, index) => <li key={index}>{value}</li>)}</ul></dd></div>)}</dl>
    <details className="v2-disclosure"><summary>依赖、执行参数与预检</summary><div>
      <div className="v2-tools"><code>{proposal.capability_id}</code><code>{proposal.skill}</code></div>
      {scope.some(([, values]) => values.length) && <dl className="v2-scope">
        {scope.filter(([, values]) => values.length).map(([name, values]) =>
          <div key={name}><dt>{name}</dt><dd><ul>{values.map((value, index) => <li key={index}>{value}</li>)}</ul></dd></div>)}
      </dl>}
      <DataView value={proposal.preflight.stage_input ?? proposal.preflight} />
    </div></details>
    <label className="v2-feedback">审批反馈<input placeholder="例如：保留公式，仅改变验证窗口" maxLength={2000}
      value={feedback} onChange={e => setFeedback(e.target.value)} /></label>
    {error && <p role="alert" className="v2-error">{error}</p>}
    {editor === 'baseline' && settings && <BaselinePicker value={settings} onChange={setSettings} disabled={busy} />}
    {editor === 'settings' && (preparation && settings ?
      <fieldset disabled={busy}><PreparationSettingsForm value={settings} onChange={setSettings} /></fieldset> :
      <label>编辑参数<textarea value={parameters} rows={10} onChange={e => setParameters(e.target.value)} /></label>)}
    <div className="v2-proposal-actions">
      {editor ? <><button className="v2-primary" disabled={busy} onClick={edit}>{editor === 'baseline' ? '保存对照因子' : '保存新版本'}</button>
        <button disabled={busy} onClick={() => {setEditor(null); setError('');}}>取消编辑</button></> :
        <><button className="v2-primary" disabled={busy} onClick={() => mutate(() => researchApi.decide(sessionId, proposal, 'approve', feedback, apiKey))}>批准执行</button>
          {(!proposal.capability_id.startsWith('stage.') || ['stage.hypothesis', 'stage.preparation'].includes(proposal.capability_id)) &&
            <button disabled={busy} onClick={() => openEditor('settings')}>{preparation ? '编辑实验设置' : '编辑'}</button>}
          <button disabled={busy} onClick={() => mutate(() => researchApi.decide(sessionId, proposal, 'reject', feedback, apiKey))}>拒绝</button></>}
    </div>
  </article>;
}

function ApprovalHistory({state, readOnly}: {state: ResearchState; readOnly: boolean}) {
  const items = [...(state.proposal_history ?? []), ...state.proposals.filter(proposal => readOnly || proposal.status !== 'pending')];
  items.sort((a, b) => (a.created_at ?? '').localeCompare(b.created_at ?? '') || a.version - b.version);
  if (!items.length) return null;
  return <section className="v2-approval-history" aria-label="审批历史">
    <h3>审批历史</h3>
    {items.map(proposal => {
      const record = state.approvals.find(item => item.proposal_id === proposal.id && item.version === proposal.version);
      const status = proposal.status === 'revised' ? '已修订' : statuses[proposal.status] ?? proposal.status;
      return <details className="v2-disclosure" key={`${proposal.id}:${proposal.version}`}>
        <summary><strong>{proposal.title}</strong><span>{record?.source === 'auto' ? '自动批准' : status} · 版本 {proposal.version}</span></summary>
        <div><p>{proposal.research_question}</p><p>{proposal.rationale}</p>
          {proposal.reused_execution && <p>已复用执行记录 {proposal.execution_id}</p>}
          {record?.feedback && <p>{record.feedback}</p>}
          {proposal.review_reason && <p>{proposal.review_reason}</p>}
          <DataView value={proposal.preflight.stage_input ?? proposal.parameters} />
        </div>
      </details>;
    })}
  </section>;
}

function Workspace({id, apiKey, canResearch, configureKey}: {id: string} & ResearchAccess) {
  const [state, setState] = useState<ResearchState | null>(null);
  const [draft, setDraft] = useState('');
  const [error, setError] = useState('');
  const [connectionError, setConnectionError] = useState('');
  const [busy, setBusy] = useState(false);
  const [online, setOnline] = useState(false);
  const [mobilePane, setMobilePane] = useState<'workflow' | 'agent'>('workflow');
  const [agentPane, setAgentPane] = useState<'conversation' | 'approval'>('conversation');
  const textarea = useRef<HTMLTextAreaElement>(null);
  const refreshRef = useRef<() => void>(() => {});
  const conversationPanel = useRef<HTMLDivElement>(null);
  const approvalPanel = useRef<HTMLDivElement>(null);
  const followConversation = useRef(true);
  useEffect(() => {
    let live = true;
    let reading = false;
    let again = false;
    let stream: EventSource | undefined;
    async function refresh() {
      if (!live) return;
      if (reading) { again = true; return; }
      reading = true;
      try {
        const next = await researchApi.snapshot(id);
        if (!live) return;
        setConnectionError('');
        setState(current => !current || next.cursor >= current.cursor ? next : current);
        if (!stream && typeof EventSource !== 'undefined') {
          stream = researchApi.stream(id, next.cursor);
          stream.onopen = () => { if (live) setOnline(true); };
          stream.onmessage = () => { void refresh(); };
          stream.onerror = () => { if (live) { setOnline(false); void refresh(); } };
        }
      } catch (err) { if (live) setConnectionError(showError(err)); }
      finally {
        reading = false;
        if (again) { again = false; void refresh(); }
      }
    }
    refreshRef.current = () => { void refresh(); };
    void refresh();
    const timer = window.setInterval(refreshRef.current, 8000);
    return () => { live = false; stream?.close(); window.clearInterval(timer); };
  }, [id]);

  async function mutate(action: () => Promise<unknown>) {
    if (busy) return;
    setBusy(true);
    setError('');
    try { await action(); }
    catch (err) { setError(showError(err)); }
    finally { refreshRef.current(); setBusy(false); }
  }
  useEffect(() => {
    const panel = conversationPanel.current;
    if (panel && followConversation.current && agentPane === 'conversation') panel.scrollTop = panel.scrollHeight;
  }, [state?.messages.length, agentPane, mobilePane]);
  const latestProposal = state?.proposals.at(-1);
  useEffect(() => {
    if (agentPane === 'approval' && approvalPanel.current) approvalPanel.current.scrollTop = approvalPanel.current.scrollHeight;
  }, [agentPane, latestProposal?.id, latestProposal?.version]);
  if (!state) return <main className="v2-home">{connectionError ? <p role="alert">{connectionError}</p> : <p>读取研究工作区…</p>}</main>;
  const session = state.session;
  const archived = session.status !== 'active';
  const stopped = session.status === 'stopped';
  const viewingApproval = agentPane === 'approval';
  const proposals = state.proposals.filter(item => item.status === 'pending');
  const automatic = session.approval_mode === 'auto';
  const currentIteration = Math.max(0, ...state.nodes.map(node => node.iteration ?? 0));
  const thinking = !!session.active_turn || state.nodes.some(node => node.status === 'running' &&
    ['stage.hypothesis', 'stage.diagnosis', 'stage.report', 'stage.reflection'].includes(node.capability_id));
  const latestExecution = state.executions.at(-1);
  const historicalFailure = latestExecution?.status === 'failed' && !latestExecution.stage_notice
    ? latestExecution.error?.message : null;
  const lastUserMessage = state.messages.filter(item => item.role === 'user').at(-1);
  function send(event: FormEvent) {
    event.preventDefault();
    if (!canResearch) { configureKey(); return; }
    if (!draft.trim()) return;
    followConversation.current = true;
    void mutate(async () => { await researchApi.message(id, draft, apiKey); setDraft(''); });
  }
  function openConversation() {
    setMobilePane('agent');
    setAgentPane('conversation');
    window.requestAnimationFrame(() => textarea.current?.focus());
  }
  function analyze(artifactId: string, type: string) {
    setDraft(value => `${value ? value + '\n' : ''}请参考产物 ${artifactId}（${type}），`);
    openConversation();
  }
  return <main className="v2-workspace">
    <div className="v2-workspace-head">
      <div className="v2-workspace-title"><a href="#">← 研究会话</a><h1>{sessionTitle(session)}</h1>
        <p>{marketName(session.market)} · {statuses[session.status]} · {automatic ? `自动审批 · ${currentIteration || '待开始'} / ${session.maximum_iterations} 轮` : '人工审批'}</p></div>
      <div className="v2-workspace-controls"><span className="v2-sync" data-online={online}>{online ? '实时同步' : '轮询同步'}</span>
        {!stopped && <button disabled={busy || !!session.active_turn || state.executions.some(item => ['queued', 'running'].includes(item.status))}
          onClick={() => void mutate(() => researchApi.status(id, archived ? 'active' : 'archived'))}>
          {archived ? '恢复研究' : '归档研究'}
        </button>}</div>
    </div>
    {stopped && <p role="status">{session.stop_reason}</p>}
    {(error || connectionError) && <p className="v2-error" role="alert">{error || connectionError}</p>}
    <div className="v2-mobile-switch" role="group" aria-label="工作区视图">
      <button type="button" aria-pressed={mobilePane === 'workflow'} onClick={() => setMobilePane('workflow')}>研究流程</button>
      <button type="button" aria-pressed={mobilePane === 'agent'} onClick={() => setMobilePane('agent')}>
        对话与审批{!!proposals.length && <span className="v2-approval-count">{proposals.length}</span>}
      </button>
    </div>
    <div className="v2-workspace-grid" data-mobile-pane={mobilePane}>
      <ResearchCanvas state={state} onAnalyze={archived ? undefined : analyze} mutate={mutate} busy={busy} />
      <section className="v2-agent" aria-label="Deep Agent">
        <div className="v2-pane-head"><h2>研究助手</h2>
          <span role="status" className={thinking ? 'v2-thinking' : undefined}>
            {stopped ? '研究已停止' : thinking ? '正在思考' : archived ? '已归档' : !canResearch ? '等待 API 配置' : proposals.length ? '等待审批' : '就绪'}
          </span></div>
        <div className="v2-agent-switch" role="group" aria-label="助手视图">
          <button type="button" aria-pressed={!viewingApproval} onClick={() => setAgentPane('conversation')}>对话</button>
          <button type="button" aria-pressed={viewingApproval} onClick={() => setAgentPane('approval')}>
            {archived ? '审批历史' : '待审批'}{!archived && !!proposals.length && <span className="v2-approval-count">{proposals.length}</span>}
          </button>
        </div>
        <div className="v2-agent-body" ref={conversationPanel} hidden={viewingApproval}
          onScroll={event => {
            const {scrollTop, scrollHeight, clientHeight} = event.currentTarget;
            followConversation.current = scrollHeight - scrollTop - clientHeight < 64;
          }}>
          {state.messages.length === 0 ? <p className="v2-empty">发送一条消息，讨论下一步研究操作。</p> :
            <div className="v2-dialogue">{state.messages.map(item => <article key={item.id} className={`v2-message ${item.role}`}>
              <div className="v2-message-meta"><span>{item.role === 'user' ? '你' : 'Deep Agent'}</span>
                <time dateTime={item.created_at}>{new Date(item.created_at).toLocaleTimeString('zh-CN', {hour: '2-digit', minute: '2-digit'})}</time></div>
              {item.role === 'user' ? <p className="v2-message-text">{item.content}</p> : <div className="v2-message-markdown">
                <Suspense fallback={<p>{item.content}</p>}><ChatMarkdown content={item.content} /></Suspense>
              </div>}
            </article>)}</div>}
          {historicalFailure && <div className="v2-error" role="alert">最近一次阶段执行失败。{historicalFailure}</div>}
          {state.agent_error && <div className="v2-error" role="alert">{state.agent_error.message}
            {!archived && canResearch && state.agent_error.code === 'MODEL_AUTH_FAILED' &&
              <button onClick={configureKey}>更新 API Key</button>}
            {!archived && canResearch && !session.active_turn && !draft && state.agent_error.retryable && lastUserMessage &&
              <button onClick={() => { setDraft(lastUserMessage.content); textarea.current?.focus(); }}>填入上次消息</button>}</div>}
          {state.activity.length > 0 && <details className="v2-disclosure"><summary>工具与 Skill 活动</summary><ul className="v2-activity">
            {state.activity.map((event, i) => <li key={event.turn_id + i}><code>{event.name}</code> {event.skill} · {event.status}</li>)}
          </ul></details>}
          {state.evidence.length > 0 && <details className="v2-disclosure"><summary>已验证的研究观察</summary>
            {state.evidence.slice(-6).map(item => <details key={item.id}><summary>{item.kind} · {item.id}</summary>
              <DataView value={item.observations} /></details>)}</details>}
        </div>
        <div className="v2-agent-body v2-approval-pane" ref={approvalPanel} hidden={!viewingApproval}>
          <ApprovalHistory state={state} readOnly={archived} />
          {!archived && !proposals.length && <p className="v2-empty">没有待审批的提案。</p>}
          {!archived && proposals.map(proposal => <ApprovalCard key={proposal.id + ':' + proposal.version} sessionId={id}
            proposal={proposal} apiKey={apiKey} busy={busy} mutate={mutate} onDiscuss={openConversation} />)}
        </div>
        {!archived && !viewingApproval && !canResearch && !session.active_turn && <div className="v2-compose">
          <div className="v2-row v2-wrap"><p className="v2-muted">配置 DeepSeek API Key 后即可发送研究消息。</p>
            <button className="v2-primary" onClick={configureKey}>配置 API Key</button></div>
        </div>}
        {!archived && !viewingApproval && (canResearch || !!session.active_turn) && <form className="v2-compose" onSubmit={send}>
          <textarea aria-label="研究消息" ref={textarea} value={draft} maxLength={4000} rows={3}
            placeholder={session.brief ? '追加问题、调整方案，或引用历史产物…' : '输入你的第一个研究假设…'}
            onChange={e => setDraft(e.target.value)} />
          <div className="v2-row"><span className="v2-muted">{draft.length}/4000</span>
            {session.active_turn ? <button type="button" disabled={busy}
              onClick={() => void mutate(() => researchApi.cancelTurn(id, session.active_turn!))}>停止规划</button> :
              <button type="submit" className="v2-primary" disabled={busy || !draft.trim()}>发送</button>}</div>
        </form>}
      </section>
    </div>
  </main>;
}

export default function ResearchWorkbench() {
  const hash = useHash();
  const [key, setKey] = useState('');
  const [serverKey, setServerKey] = useState(false);
  const [owner, setOwner] = useState('local');
  const [keyDialog, setKeyDialog] = useState(false);
  useEffect(() => {
    let live = true;
    fetch('/api/session').then(response => response.ok ? response.json() : null).catch(() => null)
      .then(user => {
        if (!live) return;
        const account = user?.username || 'local';
        setOwner(account);
        try {
          if (sessionStorage.getItem('quant-deepseek-key-owner') === account)
            setKey(sessionStorage.getItem('quant-deepseek-key') ?? '');
        } catch { /* Private browsing may disable storage. */ }
      });
    researchApi.modelAccess().then(access => { if (live) setServerKey(access.server_key_configured === true); })
      .catch(() => { /* A browser key can still be supplied directly. */ });
    return () => { live = false; };
  }, []);
  function save(value: string) {
    setKey(value);
    try {
      if (value) {
        sessionStorage.setItem('quant-deepseek-key', value);
        sessionStorage.setItem('quant-deepseek-key-owner', owner);
      } else {
        sessionStorage.removeItem('quant-deepseek-key');
        sessionStorage.removeItem('quant-deepseek-key-owner');
      }
    } catch { /* Private browsing may disable storage. */ }
  }
  const access: ResearchAccess = {apiKey: key, canResearch: !!key.trim() || serverKey, configureKey: () => setKeyDialog(true)};
  return <div className="v2">
    <header className="v2-header"><a href="#" className="v2-brand"><span className="brand-icon" aria-hidden="true">◈</span>AutoAgent</a>
      <div className="v2-row"><button onClick={() => setKeyDialog(true)}>API Key</button>
        {owner !== 'local' && <button onClick={() => { save(''); void fetch('/api/session', {method: 'DELETE'}).then(() => window.location.assign('/')); }}>退出</button>}</div>
    </header>
    <Suspense fallback={<p className="v2-home">正在加载工作区…</p>}>
      {hash.startsWith('#research/') ? <Workspace key={hash} id={hash.slice(10)} {...access} /> :
        hash === '#factors' ? <FactorSandbox /> : hash === '#features' ? <AvailableFeatures /> : <Home {...access} />}
    </Suspense>
    <ApiKeyDialog open={keyDialog} value={key} onSave={save} onClear={() => save('')} onClose={() => setKeyDialog(false)} />
  </div>;
}
