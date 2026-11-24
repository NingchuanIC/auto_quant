import {lazy, Suspense, useCallback, useEffect, useReducer, useRef, useState, type CSSProperties, type FormEvent, type PointerEvent as ReactPointerEvent} from 'react';
import {Button, ConfigProvider, Dropdown, Input, Modal, Radio, type GetRef} from 'antd';
import zhCN from 'antd/locale/zh_CN';
import {ArrowUpOutlined, AuditOutlined, BorderOutlined, EllipsisOutlined, FolderOpenOutlined, FundProjectionScreenOutlined, SlidersOutlined, InboxOutlined, LoadingOutlined, PlayCircleOutlined} from '@ant-design/icons';
import NewResearch from './NewResearch';
import ResearchSidebar from './ResearchSidebar';
import {workbenchTheme} from './theme';
import type {ApprovalMode, AssetType} from './api';
import {ApiKeyDialog} from './ApiKeyDialog';
import {ApprovalCard} from './stages/ApprovalCard';
import {stageUI} from './stages/registry';
const StageCatalog = lazy(() => import('./stages/StageCatalog'));
import {DataView} from './DataView';
import {ResearchCanvas, statuses} from './ResearchCanvas';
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

function ApprovalHistory({state, readOnly}: {state: ResearchState; readOnly: boolean}) {
  const items = [...(state.proposal_history ?? []), ...state.proposals.filter(proposal => readOnly || proposal.status !== 'pending')];
  items.sort((a, b) => (a.created_at ?? '').localeCompare(b.created_at ?? '') || a.version - b.version);
  return <section className="v2-approval-history" aria-label="审批历史">
    {!items.length && <p className="v2-empty">暂无审批记录。</p>}
    {items.map(proposal => {
      const record = state.approvals.find(item => item.proposal_id === proposal.id && item.version === proposal.version);
      const status = proposal.status === 'revised' ? '已修订' : statuses[proposal.status] ?? proposal.status;
      return <details className="v2-disclosure" key={`${proposal.id}:${proposal.version}`}>
        <summary><strong>{proposal.title}</strong><span>{record?.source === 'demo' ? '演示批准' :
          record?.source === 'walk_forward_closeout' ? '随滚动检测批准' :
          record?.source === 'auto' ? '自动批准' : status} · 版本 {proposal.version}</span></summary>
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
  const [agentRatio, setAgentRatio] = useState(() => {
    try {
      const saved = Number(localStorage.getItem('autoquant-agent-ratio'));
      return Number.isFinite(saved) && saved >= 18 && saved <= 55 ? saved : 28;
    } catch {
      return 28;
    }
  });
  const [resizingPane, setResizingPane] = useState(false);
  const gridRef = useRef<HTMLDivElement>(null);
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
  const stopped = session?.status === 'stopped';
  const readOnly = archived || stopped;
  const automatic = session?.approval_mode === 'auto';
  const pendingQuestion = pendingMessage && !state?.messages.some(item => item.role === 'user' && item.turn_id === pendingMessage.id)
    ? pendingMessage : null;
  const thinking = !demo && !readOnly && (!!pendingQuestion || !!session?.active_turn || state?.nodes.some(node =>
    node.status === 'running' && stageUI[node.capability_id.slice(6)]?.requires_model));
  useEffect(() => {
    const panel = conversationPanel.current;
    if (panel && followConversation.current) panel.scrollTop = panel.scrollHeight;
  }, [state?.messages.length, pendingMessage?.id, thinking, mobilePane]);
  useEffect(() => {
    if (!state) return;
    const pending = state.proposals.filter(item => item.status === 'pending');
    if (readOnly || !pending.length) {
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
  }, [state, id, readOnly, seenProposals, demo?.example_id, playback.playing, policyOpen]);
  useEffect(() => {
    if (session && (!session.workflow_demo || (session.workflow_demo.example_id && session.workflow_demo.finished))) refreshHistory();
  }, [session?.id, session?.title, session?.status, session?.updated_at, refreshHistory]);
  if (!state || !session) return <main className="route-status">{connectionError ? <p role="alert">{connectionError}</p> : <p>读取研究工作区…</p>}
    {demoSource !== undefined && <Button type="text" onClick={() => exitDemo(demoSource)}>退出演示</Button>}</main>;
  const proposals = state.proposals.filter(item => item.status === 'pending');
  const title = sessionTitle(session);
  const dialogView = approvalView ?? lastApprovalView.current;
  const hasPending = !readOnly && proposals.length > 0;
  const currentIteration = Math.max(0, ...state.nodes.map(node => node.iteration ?? 0),
    ...proposals.map(proposal => typeof proposal.preflight.iteration === 'number' ? proposal.preflight.iteration : 0));
  const archiveDisabled = busy || !!session.active_turn || state.executions.some(item => ['queued', 'running'].includes(item.status));
  const sessionInfo = [marketName(session.market), statuses[session.status], automatic ? '自动审批' : '人工审批',
    automatic && session.maximum_iterations && `已开始 ${currentIteration} / ${session.maximum_iterations} 轮`,
    `${state.nodes.length} 节点 · ${state.artifacts.length} 产物 · ${state.evidence.length} 证据`].filter(Boolean).join(' · ');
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
  const offerRecovery = readOnly || demo ? undefined : draftRecovery;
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
  function updateAgentRatio(next: number | ((prev: number) => number)) {
    setAgentRatio(prev => {
      const raw = typeof next === 'function' ? next(prev) : next;
      const clamped = Math.min(55, Math.max(18, Math.round(raw * 10) / 10));
      try { localStorage.setItem('autoquant-agent-ratio', String(clamped)); } catch { /* ignore storage restrictions */ }
      return clamped;
    });
  }
  function startAgentResize(event: ReactPointerEvent<HTMLDivElement>) {
    if (event.button !== 0) return;
    event.preventDefault();
    setResizingPane(true);
    const move = (next: PointerEvent) => {
      const box = gridRef.current?.getBoundingClientRect();
      if (!box || box.width <= 0) return;
      updateAgentRatio(((box.right - next.clientX) / box.width) * 100);
    };
    const stop = () => {
      setResizingPane(false);
      window.removeEventListener('pointermove', move);
      window.removeEventListener('pointerup', stop);
      window.removeEventListener('pointercancel', stop);
    };
    window.addEventListener('pointermove', move);
    window.addEventListener('pointerup', stop);
    window.addEventListener('pointercancel', stop);
  }
  return <main className="v2-workspace" data-workflow-demo={demo ? 'true' : undefined} data-resizing={resizingPane ? 'true' : undefined}>
    <div className="v2-workspace-head">
      <div className="v2-workspace-title">
        <h1 title={title}>{demo?.example_id ? title.replace(/^模拟示例\s*·\s*/, '') : title}</h1>
        <div className="lab-session-meta"><span>{marketName(session.market)}</span>
          <span className="lab-meta-divider" /><span>{demo ? (demo.example_id ? '教学模拟数据' : '模拟研究') : stopped ? '已结束' : archived ? '已归档' :
            state.agent_error ? '需要处理' : hasPending ? '等待审批' :
            session.active_turn || state.executions.some(item => ['running', 'queued'].includes(item.status)) ? '运行中' :
              session.conclusion ? '已收尾' : latestExecution?.status === 'failed' ? '需要处理' : '等待下一步'}</span>
          {currentIteration > 0 && <><span className="lab-meta-divider" /><span>第 {currentIteration}{automatic && session.maximum_iterations ? `/${session.maximum_iterations}` : ''} 轮</span></>}</div></div>
      <div className="v2-workspace-controls">
        {!demo && !readOnly && <Button size="small" icon={<SlidersOutlined aria-hidden="true" />} aria-label="实验审批策略"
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
              ...(demo || stopped ? [] : [{key: 'archive', label: archived ? '恢复研究' : '归档研究', disabled: archiveDisabled,
                icon: archived ? <FolderOpenOutlined aria-hidden="true" /> : <InboxOutlined aria-hidden="true" />}]),
            ]}],
            onClick: ({key}) => {
              setOptionsOpen(false);
              if (key === 'history') { if (demo) playback.pause(true); setApprovalView('history'); }
              if (key === 'archive' && !archiveDisabled && !stopped) void mutate(() => researchApi.status(id, archived ? 'active' : 'archived'));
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
    {stopped && <p role="status">研究已按过拟合停止规则结束。{session.stop_reason}</p>}
    {!stopped && state.agent_error && <div className="v2-error" role="alert">研究规划已暂停 · {state.agent_error.message}</div>}
    <div className="v2-mobile-switch" role="group" aria-label="工作区视图">
      <Button type="text" aria-pressed={mobilePane === 'workflow'} onClick={() => setMobilePane('workflow')}>研究详情</Button>
      <Button type="text" aria-pressed={mobilePane === 'agent'} onClick={() => setMobilePane('agent')}>研究助手</Button>
    </div>
    <div className="v2-workspace-grid" ref={gridRef} data-mobile-pane={mobilePane}
      style={{'--agent-pane-width': `${agentRatio}%`} as CSSProperties}>
      <ResearchCanvas state={state} onAnalyze={readOnly || demo ? undefined : analyze} mutate={mutate} busy={busy}
        onDraftRecovery={offerRecovery} onReview={() => { if (demo) playback.pause(true); setApprovalView('pending'); }}
        onSelectStep={() => { setMobilePane('workflow'); if (demo && !demo.finished) playback.pause(true); }} />
      <div className="v2-pane-resizer" role="separator" tabIndex={0} aria-orientation="vertical"
        aria-label="拖动调整研究助手栏宽度比例" aria-valuemin={18} aria-valuemax={55} aria-valuenow={Math.round(agentRatio)}
        title="左右拖动调整窗口比例（双击恢复默认）" onPointerDown={startAgentResize} onDoubleClick={() => updateAgentRatio(28)}
        onKeyDown={event => {
          if (event.key === 'ArrowLeft') { event.preventDefault(); updateAgentRatio(prev => prev + 2); }
          else if (event.key === 'ArrowRight') { event.preventDefault(); updateAgentRatio(prev => prev - 2); }
        }} />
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
          {stopped && <p role="status">研究已按过拟合停止规则结束。{session.stop_reason}</p>}
    {!stopped && state.agent_error && <div className="lab-agent-recovery">
            {!readOnly && canResearch && state.agent_error.code === 'MODEL_AUTH_FAILED' &&
              <p>请在侧边栏检查或更新 API Key。</p>}
            {!readOnly && canResearch && !session.active_turn && retryableTurn && <Button disabled={busy}
              onClick={() => void mutate(() => researchApi.retryTurn(id, retryableTurn, apiKey))}>从断点继续</Button>}
            {!retryableTurn && !readOnly && canResearch && !session.active_turn && !draft && state.agent_error.retryable && lastUserMessage &&
              <Button onClick={() => { setDraft(lastUserMessage.content); textarea.current?.focus(); }}>填入上次消息</Button>}</div>}
        </div>
        {!demo && !readOnly && !canResearch && !session.active_turn && <div className="v2-compose">
          <p className="v2-muted">请先在侧边栏设置 API Key，再发送研究消息。</p>
        </div>}
        {!demo && !readOnly && (canResearch || !!session.active_turn || !!draft) && <form className="v2-compose" onSubmit={send}>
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
        {!readOnly && proposals.map(proposal => <ApprovalCard key={proposal.id + ':' + proposal.version} sessionId={id}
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
        <ApprovalHistory state={state} readOnly={readOnly} />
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
  const home = baseHash !== '#demo' && !inSession && hash !== '#factors' && hash !== '#features' && hash !== '#stages';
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
            hash === '#stages' ? <StageCatalog /> : hash === '#factors' ? <FactorSandbox /> : hash === '#features' ? <AvailableFeatures /> : null}
        </Suspense>
      </div>
      <ApiKeyDialog open={keyDialog} value={key} onSave={save} onClear={() => save('')} onClose={() => setKeyDialog(false)} />
    </div>
  </ConfigProvider>;
}
