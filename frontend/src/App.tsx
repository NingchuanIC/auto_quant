import { Suspense, lazy, useEffect, useRef, useState } from 'react';
import { api, type ApprovalMode, type AssetType, type Decision, type Event, type PreparationSettings, type Run } from './api';
import { Experiment } from './Experiment';
import { Reflection } from './Reflection';
import { PreparationCards, PreparationSettingsForm, defaultSettings, futureDefaultSettings, pendingPreparation } from './Preparation';
import { AvailableFeatures } from './AvailableFeatures';
import { AssetSelector } from './AssetSelector';
import { FactorSandbox } from './FactorSandbox';
import { BaselinePicker } from './BaselinePicker';
import { SaveIterationFactors } from './SaveIterationFactors';
import { ChatWorkspace } from './ChatWorkspace';
import { ApiKeyDialog } from './ApiKeyDialog';

const FactorCards = lazy(() => import('./FactorCards').then(module => ({default: module.FactorCards})));
const Evaluation = lazy(() => import('./Evaluation').then(module => ({default: module.Evaluation})));

const stages = [
  { id: 'hypothesis', name: '研究假设', description: '将研究想法整理为结构化假设。' },
  { id: 'preparation', name: '实验准备', description: '整理实验所需的因子和数据。' },
  { id: 'experiment', name: '实验执行', description: '准备实验配置和结果引用。' },
  { id: 'evaluation', name: '模型回测', description: '使用 Qlib 对两组结果进行信号分析和回测。' },
  { id: 'reflection', name: '研究反思', description: '基于本轮结果分析假设、现象和后续方向。' },
] as const;
type HistoryItem = { id: string; request: string; createdAt: string; asset_type?: AssetType };
const labels: Record<string, string> = {
  research_request:'研究假设', experiment_settings_request:'实验设置', context:'背景', constraints:'约束', available_data:'可用数据', iteration_id:'迭代编号', preparation:'实验准备', required_data:'所需数据', notes:'说明',
  hypothesis_id:'假设编号', hypothesis_description:'假设描述', factor_specifications:'因子规格', required_variables:'所需变量', expected_effect:'预期效果', assumptions:'假设条件', rationale:'说明', experiment_settings:'解析的实验设置', model_interpretation:'模型选择及设置解读', data_interpretation:'实验数据设置解读',
  detailed_explanation:'详细解释', data_requirements:'数据需求', formulas:'公式', expression:'公式', variables:'变量说明', explanation:'公式解释', source:'来源', factor_id:'因子编号', factor_name:'因子名称', description:'描述', hypothesis:'研究假设', expression_type:'表达式类型', qlib_expression:'Qlib 表达式', required_fields:'所需字段', lookback_window:'回看周期', frequency:'频率', expected_direction:'预期方向', implementation_type:'实现类型',
  available_data_fields:'可用数据字段', qlib_compatibility_context:'Qlib 兼容信息', qlib_feature_config:'特征配置', expression_definitions:'表达式定义', custom_operator_refs:'自定义算子引用', required_data_config:'所需数据配置', artifact_refs:'产物引用', language:'语言', required_dependencies:'依赖', factor_names:'因子名称', implementation_metadata:'实现信息',
  implementation:'实现结果', force_failure:'模拟失败', status:'状态', qlib_compatibility:'Qlib 兼容性', schema_check_results:'结构检查', data_check_results:'数据检查', temporal_check_results:'时间检查', warnings:'提示', errors:'错误', validated_artifact_refs:'已验证产物',
  validation:'验证结果', data_config:'数据配置', experiment_config:'实验配置', run_id:'研究编号', experiment_ref:'实验引用', recorder_ref:'记录器引用', model_artifact:'模型产物', dataset_config_artifact:'数据集配置产物', prediction_artifact:'预测产物', label_artifact:'标签产物', training_metadata:'训练信息', execution_status:'执行状态',
  experiment:'实验结果', strategy_config:'策略配置', backtest_config:'回测配置', benchmark:'基准', evaluation_criteria:'评估标准', signal_analysis_results:'信号分析', portfolio_analysis_results:'组合分析', benchmark_comparison:'基准比较', evaluation_artifacts:'评估产物', metadata:'执行信息', evaluation_status:'评估状态',
  evaluation:'评估结果', factors:'因子', experiment_history:'实验历史', evidence_summary:'证据摘要', hypothesis_assessment:'假设评估', limitations:'局限', proposed_improvements:'改进建议', proposed_next_hypothesis:'下一轮假设', next_factor_specifications:'下一轮因子规格', decision:'建议决定', uri:'地址', kind:'类型', availability:'可用性', mode:'模式', iteration:'迭代', correlation_id:'关联编号', mock:'模拟', checked:'已检查', trained:'已训练', executed:'已执行', fields:'字段', feature:'特征', model:'模型', dataset:'数据集', record:'记录', qlib_init:'Qlib 初始化', task:'任务', portfolio_analysis:'组合分析配置', config_version:'配置版本', provider_uri:'数据地址', region:'区域', instruments:'标的', market:'市场', data_start_time:'数据开始时间', data_end_time:'数据结束时间', fit_start_time:'拟合开始时间', fit_end_time:'拟合结束时间', handler:'处理器', feature_expressions:'特征表达式', feature_names:'特征名称', label_expressions:'标签表达式', label_names:'标签名称', processors:'处理器列表', train_segment:'训练区间', validation_segment:'验证区间', test_segment:'测试区间', dataset_version:'数据版本', annualized_return:'年化收益', risk_adjusted_return:'风险调整后收益', max_drawdown:'最大回撤'
};
const values: Record<string, string> = {
  DEEPSEEK:'DeepSeek', MOCK:'模拟', PASSED:'通过', FAILED:'失败', SIMULATED:'模拟结果', NOT_VERIFIED:'未验证', REVISE:'修改', ACCEPT:'接受', REJECT:'拒绝', mock_placeholder:'模拟占位引用', day:'日', positive:'正向', qlib:'Qlib', 'Qlib expression':'Qlib 表达式', 'qlib (future only)':'Qlib（未来接入）',
  'Illustrative 10-period momentum':'示例：10 期动量', 'Illustrative only':'仅用于示例', 'Data availability is not verified':'尚未验证数据可用性', 'Deterministic placeholder; no reasoning performed':'固定的占位结果，未进行推理', 'MOCK: no Qlib or temporal checks executed':'模拟结果：未执行 Qlib 或时间检查', 'MOCK: no real evidence was generated.':'模拟结果：未生成真实证据。', 'Not assessed':'尚未评估', 'No data, training, or backtest':'未使用数据，也未进行训练或回测', 'Review data and temporal validity':'检查数据和时间有效性', 'Review 10-day momentum with additional temporal checks':'通过补充时间检查重新审视 10 日动量', 'Placeholder recommendation for human review':'供人工审核的占位建议', 'No metrics calculated; all values are placeholders':'未计算指标，所有数值均为占位', 'Simulated validation failure':'模拟验证失败'
};
function displayValue(value: unknown): React.ReactNode {
  if (value === null || value === undefined) return <span className="empty-value">暂无</span>;
  if (typeof value === 'boolean') return value ? '是' : '否';
  if (typeof value === 'string') return values[value] ?? (value.startsWith('MOCK: ') ? `模拟：${value.slice(6)}` : value);
  if (typeof value === 'number') return value;
  if (Array.isArray(value)) return value.length ? <div className="array-values">{value.map((v, i) => <div className="array-item" key={i}>{displayValue(v)}</div>)}</div> : <span className="empty-value">无</span>;
  if (typeof value === 'object') {
    const entries = Object.entries(value as Record<string, unknown>);
    return entries.length ? <dl className="fields">{entries.map(([key, v]) => <div className="field" key={key}><dt>{labels[key] ?? key}</dt><dd>{displayValue(v)}</dd></div>)}</dl> : <span className="empty-value">无</span>;
  }
  return String(value);
}
function statusText(status: string) { return ({ CREATED:'准备中', RUNNING:'处理中', QUEUED:'等待计算资源', WAITING_FOR_APPROVAL:'等待确认', WAITING_FOR_SETTINGS:'等待设置', COMPLETED:'已结束', FAILED:'处理失败', CANCELLED:'已取消' } as Record<string,string>)[status] ?? status; }

