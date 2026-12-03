import { Suspense, lazy, useEffect, useRef, useState } from 'react';
import { api, chatApi, type ChatInteraction, type ChatMessage, type Decision, type PreparationSettings, type Run } from './api';
import { ChatExperimentSettings } from './ChatExperimentSettings';
import { BaselinePicker } from './BaselinePicker';
import type {ModelAccess} from './modelAccess';
const ChatMarkdown=lazy(()=>import('./ChatMarkdown').then(module=>({default:module.ChatMarkdown})));
const toolNames:Record<string,string>={research_status:'读取研究状态',research_history:'查询研究历史',research_iteration:'读取所选迭代',factor_history:'查询因子历史',research_diagnostics:'检查失败原因',training_events:'读取训练进度',available_features:'查询可用字段',analyze_hypothesis:'分析研究假设',factor_library:'查询因子库',experiment_schema:'读取实验参数规则',validate_experiment_settings:'验证实验参数',current_experiment_draft:'读取设置草稿',propose_experiment_settings:'更新设置草稿',update_baseline_selection:'更新对照因子选择',create_research:'创建研究',decide_research:'执行研究审批',enable_auto_iterations:'启用自动迭代',disable_auto_iterations:'停止后续自动确认',confirm_experiment_settings:'确认实验设置',stop_training:'停止实际训练',validate_factor_expression:'验证因子表达式',add_manual_factor:'添加手动因子',delete_manual_factor:'删除手动因子',save_research_factor:'保存研究因子'};
const toolStates:Record<string,string>={running:'执行中',success:'已完成',error:'失败'};
const runStates:Record<string,string>={CREATED:'准备中',RUNNING:'运行中',QUEUED:'等待计算资源',WAITING_FOR_APPROVAL:'等待确认',WAITING_FOR_SETTINGS:'等待设置',COMPLETED:'已完成',FAILED:'失败',CANCELLED:'已停止'};
const marketNames:Record<string,string>={test250:'测试250',csi300:'沪深300',csi500:'中证500',all:'全部 A 股',main_dev:'期货动态主力开发池'};

