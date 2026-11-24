import {lazy, Suspense, useCallback, useEffect, useReducer, useRef, useState, type FormEvent, type ReactNode} from 'react';
import {Button, ConfigProvider, Dropdown, Input, Modal, Radio, type GetRef} from 'antd';
import zhCN from 'antd/locale/zh_CN';
import {ArrowUpOutlined, AuditOutlined, BorderOutlined, EllipsisOutlined, ApartmentOutlined, FileDoneOutlined, HistoryOutlined, ProfileOutlined, ExperimentOutlined, FolderOpenOutlined, FundProjectionScreenOutlined, SlidersOutlined, InboxOutlined, LoadingOutlined, PlayCircleOutlined} from '@ant-design/icons';
import NewResearch from './NewResearch';
import ResearchSidebar from './ResearchSidebar';
import {workbenchTheme} from './theme';
import type {ApprovalMode, AssetType, PreparationSettings} from './api';
import {ApiKeyDialog} from './ApiKeyDialog';
import {BaselinePicker} from './BaselinePicker';
import {PreparationSettingsForm} from './Preparation';
import {MeasurementSettings} from './Measurement';
import {DataView, ResearchCanvas, statuses} from './ResearchCanvas';
import {recoveryFor, RecoveryNotice} from './ResearchRecovery';
import {researchApi, ResearchHttpError, type Proposal, type ResearchExampleId, type ResearchSession, type ResearchState, type WorkflowDemo} from './researchApi';
import {DemoControls, DemoEntrance, useDemoPlayback} from './WorkspaceDemo';
import {sessionTitle} from './researchTitle';
import './researchWorkbench.css';
import './researchConversation.css';
import './experimentLab.css';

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
  return [hash, setHash] as const;
}

const goTo = (hash: string) => { window.location.hash = hash; };
const marketName = (market?: AssetType) => market === 'future' ? '普通期货' : 'A 股';
const showError = (error: unknown) => error instanceof Error ? error.message : String(error);

type ResearchAccess = {apiKey: string; canResearch: boolean};

