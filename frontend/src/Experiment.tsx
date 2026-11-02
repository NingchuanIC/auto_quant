import {useState} from 'react';
import {api, type Event, type Run} from './api';

export function Experiment({run,events}:{run:Run;events:Event[]}) {
 const [stopping,setStopping]=useState(false), [error,setError]=useState('');
 const iterationStart = [...events].reverse().find(e=>e.event_type==='ITERATION_STARTED' && e.payload.iteration===run.iteration_number)?.sequence ?? 0;
 const logs=events.filter(e=>e.sequence>=iterationStart && (e.event_type==='TRAINING_LOG'||e.event_type==='TRAINING_PROGRESS'||e.event_type==='TRAINING_STOP_REQUESTED'||e.event_type==='RUN_CANCELLED'));
 const progress=logs.filter(e=>e.event_type==='TRAINING_PROGRESS');
 const lastByGroup=(group:string)=>[...progress].reverse().find(e=>e.payload.group===group);
 const complete=!!run.module_details?.experiment && run.run_status!=='FAILED';
 const active=run.run_status==='RUNNING' && events.some(e=>e.event_type==='MODULE_STARTED' && e.module_name==='experiment' && e.payload.iteration===run.iteration_number) && !complete;
 async function stop(){setStopping(true);setError('');try{await api.stop(run.run_id)}catch(e){setError(e instanceof Error?e.message:'无法停止训练');setStopping(false)}}
 return <div className="training-page"><div className="training-header"><h2>训练进度</h2><button className="stop-button" disabled={!active || stopping} onClick={stop}>{stopping?'正在停止…':'停止训练'}</button></div>{error&&<p className="error" role="alert">{error}</p>}
  <div className="training-groups">{(['control','experiment'] as const).map(group=>{const event=lastByGroup(group);const current=Number(event?.payload.current ?? 0),total=Number(event?.payload.total ?? run.preparation_settings?.num_boost_round ?? 0);const result=(run.module_details?.experiment?.output as {group_results?:{group:string;best_iteration:number;best_metrics?:Record<string,number>}[]}|undefined)?.group_results?.find(x=>x.group===group);const metrics=result?.best_metrics ?? (event?.payload.metrics ?? {}) as Record<string,number>;return <article className="training-card" key={group}><div className="prep-row"><strong>{group==='control'?'对照组':'实验组'}</strong><span className="training-round">{result?(run.preparation_settings?.model==='LinearModel'?'训练完成':`最佳${run.preparation_settings?.model==='MLP'?'步数':'轮次'} ${result.best_iteration}`):event?`第 ${current} / ${total} 轮`:'等待训练'}</span></div><div className="progress-track"><div style={{width:`${result?100:total?Math.min(100,current/total*100):0}%`}} /></div><div className="metric-row">{Object.keys(metrics).length?Object.entries(metrics).map(([key,value])=><div key={key}><span>{key.replace('train_', '训练集 ').replace('valid_', '验证集 ')}</span><strong>{Number(value).toPrecision(5)}</strong></div>):<span>暂无训练指标</span>}</div></article>})}</div>
  <div className="training-log"><div className="training-log-head"><h2>执行日志</h2><span>{logs.length} 条</span></div><div className="training-log-body">{logs.length?logs.map(e=><div className="training-log-line" key={e.sequence}><time>{new Date(e.timestamp).toLocaleTimeString('zh-CN')}</time><span>{e.payload.group==='control'?'对照组':e.payload.group==='experiment'?'实验组':'训练'}</span><p>{e.event_type==='TRAINING_PROGRESS'?`第 ${e.payload.current} 轮 · ${Object.entries((e.payload.metrics ?? {}) as Record<string,number>).map(([k,v])=>`${k}: ${Number(v).toPrecision(5)}`).join(' · ')}`:e.message}</p></div>):<p className="training-empty">训练日志将在这里显示。</p>}</div></div>
  <p className="training-footnote">训练指标来自模型的训练集和验证集；尚未计算回测或投资表现。</p>
 </div>;
}