export default function App() {
  const [liveRun, setRun] = useState<Run | null>(null);
  const [viewIteration, setViewIteration] = useState<number | null>(null);
  const [iterationCount, setIterationCount] = useState(3);
  const [iterationChoice, setIterationChoice] = useState<'3' | '5' | 'custom'>('3');
  const [events, setEvents] = useState<Event[]>([]);
  const [history, setHistory] = useState<HistoryItem[]>([]);
  const [page, setPage] = useState(() => window.location.hash);
  const [assetType, setAssetType] = useState<AssetType>('stock');
  const [text, setText] = useState('');
  const [settingsText, setSettingsText] = useState('');
  const [apiKey, setApiKey] = useState(()=>{try{return sessionStorage.getItem('quant-deepseek-key')??''}catch{return ''}});
  const [apiDialogOpen, setApiDialogOpen] = useState(false);
  const [approvalMode, setApprovalMode] = useState<ApprovalMode>('manual');
  const [settings, setSettings] = useState(defaultSettings);
  const [feedback, setFeedback] = useState('');
  const [selected, setSelected] = useState<string>('hypothesis');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [username, setUsername] = useState('');
  const [chatAvailable, setChatAvailable] = useState(false);
  const [workspaceWidth,setWorkspaceWidth]=useState(()=>Math.min(70,Math.max(30,Number(localStorage.getItem('quant-workspace-width'))||42)));
  const workspaceRef=useRef<HTMLElement|null>(null);
  function saveApiKey(value:string){setApiKey(value);try{sessionStorage.setItem('quant-deepseek-key',value);sessionStorage.setItem('quant-deepseek-key-owner',username||'local')}catch{/* Private browsing can disable storage. */}}
  function clearApiKey(){setApiKey('');try{sessionStorage.removeItem('quant-deepseek-key');sessionStorage.removeItem('quant-deepseek-key-owner')}catch{/* Private browsing can disable storage. */}}
  function logout(){clearApiKey();fetch('/api/session',{method:'DELETE'}).then(()=>window.location.assign('/'))}
  function resizeWorkspace(event:React.PointerEvent<HTMLDivElement>){
    event.preventDefault();
    const move=(next:PointerEvent)=>{const box=workspaceRef.current?.getBoundingClientRect();if(!box)return;const value=Math.min(run?60:70,Math.max(run?35:30,Math.round((next.clientX-box.left)/box.width*100)));setWorkspaceWidth(value);localStorage.setItem('quant-workspace-width',String(value))};
    const stop=()=>{window.removeEventListener('pointermove',move);window.removeEventListener('pointerup',stop)};
    window.addEventListener('pointermove',move);window.addEventListener('pointerup',stop);
  }
  useEffect(()=>{fetch('/api/chat/conversations').then(r=>setChatAvailable(r.ok)).catch(()=>setChatAvailable(false))},[]);
  const manuallySelected = useRef(false);
  const settingsDrafts = useRef<Record<string, PreparationSettings>>({});
  const archivedIteration = liveRun?.iteration_history?.find(item => item.iteration_number === viewIteration);
  const run: Run | null = liveRun && archivedIteration ? {...liveRun, iteration_number:archivedIteration.iteration_number, user_request:archivedIteration.request, iteration_request:archivedIteration.request, module_details:archivedIteration.module_details, preparation_settings:archivedIteration.preparation_settings, pending_approval:false, run_status:'COMPLETED'} : liveRun;
  const runId = liveRun?.run_id;

  useEffect(() => {
    if (run?.run_status === 'WAITING_FOR_SETTINGS' && run.preparation_settings) {
      const key = `${run.run_id}:${run.iteration_number}`;
      setSettings(settingsDrafts.current[key] ?? {...run.preparation_settings, baseline_factor_ids: []});
    }
  }, [runId, run?.iteration_number, run?.run_status]);

  useEffect(() => {
    const update = () => setPage(window.location.hash);
    window.addEventListener('hashchange', update);
    return () => window.removeEventListener('hashchange', update);
  }, []);

  useEffect(() => {
    fetch('/api/session').then(r => r.ok ? r.json() : null).then(data => {const name=data?.username??'';setUsername(name);try{const owner=sessionStorage.getItem('quant-deepseek-key-owner');if(sessionStorage.getItem('quant-deepseek-key')&&owner!==(name||'local')){sessionStorage.removeItem('quant-deepseek-key');sessionStorage.removeItem('quant-deepseek-key-owner');setApiKey('')}}catch{/* Private browsing can disable storage. */}}).catch(() => {});
    try { localStorage.removeItem('quant-research-history-v1'); localStorage.removeItem('quant-research-history-v2'); } catch { /* Storage may be unavailable. */ }
    api.history().then(setHistory).catch(() => {});
  }, []);

  useEffect(() => {
    if (!runId) return;
    let closed = false;
    let cursor = 0;
    let polling = false;
    const refresh = () => api.get(runId).then(next => { if (!closed) setRun(next); }).catch(() => { if (!closed) setError('无法获取研究状态，请检查后端服务。'); });
    const poll = () => { if (polling) return; polling = true; refresh(); api.events(runId, cursor).then(result => {
      if (closed) return;
      if (result.gap) setError('部分早期记录已过期，仍可查看当前阶段详情。');
      if (result.events.length) cursor = result.events[result.events.length - 1].sequence;
      setEvents(prev => [...new Map([...prev, ...result.events].map(e => [e.sequence, e])).values()].sort((a,b) => a.sequence-b.sequence));
      const event = [...result.events].reverse().find(e => ['MODULE_STARTED', 'PREPARATION_SETTINGS_REQUIRED'].includes(e.event_type) && e.module_name);
      if (event?.module_name && !manuallySelected.current) setSelected(event.module_name);
    }).catch(() => {}).finally(() => { polling = false; }); };
    poll();
    const timer = window.setInterval(poll, 2000);
    return () => { closed = true; window.clearInterval(timer); };
  }, [runId]);

  async function start() {
    if (busy) return;
    if (!apiKey.trim()) {setApiDialogOpen(true);return;}
    setBusy(true); setError('');
    try {
      const health = await fetch('/api/health').then(response => response.json());
      if (!health.preparation_settings_confirmation) throw new Error('后端尚未更新，请在当前研究结束后重启后端。');
      if (!health.iteration_workflow) throw new Error('迭代功能尚未加载，请在当前研究结束后重启后端。');
      if (!health.separate_hypothesis_settings) throw new Error('新输入方式尚未加载，请在当前研究结束后重启后端。');
      if (!health.factor_sandbox) throw new Error('因子沙盒尚未加载，请在当前研究结束后重启后端。');
      if (assetType === 'future' && !health.asset_types?.includes('future')) throw new Error('后端尚未加载期货适配，请在当前研究结束后重启后端。');
      const next = await api.start(text.trim(), settingsText.trim(), apiKey.trim(), approvalMode, assetType === 'future' ? futureDefaultSettings : defaultSettings, iterationCount, assetType);
      const updated = [{ id: next.run_id, request: next.user_request, asset_type: next.asset_type, createdAt: new Date().toISOString() }, ...history];
      setHistory(updated);
      setEvents([]); setViewIteration(null); manuallySelected.current = false; setSelected('hypothesis'); setRun(next); setText(''); setSettingsText('');
    } catch (e) { setError(e instanceof Error && e.message !== 'Failed to fetch' ? `无法开始研究：${e.message}` : '无法连接后端服务，请检查服务是否已启动。'); } finally { setBusy(false); }
  }
  async function openHistory(item: HistoryItem) {
    setBusy(true); setError('');
    try { const next = await api.get(item.id); setEvents([]); setViewIteration(null); manuallySelected.current = true; setSelected(stages.some(s => s.id === next.current_stage) ? next.current_stage : 'reflection'); setSettings(next.preparation_settings ?? defaultSettings); setRun(next); }
    catch { setError('该旧研究的详细记录不可用。'); }
    finally { setBusy(false); }
  }
  async function approve(decision: Decision) {
    if (!run) return;
    if (decision === 'REVISE' && !feedback.trim()) { setError('请填写改进意见。'); return; }
    setBusy(true); setError('');
    try { const next = await api.approve(run.run_id, decision, feedback.trim()); setFeedback(''); setRun(next); if ((decision === 'REVISE' || (decision === 'ACCEPT' && run.approval_stage === 'reflection')) && next.run_status !== 'COMPLETED') { manuallySelected.current = false; setSelected('hypothesis'); } }
    catch (e) { setError(e instanceof Error && e.message !== 'Failed to fetch' ? `提交决定失败：${e.message}` : '无法连接后端服务，请检查服务是否已启动。'); } finally { setBusy(false); }
  }
  async function confirmSettings() {
    if (!run || busy) return;
    setBusy(true); setError('');
    try { const next = await api.configure(run.run_id, settings); delete settingsDrafts.current[`${run.run_id}:${run.iteration_number}`]; setRun(next); }
    catch (e) { setError(e instanceof Error ? `实验设置无法提交：${e.message}` : '实验设置无法提交，请重试。'); }
    finally { setBusy(false); }
  }
  function stageStatus(stage: string): 'success' | 'running' | 'failed' | 'pending' | 'cancelled' {
    if (!run) return 'pending';
    if (run.run_status === 'CANCELLED' && run.current_stage === stage) return 'cancelled';
    if (run.run_status === 'FAILED' && run.current_stage === stage) return 'failed';
    const relevant = events.filter(e => e.module_name === stage && e.payload.iteration === run.iteration_number);
    const last = relevant.at(-1);
    if (last?.event_type === 'MODULE_FAILED') return 'failed';
    if (last?.event_type === 'MODULE_STARTED') return 'running';
    if (run.module_details?.[stage]) return 'success';
    return 'pending';
  }
  const activeStage = stages.find(s => s.id === selected) ?? stages[0];
  const detail = run?.module_details?.[selected];
  const state = stageStatus(selected);
  const stateLabel = { success:'处理成功', running:'处理中', failed:'处理失败', pending:'等待处理', cancelled:'已停止' };
  function updateSettings(value: PreparationSettings) {
    if (run?.run_status === 'WAITING_FOR_SETTINGS') settingsDrafts.current[`${run.run_id}:${run.iteration_number}`] = value;
    setSettings(value);
  }

  return <div className="app">
    <header><div className="brand"><span className="brand-icon" style={{overflow:'hidden',padding:0}}><img src="/logo.png" alt="" style={{width:'100%',height:'100%',objectFit:'cover',display:'block'}} /></span><strong>量化研究工作台</strong></div><div className="header-actions"><button type="button" onClick={()=>setApiDialogOpen(true)}>DeepSeek API · {apiKey ? '已设置' : '未设置'}</button>{username && <button onClick={logout}>退出 {username}</button>}</div></header>
    {!run ? page === '#features' ? <AvailableFeatures /> : page === '#factors' ? <FactorSandbox /> : <main className="home"><div className="home-content">
      <div className="intro-icon">✳</div><h1>开始一项新研究</h1><p className="subtitle">输入你的研究想法，系统将按步骤处理并展示每个阶段的结果。</p>
      <div className="start-card"><AssetSelector value={assetType} onChange={setAssetType} /><label htmlFor="request">研究假设（可选）</label><textarea id="request" value={text} onChange={e => setText(e.target.value)} placeholder="例如：研究10日价格动量作为预测因子的效果；留空使用此示例。" /><label htmlFor="settings-request" className="key-label">实验设置（可选）</label><textarea id="settings-request" value={settingsText} onChange={e => setSettingsText(e.target.value)} placeholder="例如：使用 XGBoost，股票池选择中证500。" /><p className="settings-hint">{assetType === 'future' ? '留空时使用 LightGBM、期货主力开发池及默认日期。' : '留空时使用默认设置：LightGBM、测试250及已检查的训练、验证和测试区间。'}</p><div className="start-api-setting"><span>DeepSeek API · {apiKey ? "已在当前标签页设置" : "尚未设置"}</span><button type="button" onClick={()=>setApiDialogOpen(true)}>{apiKey ? "更改 / 清除" : "设置 API Key"}</button></div><fieldset className="approval-options"><legend>审批方式</legend><label><input type="radio" name="approval-mode" checked={approvalMode === 'auto'} onChange={() => setApprovalMode('auto')} /> 自动审批</label><label><input type="radio" name="approval-mode" checked={approvalMode === 'manual'} onChange={() => setApprovalMode('manual')} /> 人工审批</label></fieldset>{approvalMode === 'auto' && <fieldset className="iteration-options"><legend>自动迭代次数</legend>{[3,5].map(n=><label key={n}><input type="radio" checked={iterationChoice===String(n)} onChange={()=>{setIterationChoice(n===3?'3':'5');setIterationCount(n)}}/>{n} 次</label>)}<label><input type="radio" checked={iterationChoice==='custom'} onChange={()=>{setIterationChoice('custom');setIterationCount(2)}}/>自定义</label>{iterationChoice==='custom' && <input aria-label="自定义迭代次数" type="number" min="1" max={username ? 5 : 100} value={iterationCount} onChange={e=>setIterationCount(Number(e.target.value))}/>}</fieldset>}<div className="start-footer"><span>假设和结果摘要会发送至 DeepSeek；{assetType === 'future' ? '期货结果为研究性模拟。' : '实验使用 Qlib 股票数据。'}</span><button className="primary" disabled={busy || (approvalMode === 'auto' && (!Number.isInteger(iterationCount) || iterationCount<1 || iterationCount>(username ? 5 : 100)))} onClick={start}>开始新研究 <span>→</span></button></div></div>
      {error && <p className="error" role="alert">{error}</p>}
      <div className="available-features"><a className="features-toggle" href="#factors"><span>◇</span> 因子沙盒 <span className="features-toggle-arrow">查看 →</span></a><a className="features-toggle" href="#features"><span>◫</span> 查看可用 Feature <span className="features-toggle-arrow">查看 →</span></a></div>
      <section className="history"><div className="section-heading"><div><h2>历史研究</h2><p>查看已保存的研究过程。</p></div><span>{history.length} 项</span></div>
        {history.length === 0 ? <div className="history-empty">还没有研究记录</div> : <div className="history-list">{history.map(item => <button className="history-item" key={item.id} onClick={() => openHistory(item)} disabled={busy}><span className="history-icon" aria-hidden="true">{item.asset_type === 'future' ? '◆' : '▥'}</span><span className="history-info"><strong>{item.request}</strong><small>{item.asset_type === 'future' ? '期货因子研究' : '股票因子研究'} · </small><small>{new Date(item.createdAt).toLocaleString('zh-CN')}</small></span><span className="arrow">→</span></button>)}</div>}
      </section>
    </div></main> : <main ref={workspaceRef} style={{'--workspace-left':`${Math.min(workspaceWidth,60)}%`} as React.CSSProperties} className={chatAvailable ? "process research-workspace" : "process"}><aside className="sidebar"><button className="back" onClick={() => { setRun(null); setEvents([]); setError(''); }}>← 返回开始</button><div className="sidebar-heading"><span>{run.asset_type === 'future' ? '期货因子研究' : '股票因子研究'}</span><h2>处理阶段</h2><p>第 {run.iteration_number} 轮 · {statusText(run.run_status)}</p><code className="research-id" title={run.run_id}>研究 ID：{run.run_id}</code><button className="copy-research-id" type="button" onClick={()=>void navigator.clipboard.writeText(run.run_id)}>复制研究 ID</button></div><div className="iteration-switch"><label htmlFor="iteration-select">迭代记录</label><select id="iteration-select" value={archivedIteration?.iteration_number ?? liveRun?.iteration_number} onChange={e=>{const n=Number(e.target.value);setViewIteration(n === liveRun?.iteration_number ? null : n);manuallySelected.current=true;setSelected('hypothesis')}}>{liveRun?.iteration_history?.map(item=><option key={item.iteration_number} value={item.iteration_number}>第 {item.iteration_number} 次迭代</option>)}<option value={liveRun?.iteration_number}>第 {liveRun?.iteration_number} 次迭代（当前）</option></select></div><nav className="steps" aria-label="处理阶段">{stages.map((stage, index) => { const s = stageStatus(stage.id); return <button key={stage.id} onClick={() => { manuallySelected.current = true; setSelected(stage.id); }} className={`step ${selected === stage.id ? 'selected' : ''}`}><span className={`step-icon ${s}`}>{s === 'success' ? '✓' : String(index + 1).padStart(2, '0')}</span><span className="step-label"><strong>{stage.name}</strong><small>{stateLabel[s]}</small></span><span className="chevron">›</span></button>; })}</nav></aside>
      <section className="stage-content"><div className="stage-inner"><div className="stage-top"><div><span className="eyebrow">第 {stages.findIndex(s => s.id === selected) + 1} 阶段</span><h1>{activeStage.name}</h1><p className="subtitle">{activeStage.description}</p><p className="stage-run-id">研究 ID：<code>{run.run_id}</code></p></div><span className={`status ${state}`}>{state === 'success' ? '✓ ' : '● '}{stateLabel[state]}</span></div>
        {error && <p className="error" role="alert">{error}</p>}
        {run.run_status === 'QUEUED' && <div className="failure-notice"><strong>等待计算资源</strong><p>队列位置：{run.queue_position}。其他研究完成计算后将自动开始。</p>{!chatAvailable&&<button onClick={() => api.stop(run.run_id).catch(e => setError(e.message))}>取消排队</button>}</div>}
        {!chatAvailable && run.run_status === 'RUNNING' && selected === 'evaluation' && events.some(e => e.event_type === 'MODULE_STARTED' && e.module_name === 'evaluation' && e.payload.iteration === run.iteration_number) && !run.module_details?.evaluation && <button onClick={() => api.stop(run.run_id).catch(e => setError(e.message))}>停止评估</button>}
        {run.run_status === 'FAILED' && <div className="failure-notice" role="alert"><strong>研究处理失败</strong><p>{run.error || '未收到详细错误信息，请重试。'}</p></div>}
        {selected === 'preparation' && <section className="preparation-settings-card">
          <div className="factor-heading"><div><h2>实验设置</h2><p>{run.run_status === 'WAITING_FOR_SETTINGS' ? '在右侧对话中确认或编辑实验配置。' : '本轮实验使用的模型与参数。'}</p></div></div>
          {chatAvailable ? <div className="prep-settings-summary"><div><span>研究类型</span><strong>{run.asset_type === 'future' ? '期货' : '股票'}</strong></div><div><span>市场</span><strong>{({main_dev:'期货主力开发池',test250:'测试250',csi300:'沪深300',csi500:'中证500',all:'全部 A 股'} as Record<string,string>)[(run.preparation_settings ?? settings).market] ?? (run.preparation_settings ?? settings).market}</strong></div><div><span>模型</span><strong>{(run.preparation_settings ?? settings).model}</strong></div><div><span>对照因子</span><strong>{(run.preparation_settings ?? settings).baseline_factor_ids == null ? '默认基础因子' : `${(run.preparation_settings ?? settings).baseline_factor_ids?.length} 个`}</strong></div><div><span>训练区间</span><strong>{(run.preparation_settings ?? settings).train_start} 至 {(run.preparation_settings ?? settings).train_end}</strong></div><div><span>验证区间</span><strong>{(run.preparation_settings ?? settings).valid_start} 至 {(run.preparation_settings ?? settings).valid_end}</strong></div><div><span>测试区间</span><strong>{(run.preparation_settings ?? settings).test_start} 至 {(run.preparation_settings ?? settings).test_end}</strong></div></div> : <><BaselinePicker value={run.run_status === 'WAITING_FOR_SETTINGS' ? settings : (run.preparation_settings ?? settings)} onChange={updateSettings} disabled={run.run_status !== 'WAITING_FOR_SETTINGS' || busy} /><fieldset disabled={run.run_status !== 'WAITING_FOR_SETTINGS' || busy}><PreparationSettingsForm value={run.run_status === 'WAITING_FOR_SETTINGS' ? settings : (run.preparation_settings ?? settings)} onChange={updateSettings} /></fieldset></>}
          {detail && <p className="model-readiness">{(detail.output as {model_detail?:string}).model_detail}</p>}
          {!chatAvailable && run.run_status === 'WAITING_FOR_SETTINGS' && <div className="actions"><button className="primary" disabled={busy || !settings.baseline_factor_ids?.length} onClick={confirmSettings}>确认设置并开始准备</button></div>}
        </section>}
        {selected === 'experiment' && <Experiment run={run} events={events} />}
        {selected === 'evaluation' && <Suspense fallback={<div className="waiting-card">正在加载评估页面…</div>}><Evaluation run={run} running={state === 'running'} /></Suspense>}
        {selected === 'reflection' && <><Reflection run={run} /><SaveIterationFactors run={run} /></>}
        {!detail && selected === 'preparation' && state === 'running' && <PreparationCards value={pendingPreparation(run.module_details?.hypothesis?.output, run.preparation_settings ?? settings)} />}
        {!['experiment','evaluation','reflection'].includes(selected) && (detail ? <>
          {selected === 'hypothesis' && <Suspense fallback={<div className="waiting-card">正在加载因子详情…</div>}><FactorCards value={detail.output} /></Suspense>}
          {selected === 'preparation' && <PreparationCards value={detail.output} />}
          <details className="detail-card detail-collapsible"><summary><span><strong>详细信息</strong><small>查看输入、输出和执行信息</small></span><span className="details-toggle">展开 <b>⌄</b></span></summary><div className="detail-content"><section className="detail-section"><h3>研究内容</h3><p>{run.iteration_request || run.user_request}</p></section><div className="detail-source"><span className="mock-badge">{selected === 'hypothesis' && (detail.metadata as {mode?: string}).mode === 'DEEPSEEK' ? 'DeepSeek 生成' : selected === 'preparation' && (detail.metadata as {mode?: string}).mode === 'REAL' ? '实际准备' : '模拟结果'}</span></div>{(['input','output','metadata'] as const).map(key => <section className="detail-section" key={key}><h3>{{input:'输入',output:'输出',metadata:'执行信息'}[key]}</h3>{displayValue(detail[key])}</section>)}</div></details>
        </> : selected === 'preparation' && run.run_status === 'WAITING_FOR_SETTINGS' ? null : <div className="waiting-card"><span>{state === 'failed' ? '!' : '◷'}</span><h3>{state === 'failed' ? '此阶段未能完成' : state === 'running' ? '正在处理这个阶段' : '等待前面的阶段完成'}</h3><p>{state === 'failed' ? '请根据上方错误信息调整后，返回开始页面重试。' : '完成后，处理结果会自动显示在这里。'}</p></div>)}
        {!chatAvailable && run.pending_approval && run.approval_stage === 'reflection' && <div className="approval"><h2>本轮研究已完成</h2><p>你可以继续研究下一轮假设，或结束本次研究。</p><div className="actions"><button className="primary" disabled={busy} onClick={()=>approve('ACCEPT')}>继续下一次迭代</button><button disabled={busy} onClick={()=>approve('FINISH')}>结束研究</button></div></div>}
        {!chatAvailable && run.pending_approval && run.approval_stage !== 'reflection' && <div className="approval"><h2>人工审批 · {stages.find(stage => stage.id === run.approval_stage)?.name ?? '当前阶段'}</h2><p>接受后继续下一阶段；填写改进意见后可重新开始一轮；拒绝将标记研究失败。</p><textarea className="feedback-input" value={feedback} onChange={e => setFeedback(e.target.value)} placeholder="改进意见（选择改进时必填）" /><div className="actions"><button className="primary" disabled={busy} onClick={() => approve('ACCEPT')}>接受</button><button disabled={busy} onClick={() => approve('REVISE')}>改进</button><button disabled={busy} onClick={() => approve('REJECT')}>拒绝</button></div></div>}
        {run.run_status === 'COMPLETED' && selected === 'reflection' && !!run.module_details?.reflection && <div className="finished">本轮研究已完成</div>}
      </div></section>{chatAvailable&&<div className="workspace-resizer" role="separator" aria-label="调整研究区与聊天区宽度" onPointerDown={resizeWorkspace}/>} {chatAvailable&&<ChatWorkspace run={liveRun} viewIteration={archivedIteration?.iteration_number ?? liveRun?.iteration_number} apiKey={apiKey} onApiKeyRequired={()=>setApiDialogOpen(true)} onRun={setRun} />}</main>}
    <ApiKeyDialog open={apiDialogOpen} value={apiKey} onSave={saveApiKey} onClear={clearApiKey} onClose={()=>setApiDialogOpen(false)} />
  </div>;
}