function useSessionHistory(home: boolean) {
  const [sessions, setSessions] = useState<ResearchSession[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [revision, refresh] = useReducer((version: number) => version + 1, 0);
  const latestRequest = useRef(0);
  const hasLiveExperiments = home && sessions.some(item => !item.workflow_demo && item.status === 'active' &&
    (item.activity_status ? ['planning', 'pending_review', 'queued', 'running'].includes(item.activity_status) : !!item.active_turn));

  useEffect(() => {
    let live = true;
    async function load() {
      const current = ++latestRequest.current;
      try {
        const list = await researchApi.list();
        if (live && current === latestRequest.current) {
          setSessions(list.filter(item => !item.workflow_demo || item.workflow_demo.example_id));
          setError('');
        }
      } catch (err) {
        if (live && current === latestRequest.current) setError(showError(err));
      } finally {
        if (live && current === latestRequest.current) setLoading(false);
      }
    }
    void load();
    const timer = hasLiveExperiments ? window.setInterval(() => {
      if (document.visibilityState === 'visible') void load();
    }, 8000) : undefined;
    window.addEventListener('focus', load);
    return () => {
      live = false;
      window.clearInterval(timer);
      window.removeEventListener('focus', load);
    };
  }, [revision, hasLiveExperiments]);
  const remove = useCallback((id: string) => {
    latestRequest.current++;
    setSessions(current => current.filter(item => item.id !== id));
    refresh();
  }, [refresh]);
  return {sessions, loading, error, refresh, remove};
}

function ApprovalCard({sessionId, proposal, apiKey, busy, mutate, onDiscuss, demoActions}: {
  sessionId: string; proposal: Proposal; apiKey: string; busy: boolean;
  mutate: (action: () => Promise<unknown>) => void; onDiscuss: () => void;
  demoActions?: ReactNode;
}) {
  const [editor, setEditor] = useState<'baseline' | 'settings' | null>(null);
  const [parameters, setParameters] = useState(JSON.stringify(proposal.parameters, null, 2));
  const approvedInput = proposal.preflight.stage_input as {settings?: PreparationSettings} | undefined;
  const preparation = proposal.capability_id === 'stage.preparation' && approvedInput?.settings;
  const reviewReason = proposal.review_reason || proposal.confirmation_reason;
  const [settings, setSettings] = useState(approvedInput?.settings);
  const hypothesisInput = proposal.preflight.stage_input as {research_request?: string; experiment_settings_request?: string} | undefined;
  const [hypothesisRequest, setHypothesisRequest] = useState(hypothesisInput?.research_request ?? '');
  const [settingsRequest, setSettingsRequest] = useState(hypothesisInput?.experiment_settings_request ?? '');
  const [diagnosticMethod, setDiagnosticMethod] = useState(String(proposal.parameters.method ?? 'fit_gap'));
  const reflection = proposal.capability_id === 'stage.reflection';
  const [reflectionMode, setReflectionMode] = useState(String(proposal.parameters.mode ?? ''));
  const measurement = proposal.capability_id === 'stage.measurement';
  const [measurementParameters, setMeasurementParameters] = useState(proposal.parameters);
  const hypothesis = proposal.capability_id === 'stage.hypothesis' && !proposal.input_artifact_ids.length;
  const diagnostic = proposal.capability_id === 'stage.diagnostic';
  const [feedback, setFeedback] = useState('');
  const [error, setError] = useState('');
  function edit() {
    setError('');
    if (hypothesis) {
      if (!hypothesisRequest.trim()) { setError('请输入要检验的假设。'); return; }
      mutate(() => researchApi.edit(sessionId, proposal, {...proposal.parameters,
        research_request: hypothesisRequest.trim(), experiment_settings_request: settingsRequest.trim()}, feedback));
      return;
    }
    if (diagnostic) {
      mutate(() => researchApi.edit(sessionId, proposal, {...proposal.parameters, method: diagnosticMethod}, feedback));
      return;
    }
    if (reflection) {
      mutate(() => researchApi.edit(sessionId, proposal, {...proposal.parameters, mode: reflectionMode || undefined}, feedback));
      return;
    }
    if (measurement) {
      const {metrics, quantiles} = measurementParameters;
      if (!Array.isArray(metrics) || !metrics.length) { setError('请选择至少一个测量指标。'); return; }
      if (metrics.includes('quantile_returns') && !(typeof quantiles === 'number' && Number.isInteger(quantiles) && quantiles >= 2 && quantiles <= 10)) {
        setError('分组数须为 2 至 10 之间的整数。'); return;
      }
      mutate(() => researchApi.edit(sessionId, proposal, measurementParameters, feedback));
      return;
    }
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
    setHypothesisRequest(hypothesisInput?.research_request ?? '');
    setSettingsRequest(hypothesisInput?.experiment_settings_request ?? '');
    setDiagnosticMethod(String(proposal.parameters.method ?? 'fit_gap'));
    setReflectionMode(String(proposal.parameters.mode ?? ''));
    setMeasurementParameters(proposal.parameters);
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
      <p>{reviewReason}</p>{!demoActions && <Button size="small" onClick={onDiscuss}>在对话中回复</Button>}
    </div>}
    {!demoActions && preparation && !editor &&
      <div className="prep-settings-summary">
        <div><span>模型</span><strong>{preparation.model}</strong></div>
        <div><span>标的池</span><strong>{preparation.market}</strong></div>
        <div><span>对照因子</span><strong>{preparation.baseline_factor_ids?.length ?? 0} 个已选</strong>
          <Button className="v2-baseline-choose" size="small" disabled={busy} onClick={() => openEditor('baseline')}>选择对照因子</Button></div>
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
    {demoActions ? <div className="v2-proposal-actions">{demoActions}</div> : <><label className="v2-feedback">审批反馈<Input placeholder="例如：保留公式，仅改变验证窗口" maxLength={2000}
      value={feedback} onChange={e => setFeedback(e.target.value)} /></label>
    {error && <p role="alert" className="v2-error">{error}</p>}
    {editor === 'baseline' && settings && <BaselinePicker value={settings} onChange={setSettings} disabled={busy} />}
    {editor === 'settings' && (preparation && settings ?
      <fieldset disabled={busy}><PreparationSettingsForm value={settings} onChange={setSettings} /></fieldset> :
      hypothesis ? <div className="lab-proposal-fields"><label>检验假设<Input.TextArea value={hypothesisRequest}
        maxLength={4000} rows={3} onChange={e => setHypothesisRequest(e.target.value)} /></label>
        <label>实验设置偏好<Input.TextArea value={settingsRequest} maxLength={4000} rows={2}
          onChange={e => setSettingsRequest(e.target.value)} /></label></div> :
      diagnostic ? <label className="lab-policy-field">诊断方法<select value={diagnosticMethod} onChange={e => setDiagnosticMethod(e.target.value)}>
        <option value="fit_gap">训练与验证损失差距</option><option value="validation_stability">验证窗稳定性</option></select></label> :
      reflection ? <label className="lab-policy-field">反思方式<select value={reflectionMode} onChange={e => setReflectionMode(e.target.value)}>
        <option value="">由研究助手判断</option><option value="assessment_only">仅评议现有证据</option>
        <option value="propose_followup">提出后续研究方案</option></select></label> :
      measurement ? <MeasurementSettings value={measurementParameters} onChange={setMeasurementParameters} disabled={busy} /> :
      <label>编辑参数<Input.TextArea value={parameters} rows={10} onChange={e => setParameters(e.target.value)} /></label>)}
    <div className="v2-proposal-actions">
      {editor ? <><Button type="primary" disabled={busy} onClick={edit}>{editor === 'baseline' ? '保存对照因子' : '保存新版本'}</Button>
        <Button disabled={busy} onClick={() => {setEditor(null); setError('');}}>取消编辑</Button></> :
        <><Button type="primary" disabled={busy} onClick={() => mutate(() => researchApi.decide(sessionId, proposal, 'approve', feedback, apiKey))}>批准执行</Button>
          {(!proposal.capability_id.startsWith('stage.') || ['stage.hypothesis', 'stage.preparation', 'stage.diagnostic', 'stage.measurement', 'stage.reflection'].includes(proposal.capability_id)) &&
            <Button disabled={busy} onClick={() => openEditor('settings')}>{preparation ? '编辑实验设置' : '编辑'}</Button>}
          <Button disabled={busy} onClick={() => mutate(() => researchApi.decide(sessionId, proposal, 'reject', feedback, apiKey))}>拒绝</Button></>}
    </div></>}
  </article>;
}

function ApprovalHistory({state, readOnly}: {state: ResearchState; readOnly: boolean}) {
  const items = [...(state.proposal_history ?? []), ...state.proposals.filter(proposal => readOnly || proposal.status !== 'pending')];
  items.sort((a, b) => (a.created_at ?? '').localeCompare(b.created_at ?? '') || a.version - b.version);
  return <section className="v2-approval-history" aria-label="审批历史">
    {!items.length && <p className="v2-empty">暂无审批记录。</p>}
    {items.map(proposal => {
      const record = state.approvals.find(item => item.proposal_id === proposal.id && item.version === proposal.version);
      const status = proposal.status === 'revised' ? '已修订' : statuses[proposal.status] ?? proposal.status;
      return <details className="v2-disclosure" key={`${proposal.id}:${proposal.version}`}>
        <summary><strong>{proposal.title}</strong><span>{record?.source === 'demo' ? '演示批准' : record?.source === 'auto' ? '自动批准' : status} · 版本 {proposal.version}</span></summary>
        <div><p>{proposal.research_question}</p><p>{proposal.rationale}</p>
          {record?.feedback && <p>{record.feedback}</p>}
          {proposal.review_reason && <p>{proposal.review_reason}</p>}
          <DataView value={proposal.preflight.stage_input ?? proposal.parameters} />
        </div>
      </details>;
    })}
  </section>;
}

function ResearchPolicyDialog({session, trialMode, close, saved}: {session: ResearchSession; trialMode?: boolean; close: () => void; saved: () => Promise<void>}) {
  const [mode, setMode] = useState<ApprovalMode>(session.approval_mode ?? 'manual');
  const [maximum, setMaximum] = useState(session.maximum_iterations?.toString() ?? (mode === 'manual' ? '3' : ''));
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const limit = mode === 'auto' && maximum !== '' ? Number(maximum) : undefined;
  const ceiling = trialMode ? 5 : 100;
  const valid = limit === undefined || (Number.isInteger(limit) && limit >= 1 && limit <= ceiling);
  async function save() {
    if (!valid || saving) return;
    setSaving(true);
    try {
      await researchApi.updatePolicy(session.id, mode, limit);
      await saved();
      close();
    } catch (err) {
      setError(showError(err));
      setSaving(false);
    }
  }
  return <Modal open title="实验审批策略" onCancel={close} closable={!saving} mask={{closable: !saving}} keyboard={!saving}
    okText="保存策略" cancelText="取消" okButtonProps={{disabled: !valid}} cancelButtonProps={{disabled: saving}}
    confirmLoading={saving} onOk={() => void save()} centered getContainer={false}>
    <div className="lab-policy-form">
      <Radio.Group aria-label="审批方式" value={mode} onChange={e => setMode(e.target.value)}>
        <Radio value="auto">自主执行</Radio><Radio value="manual">逐项审批</Radio>
      </Radio.Group>
      <p>{mode === 'auto' ? '助手按预检和证据选择下一项实验。遇到需要你判断的提案时暂停。' :
        '新提案将在执行前停下，你可以审阅输入、修改设置并决定是否批准。'}</p>
      {mode === 'auto' && <label className="lab-policy-field">最大研究轮次
        <Input type="number" min={1} max={ceiling} step={1} placeholder={trialMode ? '留空使用试用版上限 5 轮' : '留空表示不设固定上限'} value={maximum}
          onChange={e => setMaximum(e.target.value)} /></label>}
      <p className="v2-muted">策略从下一份新提案生效。现有待审提案仍可在实验页面处理。</p>
      {error && <p role="alert" className="v2-error">{error}</p>}
    </div>
  </Modal>;
}

function Workspace({id, apiKey, canResearch, refreshHistory, draft, setDraft, seenProposals, onDemo, demoSource, exitDemo, showDemo, onDeleted, onOpenExample, trialMode}: {
  trialMode?: boolean; id: string; refreshHistory: () => void; draft: string; setDraft: (next: string, sentText?: string) => void;
  seenProposals: Set<string>;
  onDemo: (restartOf?: string) => void;
  onOpenExample: (example: ResearchExampleId, restartOf?: string) => Promise<void>;
  onDeleted: (id: string) => void;
  demoSource?: string | null; exitDemo: (source: string | null) => void; showDemo: (demo: WorkflowDemo) => void;
} & ResearchAccess) {
  const [state, setState] = useState<ResearchState | null>(null);
  const [error, setError] = useState('');
  const [connectionError, setConnectionError] = useState('');
  const [busy, setBusy] = useState(false);
  const replaying = useRef(false);
  const [pendingMessage, setPendingMessage] = useState<ResearchState['messages'][number] | null>(null);
  const [optionsOpen, setOptionsOpen] = useState(false);
  const [mobilePane, setMobilePane] = useState<'workflow' | 'agent'>('workflow');
  const [policyOpen, setPolicyOpen] = useState(false);
  const [approvalView, setApprovalView] = useState<'pending' | 'history' | null>(null);
  const lastApprovalView = useRef<'pending' | 'history'>('pending');
  const textarea = useRef<GetRef<typeof Input.TextArea>>(null);
  const optionsTrigger = useRef<GetRef<typeof Button>>(null);
  const refreshRef = useRef<() => Promise<void>>(async () => {});
  const conversationPanel = useRef<HTMLDivElement>(null);
  const followConversation = useRef(true);
  const focusAfterApproval = useRef(false);
  const composing = useRef(false);
  useEffect(() => {
    if (approvalView) lastApprovalView.current = approvalView;
  }, [approvalView]);
  useEffect(() => {
    let live = true;
    let reading: Promise<void> | undefined;
    let nextRead: Promise<void> | undefined;
    let stream: EventSource | undefined;
    function onSessionDeleted() {
      if (!live) return;
      live = false;
      stream?.close();
      onDeleted(id);
    }
    async function readSnapshot() {
      try {
        const next = await researchApi.snapshot(id);
        if (!live) return;
        if (demoSource !== undefined && (next.session.workflow_demo?.session_id !== id ||
            next.session.workflow_demo.source_id !== demoSource)) throw new Error('演示记录与当前研究不匹配。');
        setConnectionError('');
        setState(current => !current || next.cursor >= current.cursor ? next : current);
        if (!stream && typeof EventSource !== 'undefined') {
          stream = researchApi.stream(id, next.cursor);
          stream.onmessage = () => { void refresh(); };
          stream.addEventListener?.('session.deleted', onSessionDeleted);
          stream.onerror = () => { if (live) void refresh(); };
        }
      } catch (err) {
        if (err instanceof ResearchHttpError && err.status === 404) onSessionDeleted();
        else if (live) setConnectionError(showError(err));
      }
    }
    function refresh(): Promise<void> {
      if (!live) return Promise.resolve();
      if (!reading) {
        reading = readSnapshot().finally(() => { reading = undefined; });
        return reading;
      }
      nextRead ??= reading.then(() => {
        nextRead = undefined;
        return refresh();
      });
      return nextRead;
    }
    refreshRef.current = refresh;
    void refresh();
    const timer = window.setInterval(refreshRef.current, 8000);
    return () => { live = false; stream?.close(); window.clearInterval(timer); };
  }, [id, demoSource, onDeleted]);

  async function mutate(action: () => Promise<unknown>) {
    if (busy || demoSource !== undefined || state?.session.workflow_demo) return;
    setBusy(true);
    setError('');
    try {
      await action();
      await refreshRef.current();
    } catch (err) {
      setError(showError(err));
      void refreshRef.current();
    } finally {
      setBusy(false);
    }
  }
  const session = state?.session;
  const demo = session?.workflow_demo;
  useEffect(() => {
    if (demo && !demo.example_id && demoSource === undefined) showDemo(demo);
  }, [demo, demoSource, showDemo]);
  const playback = useDemoPlayback(id, demo, connectionError, refreshRef);
  const archived = session?.status === 'archived';
  const automatic = session?.approval_mode === 'auto';
  const pendingQuestion = pendingMessage && !state?.messages.some(item => item.role === 'user' && item.turn_id === pendingMessage.id)
    ? pendingMessage : null;
  const thinking = !demo && !archived && (!!pendingQuestion || !!session?.active_turn || state?.nodes.some(node =>
    node.status === 'running' && ['stage.hypothesis', 'stage.report', 'stage.reflection'].includes(node.capability_id)));
  useEffect(() => {
    const panel = conversationPanel.current;
    if (panel && followConversation.current) panel.scrollTop = panel.scrollHeight;
  }, [state?.messages.length, pendingMessage?.id, thinking, mobilePane]);
  useEffect(() => {
    if (!state) return;
    const pending = state.proposals.filter(item => item.status === 'pending');
    if (archived || !pending.length) {
      setApprovalView(current => current === 'pending' ? null : current);
    } else if (!policyOpen && (!demo?.example_id || !playback.playing)) {
      const unseen = pending.map(item => JSON.stringify([id, item.id, item.version]))
        .filter(key => !seenProposals.has(key));
      if (unseen.length) {
        unseen.forEach(key => seenProposals.add(key));
        setOptionsOpen(false);
        setApprovalView(current => demo?.example_id && current === 'history' ? current : 'pending');
      }
    }
  }, [state, id, archived, seenProposals, demo?.example_id, playback.playing, policyOpen]);
  useEffect(() => {
    if (session && (!session.workflow_demo || (session.workflow_demo.example_id && session.workflow_demo.finished))) refreshHistory();
  }, [session?.id, session?.title, session?.status, session?.updated_at, refreshHistory]);
  if (!state || !session) return <main className="route-status">{connectionError ? <p role="alert">{connectionError}</p> : <p>读取研究工作区…</p>}
    {demoSource !== undefined && <Button type="text" onClick={() => exitDemo(demoSource)}>退出演示</Button>}</main>;
  const proposals = state.proposals.filter(item => item.status === 'pending');
  const title = sessionTitle(session);
  const dialogView = approvalView ?? lastApprovalView.current;
  const hasPending = !archived && proposals.length > 0;
  const currentIteration = Math.max(0, ...state.nodes.map(node => node.iteration ?? 0),
    ...proposals.map(proposal => typeof proposal.preflight.iteration === 'number' ? proposal.preflight.iteration : 0));
  const archiveDisabled = busy || !!session.active_turn || state.executions.some(item => ['queued', 'running'].includes(item.status));
  const sessionInfo = [marketName(session.market), statuses[session.status], automatic ? '自动审批' : '人工审批',
    automatic && session.maximum_iterations && `已开始 ${currentIteration} / ${session.maximum_iterations} 轮`].filter(Boolean).join(' · ');
  const latestExecution = state.executions.at(-1);
  const historicalFailure = latestExecution?.status === 'failed' && !latestExecution.stage_notice ? latestExecution : null;
  const stageNotices = new Map(state.executions.filter(item => item.stage_notice && item.status === 'failed')
    .map(item => [item.id, item]));
  const messages = pendingQuestion ? [...state.messages, pendingQuestion] : state.messages;
  const retryableTurn = state.retryable_event_turn_id;
  const lastUserMessage = state.messages.filter(item => item.role === 'user').at(-1);
  function send(event: FormEvent) {
    event.preventDefault();
    if (demo || !canResearch || !draft.trim() || busy || session?.active_turn) return;
    followConversation.current = true;
    const turnId = crypto.randomUUID?.() ?? `turn-${Date.now()}-${Math.random()}`;
    setPendingMessage({id: turnId, role: 'user', content: draft, created_at: new Date().toISOString()});
    void mutate(async () => {
      await researchApi.message(id, draft, apiKey, turnId);
      setDraft('', draft);
    }).finally(() => setPendingMessage(null));
  }
  function openConversation() {
    setMobilePane('agent');
    if (approvalView) {
      focusAfterApproval.current = true;
      setApprovalView(null);
    } else {
      window.requestAnimationFrame(() => textarea.current?.focus({preventScroll: true}));
    }
  }
  function analyze(artifactId: string, type: string) {
    setDraft(`${draft ? draft + '\n' : ''}请参考产物 ${artifactId}（${type}），`);
    openConversation();
  }
  function draftRecovery(text: string) {
    const next = draft.includes(text) ? draft : [draft, text].filter(Boolean).join('\n\n');
    if (next.length > 4000) setError('当前草稿和修订建议合在一起超过 4000 字。请先缩短草稿，再起草修订方案。');
    else { setError(''); setDraft(next); }
    openConversation();
  }
  const offerRecovery = archived || demo ? undefined : draftRecovery;
  async function replayDemo() {
    if (!demo || replaying.current) return;
    if (!demo.example_id) { onDemo(demo.session_id); return; }
    replaying.current = true;
    setBusy(true);
    setError('');
    try { await onOpenExample(demo.example_id, demo.session_id); }
    catch (err) { setError(showError(err)); }
    finally { replaying.current = false; setBusy(false); }
  }
  return <main className="v2-workspace" data-workflow-demo={demo ? 'true' : undefined}>
    <div className="v2-workspace-head">
      <div className="v2-workspace-title">
        <div className="lab-session-meta"><ExperimentOutlined aria-hidden="true" /><span>{marketName(session.market)}实验</span>
          <span className="lab-meta-divider" /><span>{demo ? (demo.example_id ? '教学模拟数据' : '模拟研究') : archived ? '已归档' :
            state.agent_error ? '需要处理' : hasPending ? '等待审批' :
            session.active_turn || state.executions.some(item => ['running', 'queued'].includes(item.status)) ? '运行中' :
              session.conclusion ? '已收尾' : latestExecution?.status === 'failed' ? '需要处理' : '等待下一步'}</span></div>
        <h1 title={title}>{demo?.example_id ? title.replace(/^模拟示例\s*·\s*/, '') : title}</h1></div>
      <div className="v2-workspace-controls">
        {!demo && !archived && <Button size="small" icon={<SlidersOutlined aria-hidden="true" />} aria-label="实验审批策略"
          onClick={() => setPolicyOpen(true)}>{automatic ? '自主执行' : '逐项审批'}</Button>}
        {demo ? <Button size="small" onClick={() => exitDemo(demo.source_id)}>退出演示</Button> :
          <Button size="small" className="demo-entry" icon={<PlayCircleOutlined aria-hidden="true" />} onClick={() => onDemo()}>运行演示</Button>}
        {hasPending && <Button size="small" type="primary" className="v2-approval-trigger" icon={<AuditOutlined aria-hidden="true" />}
          aria-haspopup="dialog" aria-label={`待审批 ${proposals.length}`} onClick={() => {
            if (demo?.example_id) playback.pause(true);
            setApprovalView('pending');
          }}>
          待审批 <span className="v2-approval-count">{proposals.length}</span>
        </Button>}
        <Dropdown trigger={['click']} placement="bottomRight" autoFocus open={optionsOpen} onOpenChange={setOptionsOpen}
          classNames={{root: 'v2-options-popup'}} menu={{
            'aria-label': '研究选项',
            items: [{type: 'group', key: 'session', label: <>
              <span className="v2-options-title">{title}</span>
              <span className="v2-options-meta">{sessionInfo}</span>
            </>, children: [
              {key: 'history', label: '审批历史', icon: <AuditOutlined aria-hidden="true" />},
              ...(demo ? [] : [{key: 'archive', label: archived ? '恢复研究' : '归档研究', disabled: archiveDisabled,
                icon: archived ? <FolderOpenOutlined aria-hidden="true" /> : <InboxOutlined aria-hidden="true" />}]),
            ]}],
            onClick: ({key}) => {
              setOptionsOpen(false);
              if (key === 'history') { if (demo) playback.pause(true); setApprovalView('history'); }
              if (key === 'archive' && !archiveDisabled) void mutate(() => researchApi.status(id, archived ? 'active' : 'archived'));
            },
          }}>
          <Button ref={optionsTrigger} type="text" shape="circle" className="v2-workspace-more" icon={<EllipsisOutlined aria-hidden="true" />}
            aria-label="研究选项" aria-haspopup="menu" aria-expanded={optionsOpen}
            onKeyDown={event => { if (event.key === 'ArrowDown') { event.preventDefault(); setOptionsOpen(true); } }} />
        </Dropdown>
      </div>
    </div>
    {demo && <DemoControls demo={demo} playback={playback} onReplay={() => void replayDemo()} />}
    {!approvalView && (error || connectionError) && <p className="v2-error" role="alert">{error || connectionError}</p>}
    {state.agent_error && <div className="v2-error" role="alert">研究规划已暂停 · {state.agent_error.message}</div>}
    <dl className="lab-session-facts" aria-label="实验概况">
      <div><dt><HistoryOutlined aria-hidden="true" />研究轮次</dt><dd>{currentIteration || '—'}{automatic && <small>{session.maximum_iterations ? ` / ${session.maximum_iterations}` : ' · 无固定上限'}</small>}</dd></div>
      <div><dt><ApartmentOutlined aria-hidden="true" />已执行节点</dt><dd>{state.nodes.length}</dd></div>
      <div><dt><ProfileOutlined aria-hidden="true" />已提交产物</dt><dd>{state.artifacts.length}</dd></div>
      <div><dt><FileDoneOutlined aria-hidden="true" />已记录证据</dt><dd>{state.evidence.length}</dd></div>
    </dl>
    <div className="v2-mobile-switch" role="group" aria-label="工作区视图">
      <Button type="text" aria-pressed={mobilePane === 'workflow'} onClick={() => setMobilePane('workflow')}>研究详情</Button>
      <Button type="text" aria-pressed={mobilePane === 'agent'} onClick={() => setMobilePane('agent')}>研究助手</Button>
    </div>
    <div className="v2-workspace-grid" data-mobile-pane={mobilePane}>
      <ResearchCanvas state={state} onAnalyze={archived || demo ? undefined : analyze} mutate={mutate} busy={busy}
        onDraftRecovery={offerRecovery} onReview={() => { if (demo) playback.pause(true); setApprovalView('pending'); }}
        onSelectStep={() => { setMobilePane('workflow'); if (demo && !demo.finished) playback.pause(true); }} />
      <section className="v2-agent" aria-label="Deep Agent">
        <div className="lab-assistant-heading"><span><FundProjectionScreenOutlined aria-hidden="true" /> 研究助手</span>
          <small>{demo ? '模拟记录' : automatic ? '自主执行' : '逐项审批'}</small></div>
        <div className="v2-agent-body" ref={conversationPanel}
          onScroll={event => {
            const {scrollTop, scrollHeight, clientHeight} = event.currentTarget;
            followConversation.current = scrollHeight - scrollTop - clientHeight < 64;
          }}>
          <div className="v2-dialogue" role="log" aria-label="研究对话记录" aria-live="polite">
            {messages.length === 0 && !thinking && <p className="v2-chat-empty">{archived ? '暂无研究消息。' : '可在此补充约束、追问指标或提出下一项检验。'}</p>}
            {messages.map(item => {
              const failure = item.role === 'assistant' && item.turn_id ? stageNotices.get(item.turn_id) : undefined;
              return <article key={item.role === 'user' ? item.turn_id ?? item.id : item.id} className={`v2-message ${item.role}`}
              aria-label={item.role === 'user' ? '你的消息' : '助手回复'} title={new Date(item.created_at).toLocaleString('zh-CN')}>
              {item.role === 'user' ? <><p className="v2-message-text">{item.content}</p>
                <span className="v2-message-author" aria-hidden="true">你</span></> : failure ?
                <RecoveryNotice compact guidance={recoveryFor(state, failure)} error={failure.error}
                  onDraft={failure.id === latestExecution?.id ? offerRecovery : undefined} /> : <div className="v2-message-markdown">
                <Suspense fallback={<p>{item.content}</p>}><ChatMarkdown content={item.content} /></Suspense>
              </div>}
              <time className="v2-chat-sr-only" dateTime={item.created_at}>
                {new Date(item.created_at).toLocaleTimeString('zh-CN', {hour: '2-digit', minute: '2-digit'})}
              </time>
            </article>; })}
            {thinking && <div className="v2-turn-thinking" role="status" aria-atomic="true">
              <LoadingOutlined aria-hidden="true" spin /><span>正在思考…</span>
            </div>}
          </div>
          {historicalFailure && <RecoveryNotice compact guidance={recoveryFor(state, historicalFailure)}
            error={historicalFailure.error} onDraft={offerRecovery} />}
          {state.agent_error && <div className="lab-agent-recovery">
            {!archived && canResearch && state.agent_error.code === 'MODEL_AUTH_FAILED' &&
              <p>请在侧边栏检查或更新 API Key。</p>}
            {!archived && canResearch && !session.active_turn && retryableTurn && <Button disabled={busy}
              onClick={() => void mutate(() => researchApi.retryTurn(id, retryableTurn, apiKey))}>从断点继续</Button>}
            {!retryableTurn && !archived && canResearch && !session.active_turn && !draft && state.agent_error.retryable && lastUserMessage &&
              <Button onClick={() => { setDraft(lastUserMessage.content); textarea.current?.focus(); }}>填入上次消息</Button>}</div>}
        </div>
        {!demo && !archived && !canResearch && !session.active_turn && <div className="v2-compose">
          <p className="v2-muted">请先在侧边栏设置 API Key，再发送研究消息。</p>
        </div>}
        {!demo && !archived && (canResearch || !!session.active_turn || !!draft) && <form className="v2-compose" onSubmit={send}>
          <div className="v2-compose-bar">
            <label className="v2-message-author" htmlFor="research-message">你</label>
            <Input.TextArea aria-label="研究消息" aria-describedby="research-message-help" id="research-message"
              ref={textarea} value={draft} maxLength={4000} rows={1} autoSize={{minRows: 1, maxRows: 5}} variant="borderless"
              enterKeyHint="send" placeholder={session.brief ? '询问指标，或补充实验约束…' : '输入研究假设…'}
              onChange={e => setDraft(e.target.value)} onCompositionStart={() => { composing.current = true; }}
              onCompositionEnd={() => { composing.current = false; }}
              onKeyDown={event => {
                if (event.key !== 'Enter' || event.shiftKey || composing.current || event.nativeEvent.isComposing ||
                    event.nativeEvent.keyCode === 229) return;
                event.preventDefault();
                if (!event.repeat) event.currentTarget.form?.requestSubmit();
              }} />
            <span className="v2-compose-count" aria-hidden="true">{draft.length}/4000</span>
            {session.active_turn ? <Button type="primary" shape="circle" aria-label="停止规划" title="停止规划"
              htmlType="button" icon={<BorderOutlined aria-hidden="true" />} disabled={busy}
              onClick={() => void mutate(() => researchApi.cancelTurn(id, session.active_turn!))} /> :
              <Button type="primary" shape="circle" htmlType="submit" aria-label="发送" title="发送"
                icon={<ArrowUpOutlined aria-hidden="true" />} disabled={!canResearch || busy || !draft.trim()} />}
          </div>
          <span className="v2-chat-sr-only" id="research-message-help">最多 4000 字。按 Enter 发送，Shift 加 Enter 换行。</span>
        </form>}
      </section>
    </div>
    {policyOpen && <ResearchPolicyDialog session={session} trialMode={trialMode} close={() => setPolicyOpen(false)} saved={() => refreshRef.current()} />}
    <Modal open={approvalView !== null} title={dialogView === 'pending' ? '提案审批' : '审批历史'}
      className="v2-approval-modal" getContainer={false} centered width={720} footer={null}
      onCancel={() => setApprovalView(null)} afterClose={() => {
        if (approvalView) return;
        if (focusAfterApproval.current) {
          focusAfterApproval.current = false;
          textarea.current?.focus({preventScroll: true});
        } else if (lastApprovalView.current === 'history') {
          optionsTrigger.current?.focus({preventScroll: true});
        }
      }}>
      <div className="v2-approval-content" style={dialogView === 'history' ? {display: 'none'} : undefined}>
        {approvalView === 'pending' && (error || connectionError) && <p className="v2-error" role="alert">{error || connectionError}</p>}
        {!archived && proposals.map(proposal => <ApprovalCard key={proposal.id + ':' + proposal.version} sessionId={id}
          proposal={proposal} apiKey={apiKey} busy={busy} mutate={mutate} onDiscuss={openConversation}
          demoActions={demo && <>
            <p className="v2-demo-approval-note">{playback.playing ? '演示会自动批准这一步，你也可以现在批准或暂停。' : '演示已暂停。批准这一步后，将显示模拟执行过程。'}</p>
            <div className="v2-demo-approval-buttons">
              <Button type="primary" disabled={playback.advancing} onClick={() => void playback.advance()}>批准并运行（演示）</Button>
              <Button onClick={() => playback.pause(playback.playing)}>{playback.playing ? '暂停演示' : '继续演示'}</Button>
            </div>
            {playback.error && <p role="alert">{playback.error}</p>}
          </>} />)}
      </div>
      {dialogView === 'history' && <div className="v2-approval-content">
        {approvalView === 'history' && connectionError && <p className="v2-error" role="alert">{connectionError}</p>}
        <ApprovalHistory state={state} readOnly={archived} />
      </div>}
    </Modal>
  </main>;
}

export default function ResearchWorkbench() {
  const [hash, setHash] = useHash();
  const [key, setKey] = useState('');
  const [modelAccess, setModelAccess] = useState<Awaited<ReturnType<typeof researchApi.modelAccess>>>({server_key_configured: false});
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
    researchApi.modelAccess().then(access => { if (live) setModelAccess(access); })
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
  const access: ResearchAccess = {apiKey: key, canResearch: !!key.trim() || modelAccess.server_key_configured === true};
  const [baseHash, search] = hash.split('?', 2);
  const inSession = baseHash.startsWith('#research/');
  const sourceId = inSession ? baseHash.slice(10) : null;
  const query = new URLSearchParams(search);
  const demoRoute = inSession || baseHash === '#demo' ? query.get('demo') : null;
  const demoEntry = demoRoute === 'start' || (baseHash === '#demo' && !demoRoute);
  const demoId = demoEntry ? null : demoRoute;
  const home = baseHash !== '#demo' && !inSession && hash !== '#factors' && hash !== '#features';
  function openDemo(restartOf?: string) {
    const target = restartOf ? `${inSession ? baseHash : '#demo'}?demo=start&restart=${encodeURIComponent(restartOf)}` :
      inSession ? `${baseHash}?demo=start` : '#demo';
    if (restartOf) window.history.replaceState(window.history.state, '', target);
    else window.history.pushState({fromDemoButton: true}, '', target);
    setHash(target);
  }
  const showDemo = useCallback((demo: WorkflowDemo) => {
    const base = demo.source_id ? `#research/${demo.source_id}` : '#demo';
    const target = `${base}?demo=${encodeURIComponent(demo.session_id)}`;
    window.history.replaceState(window.history.state, '', target);
    setHash(target);
  }, [setHash]);
  function exitDemo(source: string | null) {
    if (window.history.state?.fromDemoButton) window.history.back();
    else {
      const target = source ? `#research/${source}` : '#';
      window.history.replaceState(null, '', target);
      setHash(target);
    }
  }
  const history = useSessionHistory(home);
  const sessionId = demoId ?? sourceId ?? '';
  const [messagesInProgress, setMessagesInProgress] = useState<Record<string, string>>({});
  const seenProposals = useRef(new Set<string>());
  function updateMessage(text: string, sentText?: string) {
    setMessagesInProgress(current => {
      const previous = current[sessionId] || '';
      if (previous === text || (sentText !== undefined && previous !== sentText)) return current;
      const updated = {...current};
      if (text) updated[sessionId] = text;
      else delete updated[sessionId];
      return updated;
    });
  }
  const [draftId, resetDraft] = useReducer((version: number) => version + 1, 0);
  const content = useRef<HTMLDivElement>(null);
  const focusNewResearch = useRef(false);
  function focusComposer() {
    content.current?.querySelector<HTMLTextAreaElement>('#initial-hypothesis')?.focus();
  }
  useEffect(() => {
    if (content.current) content.current.scrollTop = 0;
    if (home && focusNewResearch.current) {
      focusNewResearch.current = false;
      focusComposer();
    }
  }, [hash, home]);

  function newResearch() {
    if (home) focusComposer();
    else {
      focusNewResearch.current = true;
      goTo('#');
    }
  }
  const forgetResearch = useCallback((id: string) => {
    history.remove(id);
    setMessagesInProgress(current => {
      if (!(id in current)) return current;
      const remaining = {...current};
      delete remaining[id];
      return remaining;
    });
    // The user may have switched research while the deletion was in flight.
    const [route, queryString] = window.location.hash.split('?', 2);
    if (route === `#research/${id}` || new URLSearchParams(queryString).get('demo') === id) {
      focusNewResearch.current = true;
      window.history.replaceState(null, '', '#');
      setHash('#');
    }
  }, [history.remove, setHash]);
  async function deleteResearch(id: string) {
    await researchApi.deleteSession(id);
    forgetResearch(id);
  }
  function created(session: ResearchSession) {
    resetDraft();
    history.refresh();
    if ((window.location.hash || '#') === (hash || '#')) goTo(`#research/${session.id}`);
  }
  async function openExample(example: ResearchExampleId, restartOf?: string) {
    const origin = window.location.hash;
    const session = await researchApi.openExample(example, restartOf);
    history.refresh();
    if (window.location.hash === origin) goTo(`#research/${session.id}`);
  }
  function logout() {
    save('');
    void fetch('/api/session', {method: 'DELETE'}).then(() => window.location.assign('/'));
  }

  return <ConfigProvider locale={zhCN} theme={workbenchTheme} modal={{classNames: {footer: 'workbench-dialog-actions'}}} button={{autoInsertSpace: false}}>
    <div className="v2 research-shell">
      <ResearchSidebar hash={baseHash === '#demo' ? '#' : baseHash} sessions={history.sessions} loading={history.loading} error={history.error}
        onRetry={history.refresh} onDelete={deleteResearch} onConfigure={() => setKeyDialog(true)} onNew={newResearch} owner={owner} onLogout={logout} />
      <div className="shell-main" ref={content}>
        <div className="new-research-route" hidden={!home}>
          <NewResearch key={draftId} {...access} owner={owner} trialMode={modelAccess.trial_mode} computeSlots={modelAccess.compute_slots}
            sessions={history.sessions} loading={history.loading} historyError={history.error} onRefresh={history.refresh}
            onCreated={created} onDemo={() => openDemo()} />
        </div>
        <Suspense fallback={<p className="route-status">正在加载…</p>}>
          {demoEntry ? <DemoEntrance sourceId={sourceId} restartOf={query.get('restart') || undefined} onReady={showDemo} onExit={() => exitDemo(sourceId)} /> :
            sessionId ? <Workspace key={sessionId} id={sessionId} {...access} trialMode={modelAccess.trial_mode} refreshHistory={history.refresh} seenProposals={seenProposals.current}
            onDemo={openDemo} onOpenExample={openExample} demoSource={demoId ? sourceId : undefined} exitDemo={exitDemo} showDemo={showDemo} onDeleted={forgetResearch}
            draft={messagesInProgress[sessionId] ?? ''} setDraft={updateMessage} /> :
            hash === '#factors' ? <FactorSandbox /> : hash === '#features' ? <AvailableFeatures /> : null}
        </Suspense>
      </div>
      <ApiKeyDialog open={keyDialog} value={key} onSave={save} onClear={() => save('')} onClose={() => setKeyDialog(false)} />
    </div>
  </ConfigProvider>;
}
