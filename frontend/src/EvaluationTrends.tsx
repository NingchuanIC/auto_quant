import {comparisonIssues, formatValue, metricValue, type EvaluationRecord} from './evaluationEvidence';

const groups = [{key:'control', label:'对照组', color:'#61758c'}, {key:'experiment', label:'实验组', color:'#007e78'}] as const;

export function EvaluationTrends({records}: {records: EvaluationRecord[]}) {
  if (!records.length) return null;
  const width = Math.max(360, 100 + records.length * 65);
  const x = (i: number) => records.length === 1 ? width / 2 : 60 + i * (width - 90) / (records.length - 1);
  return <section className="assessment-trends" aria-label="评估指标趋势">
    <div className="trend-legend">{groups.map(g => <span key={g.key} style={{color:g.color}}>{g.key === 'control' ? '○' : '●'} {g.label}</span>)}</div>
    <div className="trend-grid">{[{key:'cumulative_return',title:'累计收益',rate:true},{key:'rank_ic',title:'Rank IC',rate:false}].map(m => {
      const values = records.flatMap(r => groups.map(g => metricValue(r[g.key],m.key))).filter((v): v is number => v !== null);
      const min = Math.min(0,...values), max = Math.max(0,...values);
      const y = (v: number) => max === min ? 75 : 129 - 108*(v-min)/(max-min);
      return <figure key={m.key}><figcaption>{m.title}</figcaption>{!values.length ? <p>尚无指标数据</p> :
        <div className="trend-plot"><svg width={width} viewBox={'0 0 '+width+' 165'} role="img" aria-label={m.title+'按评估记录变化'}>
          {[...new Set([max,0,min])].map(v=><g key={v}><line x1="52" x2={width-18} y1={y(v)} y2={y(v)} stroke="#d7e2e7" strokeDasharray="3 4"/>
            <text x="46" y={y(v)+4} textAnchor="end">{m.rate?(100*v).toFixed(1)+'%':v.toFixed(3)}</text></g>)}
          {groups.map(g=>records.map((r,i)=>{
            const v=metricValue(r[g.key],m.key);
            if(v===null)return null;
            const prev=i ? metricValue(records[i-1][g.key],m.key) : null;
            return <g key={g.key+r.artifact.id}>{prev!==null && !comparisonIssues(r,records[i-1]).length &&
              <line x1={x(i-1)} x2={x(i)} y1={y(prev)} y2={y(v)} stroke={g.color} strokeWidth="2" strokeDasharray={g.key==='control'?'5 3':undefined}/>}
              <circle cx={x(i)} cy={y(v)} r={g.key==='control'?5:3} stroke={g.color} strokeWidth="2" fill={g.key==='control'?'white':g.color}>
                <title>{r.artifact.id} · {g.label} {formatValue(v,m.rate)}</title></circle></g>;
          }))}
          {records.map((r,i)=><text key={r.artifact.id} x={x(i)} y="154" textAnchor="middle">轮 {r.round??'？'} · #{i+1}</text>)}
        </svg></div>}</figure>;
    })}</div><small>横轴按评估记录排列。窗口或评估口径不一致时断开连线。</small>
  </section>;
}