export function ChatWorkspace({run, viewIteration, apiKey, onApiKeyRequired, onRun}:{run:Run|null;viewIteration?:number;apiKey:ModelAccess;onApiKeyRequired:()=>void;onRun:(next:Run)=>void}) {
  const [conversationId,setConversationId]=useState('');
  const [messages,setMessages]=useState<ChatMessage[]>([]);
  const [input,setInput]=useState('');
  const [editor,setEditor]=useState<'experiment'|'factors'|null>(null);
  const [busy,setBusy]=useState(false);
  const [activeRequest,setActiveRequest]=useState('');
  const [error,setError]=useState('');
  const [settings,setSettings]=useState<PreparationSettings|undefined>(run?.preparation_settings);
  const [feedback,setFeedback]=useState('');
  const [interaction,setInteraction]=useState<ChatInteraction>({type:'none'});
  const bottom=useRef<HTMLDivElement>(null);
  const scrollRef=useRef<HTMLDivElement>(null);
  const composeRef=useRef<HTMLTextAreaElement>(null);
  const stickToBottom=useRef(true);
  const streamRef=useRef<EventSource|null>(null);
  const draftTimer=useRef<ReturnType<typeof setTimeout>|null>(null);
  const editorSnapshot=useRef<PreparationSettings|null>(null);
  useEffect(()=>{if(interaction.type!=='experiment_settings')setEditor(null)},[interaction.type]);
  useEffect(()=>{if(!editor)return;const close=(event:KeyboardEvent)=>{if(event.key==='Escape')closeEditor(false)};window.addEventListener('keydown',close);return()=>window.removeEventListener('keydown',close)},[editor]);
  useEffect(()=>{setSettings(run?.preparation_settings)},[run?.run_id,run?.iteration_number,run?.run_status]);
  useEffect(()=>{const panel=scrollRef.current;if(panel&&stickToBottom.current)panel.scrollTop=panel.scrollHeight},[messages,interaction]);
  useEffect(()=>{const field=composeRef.current;if(field){field.style.height='auto';field.style.height=`${Math.min(180,Math.max(66,field.scrollHeight))}px`}},[input]);
  useEffect(()=>{if(!conversationId)return;chatApi.interaction(conversationId).then(next=>{setInteraction(next);if(next.type==='experiment_settings'&&next.settings)setSettings(next.settings)}).catch(e=>setError(e.message))},[conversationId,run?.run_status,run?.iteration_number,run?.current_stage,run?.approval_stage]);
  useEffect(()=>{if(!conversationId||!run||interaction.type!=='experiment_settings'||!interaction.revision||!settings||editor)return;
    draftTimer.current=setTimeout(()=>{chatApi.saveDraft(conversationId,run.run_id,interaction.revision!,settings).catch(e=>setError(e.message))},500);
    return()=>{if(draftTimer.current)clearTimeout(draftTimer.current)};
  },[conversationId,run?.run_id,interaction.type,interaction.revision,settings,editor]);
  useEffect(()=>{
    let closed=false;
    const slot=`quant-chat:${run?.run_id ?? 'new'}`;
    const saved=localStorage.getItem(slot);
    const open=saved ? chatApi.get(saved).catch(()=>chatApi.create(run?.run_id)) : chatApi.create(run?.run_id);
    setConversationId('');setMessages([]);setInteraction({type:'none'});
    open.then(item=>{if(closed)return;const pending='pending_turns' in item ? item.pending_turns as string[]|undefined : undefined;if(pending?.length)sessionStorage.setItem(`quant-chat-active:${item.id}`,pending[pending.length-1]);setConversationId(item.id);localStorage.setItem(slot,item.id);if('messages' in item)setMessages(item.messages as ChatMessage[])}).catch(e=>!closed&&setError(e.message));
    return()=>{closed=true};
  },[run?.run_id]);
  useEffect(()=>{if(!conversationId)return;const active=sessionStorage.getItem(`quant-chat-active:${conversationId}`);if(active)watchTurn(active);return()=>streamRef.current?.close()},[conversationId]);
  function watchTurn(requestId:string){
    streamRef.current?.close();setBusy(true);setActiveRequest(requestId);
    const temporary=`stream-${requestId}`;
    setMessages(old=>old.some(m=>m.id===temporary)?old:[...old,{id:temporary,role:'assistant',content:'',created_at:new Date().toISOString(),reasoning:'',tools:[]}]);
    const source=new EventSource(chatApi.eventsUrl(conversationId,requestId));streamRef.current=source;
    source.onmessage=async event=>{
      const item=JSON.parse(event.data) as {kind:string;payload:{text?:string;message?:string;name?:string;status?:string;run_id?:string|null}};
      if(item.kind==='text_delta'||item.kind==='reasoning_delta')setMessages(old=>old.map(m=>m.id===temporary?{...m,[item.kind==='text_delta'?'content':'reasoning']:(item.kind==='text_delta'?m.content:m.reasoning??'')+(item.payload.text??'')}:m));
      if(item.kind==='tool_started')setMessages(old=>old.map(m=>m.id===temporary?{...m,tools:[...(m.tools??[]),{name:item.payload.name??'tool',status:'running'}]}:m));
      if(item.kind==='tool_result')setMessages(old=>old.map(m=>{if(m.id!==temporary)return m;const tools=[...(m.tools??[])];let index=-1;for(let i=tools.length-1;i>=0;i--){if(tools[i].name===(item.payload.name??'tool')&&tools[i].status==='running'){index=i;break}}if(index>=0)tools[index]={...tools[index],status:item.payload.status??'success'};else tools.push({name:item.payload.name??'tool',status:item.payload.status??'success'});return {...m,tools}}));
      if(item.kind==='research_reference'&&item.payload.run_id)setMessages(old=>old.map(m=>m.id===temporary?{...m,references:[...new Set([...(m.references??[]),item.payload.run_id!])]}:m));
      if(item.kind==='error')setError(item.payload.message??'Agent 请求失败，请刷新研究状态。');
      if(item.kind==='completed'){
        source.close();sessionStorage.removeItem(`quant-chat-active:${conversationId}`);setBusy(false);setActiveRequest('');
        try{const latest=await chatApi.get(conversationId);setMessages(latest.messages);if(item.payload.run_id){localStorage.setItem(`quant-chat:${item.payload.run_id}`,conversationId);onRun(await api.get(item.payload.run_id));const next=await chatApi.interaction(conversationId);setInteraction(next);if(next.type==='experiment_settings'&&next.settings)setSettings(next.settings)}}catch(e){setError((e as Error).message)}
      }
    };
    source.onerror=()=>{setError('聊天事件连接中断，浏览器正在重连；研究执行不受此连接影响。')};
  }
  async function send(value=input) {
    const message=value.trim();if(!message||!conversationId||busy)return;
    if(!apiKey){onApiKeyRequired();return}
    setInput('');setError('');setBusy(true);
    const pendingId=`pending-${crypto.randomUUID()}`;
    setMessages(old=>[...old,{id:pendingId,role:'user',content:message,created_at:new Date().toISOString()}]);
    try {if(draftTimer.current)clearTimeout(draftTimer.current);if(run&&interaction.type==='experiment_settings'&&interaction.revision&&settings)await chatApi.saveDraft(conversationId,run.run_id,interaction.revision,settings);const requestId=crypto.randomUUID();await chatApi.startTurn(conversationId,requestId,message,apiKey,viewIteration);sessionStorage.setItem(`quant-chat-active:${conversationId}`,requestId);stickToBottom.current=true;watchTurn(requestId);} catch(e){setError((e as Error).message);setBusy(false);setInput(message);setMessages(old=>old.filter(item=>item.id!==pendingId))}
  }
  async function decide(decision:Decision){
    if(busy||!run||interaction.type!=='decision'||!interaction.revision)return;setBusy(true);setError('');
    try {await chatApi.action(conversationId,{action_id:crypto.randomUUID(),run_id:run.run_id,revision:interaction.revision,kind:'decision',decision,feedback:feedback.trim()});const next=await api.get(run.run_id);onRun(next);setInteraction(await chatApi.interaction(conversationId));setFeedback('');setMessages((await chatApi.get(conversationId)).messages);}
    catch(e){setError((e as Error).message)}finally{setBusy(false)}
  }
  async function confirm(){
    if(!settings||busy||!run||interaction.type!=='experiment_settings'||!interaction.revision)return;setBusy(true);setError('');
    if(draftTimer.current)clearTimeout(draftTimer.current);
    try{await chatApi.action(conversationId,{action_id:crypto.randomUUID(),run_id:run.run_id,revision:interaction.revision,kind:'experiment_settings',settings});const next=await api.get(run.run_id);onRun(next);setInteraction(await chatApi.interaction(conversationId));setMessages((await chatApi.get(conversationId)).messages);}
    catch(e){setError((e as Error).message)}finally{setBusy(false)}
  }
  async function stopResearch(){
    if(!run||busy||interaction.type!=='stop'||!interaction.revision)return;setBusy(true);setError('');
    try{await chatApi.action(conversationId,{action_id:crypto.randomUUID(),run_id:run.run_id,revision:interaction.revision,kind:'stop'});onRun(await api.get(run.run_id));setInteraction(await chatApi.interaction(conversationId));setMessages((await chatApi.get(conversationId)).messages)}catch(e){setError((e as Error).message)}finally{setBusy(false)}
  }
  async function cancelReply(){
    if(!conversationId||!activeRequest)return;
    try{await chatApi.cancelTurn(conversationId,activeRequest)}catch(e){setError((e as Error).message)}
  }
  async function openReference(runId:string){try{onRun(await api.get(runId))}catch(e){setError((e as Error).message)}}
  function openEditor(kind:'experiment'|'factors'){
    if(!settings)return;
    editorSnapshot.current={...settings,baseline_factor_ids:settings.baseline_factor_ids?[...settings.baseline_factor_ids]:null};
    setEditor(kind);
  }
  function closeEditor(save:boolean){
    if(!save&&editorSnapshot.current)setSettings(editorSnapshot.current);
    editorSnapshot.current=null;setEditor(null);
  }
  const baseFactors=interaction.factors?.filter(item=>item.category==='base')??[];
  const selectedCount=settings?.baseline_factor_ids?.length??baseFactors.length;
  return <aside className="chat-workspace" aria-label="AI Research Assistant">
    <div className="chat-heading"><span>✳ AI Research Assistant</span><small>当前研究 · 第 {viewIteration??run?.iteration_number} 轮 · {runStates[run?.run_status??'']??run?.run_status}</small></div>
    <div className="chat-scroll" ref={scrollRef} onScroll={()=>{const el=scrollRef.current;if(el)stickToBottom.current=el.scrollHeight-el.clientHeight-el.scrollTop<80}}>
      {messages.length===0&&<div className="chat-welcome"><h2>继续研究对话</h2><p>询问当前状态、公式、历史结果，或直接说明你希望执行的操作。</p><div className="chat-suggestions">{(run?['现在到哪一步了？','为什么不能继续？','解释当前因子的公式']:['帮我研究一下五日价格动量','我以前研究过哪些因子？','解释一个 Qlib 因子表达式']).map(item=><button key={item} onClick={()=>setInput(item)}>{item}</button>)}</div></div>}
      {messages.map(m=><article key={m.id} className={`chat-message ${m.role}`}><div className="chat-role">{m.role==='user'?'你':'Research Assistant'} <span><time>{new Date(m.created_at).toLocaleTimeString('zh-CN',{hour:'2-digit',minute:'2-digit'})}</time> {m.content&&<button className="chat-copy" title="复制消息" onClick={()=>void navigator.clipboard.writeText(m.content)}>复制</button>}</span></div>{m.reasoning&&<details className="chat-thinking"><summary>查看思考内容</summary><div>{m.reasoning}</div></details>}{!!m.tools?.length&&<details className="chat-tools"><summary>{m.tools.length} 项工具操作</summary>{m.tools.map((t,i)=><p key={i}>{toolNames[t.name]??t.name} · {toolStates[t.status]??t.status}</p>)}</details>}<div className="chat-text"><Suspense fallback={<span>{m.content}</span>}><ChatMarkdown content={m.content}/></Suspense></div>{!!m.references?.length&&<div className="chat-references">{m.references.map(id=><button key={id} onClick={()=>void openReference(id)}>查看研究 {id.slice(0,8)} ↗</button>)}</div>}</article>)}
      {busy&&<p className="chat-working">Agent 正在处理请求… {activeRequest&&<button onClick={cancelReply}>停止 Agent 回复</button>}</p>}
      {interaction.auto_completion_target!=null&&<div className="chat-interaction"><strong>后续自动迭代已启用</strong><p>将通过真实业务接口逐项确认，目标为第 {interaction.auto_completion_target} 轮结束。你可以在聊天中说“停止自动迭代”。</p></div>}
      {run&&interaction.type==='decision'&&<div className="chat-interaction"><strong>{interaction.stage==='reflection'?'是否继续下一轮研究？':'研究阶段等待确认'}</strong><p>研究 ID：{run.run_id} · 第 {interaction.iteration} 轮 · {interaction.stage}</p><div className="chat-actions"><button disabled={busy} onClick={()=>decide('ACCEPT')}>{interaction.stage==='reflection'?'继续下一轮':'接受并继续'}</button><button disabled={busy} onClick={()=>decide(interaction.stage==='reflection'?'FINISH':'REJECT')}>{interaction.stage==='reflection'?'结束研究':'拒绝'}</button></div>{interaction.stage!=='reflection'&&<><textarea value={feedback} onChange={e=>setFeedback(e.target.value)} placeholder="修改意见"/><button disabled={busy||!feedback.trim()} onClick={()=>decide('REVISE')}>要求修改</button></>}</div>}
      {run&&interaction.type==='experiment_settings'&&settings&&<div className="chat-interaction chat-settings-choice"><strong>实验配置待确认</strong><p>可以直接使用当前默认配置，也可以分别编辑实验参数与对照因子。确认后才会进入实验准备。</p><div className="chat-choice-summary"><div><span>实验设置</span><strong>{marketNames[settings.market]??settings.market} · {settings.model}</strong><small>训练 {settings.train_start} 至 {settings.train_end}<br/>验证 {settings.valid_start} 至 {settings.valid_end}<br/>测试 {settings.test_start} 至 {settings.test_end}</small><button type="button" className="quiet-button" disabled={busy} onClick={()=>openEditor('experiment')}>编辑实验设置</button></div><div><span>对照因子</span><strong>{selectedCount} 个已选</strong><small>{settings.baseline_factor_ids===null||settings.baseline_factor_ids===undefined?'使用因子库的基础因子默认组合':'使用当前选择的因子组合'}</small><button type="button" className="quiet-button" disabled={busy} onClick={()=>openEditor('factors')}>编辑对照因子</button></div></div><p className="chat-label-note">预测标签：<code>{interaction.label}</code>。{interaction.label_description}</p><div className="chat-actions"><button disabled={busy||selectedCount===0} onClick={confirm}>{settings.baseline_factor_ids==null?'直接使用默认设置并继续':'确认当前设置并继续'}</button></div></div>}
      {run&&interaction.type==='stop'&&<div className="chat-interaction"><strong>{interaction.queue_position?'等待计算资源':'研究正在执行'}</strong><p>{interaction.queue_position?`队列位置：${interaction.queue_position}`:'可以停止当前研究的实际训练或评估计算。'}</p><button disabled={busy} onClick={stopResearch}>停止实际计算</button></div>}
      {interaction.blocked_reason&&<div className="chat-interaction"><strong>研究执行不可恢复</strong><p>{interaction.blocked_reason}</p></div>}
      {error&&<div className="chat-error" role="alert">{error}</div>}
      <div ref={bottom}/>
    </div>
    <div className="chat-compose"><textarea ref={composeRef} value={input} onChange={e=>setInput(e.target.value)} onKeyDown={e=>{if(e.key==='Enter'&&!e.shiftKey){e.preventDefault();void send()}}} placeholder="询问研究状态、解释结果，或提出下一步…"/><button disabled={!input.trim()||busy||!conversationId} onClick={()=>void send()}>发送 ↗</button><div className="compose-hint">Enter 发送 · Shift + Enter 换行 · {apiKey?'API Key 已配置':'请先在顶部设置 API Key'}</div></div>
    {editor&&settings&&<div className="modal-backdrop" onMouseDown={event=>{if(event.target===event.currentTarget)closeEditor(false)}}><section className="modal-panel chat-editor" role="dialog" aria-modal="true" aria-labelledby="chat-editor-title"><div className="modal-heading"><div><span className="eyebrow">当前研究 · 第 {run?.iteration_number} 轮</span><h2 id="chat-editor-title">{editor==='experiment'?'编辑实验设置':'选择对照因子'}</h2></div><button autoFocus type="button" className="modal-close" aria-label="关闭编辑" onClick={()=>closeEditor(false)}>×</button></div><p className="modal-description">{editor==='experiment'?'参数将由后端校验；当前研究类型与预测标签不可直接更改。':'因子来自当前研究市场的实际因子库。至少选择一个。'}</p><div className="modal-body">{editor==='experiment'?<ChatExperimentSettings interaction={interaction} value={settings} onChange={setSettings} disabled={busy}/>:<BaselinePicker value={{...settings,baseline_factor_ids:settings.baseline_factor_ids??baseFactors.map(item=>item.id)}} onChange={setSettings} disabled={busy}/>}</div><div className="modal-actions"><button type="button" className="quiet-button" onClick={()=>closeEditor(false)}>取消</button><button type="button" className="primary" disabled={busy||selectedCount===0} onClick={()=>closeEditor(true)}>保存更改</button></div></section></div>}
  </aside>;
}
