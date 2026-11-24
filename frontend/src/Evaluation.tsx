import {useEffect,useMemo,useState} from 'react';
import {ResponsiveContainer,LineChart,Line,CartesianGrid,XAxis,YAxis,Tooltip,Legend} from 'recharts';
import {api,type CurvePoint,type Run} from './api';
import {curveStyle} from './theme';

type Group={group:string;metrics:Record<string,number|null>};
type Result={groups:Group[];warnings:string[];metadata:{benchmark:string;method:string;test_start?:string;test_end?:string;market?:string;label?:string}};
const metrics:[string,string,boolean][]=[['cumulative_return','累计收益',true],['annualized_return','年化收益',true],['max_drawdown','最大回撤',true],['risk_adjusted_return','收益风险比',false],['excess_information_ratio','超额信息比率',false],['ic','IC',false],['icir','ICIR',false],['rank_ic','Rank IC',false],['rank_icir','Rank ICIR',false],['average_turnover','平均换手率',true],['total_cost','累计成本（算术和）',true],['days','回测交易日',false]];
const fmt=(v:unknown,pct=false)=> typeof v==='number' && Number.isFinite(v) ? pct?`${(v*100).toFixed(2)}%`:v.toFixed(3) : '—';
type Row={date:string;control?:CurvePoint;experiment?:CurvePoint};
export function Evaluation({run,running,loadSeries=api.series}:{run:Run;running:boolean;loadSeries?:typeof api.series}){
 const [series,setSeries]=useState<Record<string,CurvePoint[]>|null>(null),[error,setError]=useState('');
 const result=run.module_details?.evaluation?.output as Result|undefined;
 useEffect(()=>{setSeries(null);setError('');if(!result?.groups?.length)return;let live=true;loadSeries(run.run_id,run.iteration_number).then(x=>{if(live)setSeries(x)}).catch(()=>{if(live)setError('回测曲线暂时无法读取。')});return()=>{live=false}},[run.run_id,run.iteration_number,!!result?.groups?.length,loadSeries]);
 const rows=useMemo(()=>{const map=new Map<string,Row>();for(const group of ['control','experiment'] as const)for(const p of series?.[group]??[]){const row=map.get(p.date)??{date:p.date}; row[group]=p;map.set(p.date,row)}return [...map.values()].sort((a,b)=>a.date.localeCompare(b.date))},[series]);
 if(!result)return <div className="waiting-card"><span>◷</span><h3>{running?'正在回测':'等待回测结果'}</h3><p>Qlib 完成信号分析与回测后，结果会显示在这里。</p></div>;
 function chart(title: string, key: keyof CurvePoint, benchmark = false) {
   return <div className="chart-card"><h3>{title}</h3><div className="chart-wrap">
     <ResponsiveContainer width="100%" height={250}>
       <LineChart data={rows} margin={{top: 10, right: 15, bottom: 5, left: 5}}>
         <CartesianGrid stroke="#e3e3e3" strokeDasharray="3 4" />
         <XAxis dataKey="date" tick={{fontSize: 11, fill: '#616161'}} minTickGap={40} />
         <YAxis tick={{fontSize: 11, fill: '#616161'}} tickFormatter={v => `${(Number(v) * 100).toFixed(0)}%`} />
         <Tooltip formatter={value => fmt(value, true)} labelFormatter={v => `日期：${v}`} />
         <Legend iconType="plainline" iconSize={22} />
         <Line type="monotone" dataKey={`experiment.${key}`} name="实验组" {...curveStyle.experiment} dot={false} isAnimationActive={false} />
         <Line type="monotone" dataKey={`control.${key}`} name="对照组" {...curveStyle.control} dot={false} isAnimationActive={false} />
         {benchmark && <Line type="monotone" dataKey="control.benchmark_return" name="基准" {...curveStyle.benchmark} dot={false} isAnimationActive={false} />}
       </LineChart>
     </ResponsiveContainer>
   </div></div>;
 }
 const control = result.groups.find(item => item.group === 'control')?.metrics;
 const experiment = result.groups.find(item => item.group === 'experiment')?.metrics;
 const {metadata} = result;
 return <div className="evaluation-page">
   <div className="factor-heading"><div>
     <h2>{run.asset_type === 'future' ? '期货研究性收益模拟' : '回测表现'}</h2>
     <p>{[metadata.test_start && metadata.test_end && `测试区间 ${metadata.test_start} 至 ${metadata.test_end}`,
       metadata.market, metadata.benchmark && `基准 ${metadata.benchmark}`].filter(Boolean).join(' · ')}</p>
     {metadata.label && <p>{metadata.label}</p>}
   </div></div>
   <div className="lab-evaluation-table"><table aria-label="实验组与对照组指标对比">
     <thead><tr><th scope="col">指标</th><th scope="col">对照组</th><th scope="col">实验组</th><th scope="col">实验 − 对照</th></tr></thead>
     <tbody>{metrics.map(([key, label, pct]) => {
       const before = control?.[key], after = experiment?.[key];
       const delta = typeof before === 'number' && Number.isFinite(before) && typeof after === 'number' && Number.isFinite(after) ? after - before : null;
       const formatValue = (value: number | null | undefined) => key === 'days' && typeof value === 'number' ? String(value) : fmt(value, pct);
       return <tr key={key}><th scope="row">{label}</th><td>{formatValue(before)}</td><td>{formatValue(after)}</td>
         <td>{delta === null ? '—' : `${delta > 0 ? '+' : ''}${pct ? (delta * 100).toFixed(2) + ' 个百分点' : formatValue(delta)}`}</td></tr>;
     })}</tbody>
   </table></div>
   {error && <p className="error">{error}</p>}
   {rows.length > 0 && <div className="charts">
     {chart(run.asset_type === 'future' ? '累计模拟收益（未计成本）' : '累计收益（扣交易成本）','cumulative_return',run.asset_type !== 'future')}
     {run.asset_type !== 'future' && chart('累计相对基准收益','relative_return')}
     {chart('回撤','drawdown')}{chart(run.asset_type === 'future' ? '每日模拟收益（未计成本）' : '每日收益（扣交易成本）','daily_return')}
   </div>}
   <div className="evaluation-note"><p>{metadata.method}</p>{result.warnings.map(x => <p key={x}>{x}</p>)}
     {run.asset_type !== 'future' && <p>收益风险比使用 Qlib 复利模式，超额信息比率按算术超额收益计算。相对基准曲线显示两条累计收益曲线之差。</p>}
   </div>
 </div>;
}
