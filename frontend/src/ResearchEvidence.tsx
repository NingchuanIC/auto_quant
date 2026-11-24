import {EvaluationTrends} from './EvaluationTrends';
import {useState} from 'react';
import {Button, Modal} from 'antd';
import type {ResearchState} from './researchApi';
import WorkflowDemoArtifact from './WorkflowDemoArtifact';
import {comparisonIssues, designChanges, difference, evaluationRecord, formatValue, measures, metricValue, type EvaluationRecord} from './evaluationEvidence';
import './researchEvidence.css';

const roundName = (n: number | null) => n === null ? '轮次未记录' : '第 ' + n + ' 轮';
const windowName = (r: EvaluationRecord) => [r.start || '未知', r.end || '未知'].join(' 至 ');

export function EvidenceReport({record}: {record: EvaluationRecord}) {
  const r = record;
  const rank = difference(metricValue(r.experiment, 'rank_ic'), metricValue(r.control, 'rank_ic'));
  const gain = difference(metricValue(r.experiment, 'cumulative_return'), metricValue(r.control, 'cumulative_return'));
  function direction(value: number | null) {
    return value === null ? '缺少成对数据' : value === 0 ? '两组相同' : value > 0 ? '实验组较高' : '实验组较低';
  }
  return <section className="research-evidence" aria-label="本次评估证据">
    <h3>本次评估证据</h3>
    {r.hypothesis && <p><strong>研究假设</strong> {r.hypothesis}</p>}
    <p>{roundName(r.round)} · {windowName(r)}{r.model && ' · ' + r.model}</p>
    <p>排序能力（Rank IC）{direction(rank)}，累计收益{direction(gain)}。</p>
    <div className="evidence-scroll" tabIndex={0}><table><caption>同一测试窗口内的组间差值</caption>
      <thead><tr>{['指标','对照组','实验组','实验 − 对照'].map(t => <th key={t}>{t}</th>)}</tr></thead>
      <tbody>{measures.map(m => {
        const a = metricValue(r.experiment,m.key), b = metricValue(r.control,m.key);
        return <tr key={m.key}><th scope="row">{m.label}</th><td>{formatValue(b,m.rate)}</td>
          <td>{formatValue(a,m.rate)}</td><td>{formatValue(difference(a,b),m.rate,true)}</td></tr>;
      })}</tbody></table></div>
    <details><summary>评估来源与实验设置</summary>
      <p>评估产物 <code>{r.artifact.id}</code></p><p>预测标签 <code>{String(r.meta.label_expression ?? '未记录')}</code></p>
      {r.factors.map(f => <p key={f}><code>{f}</code></p>)}
    </details>
  </section>;
}

export function ResearchComparison({state,onInspect}: {state: ResearchState; onInspect: (nodeId: string) => void}) {
  const [open,setOpen] = useState(false);
  const [reference,setReference] = useState('');
  const results = open ? state.artifacts.filter(a => a.type === 'StageEvaluation').map(a => evaluationRecord(state,a))
    .sort((a,b) => (a.round ?? Infinity) - (b.round ?? Infinity)) : [];
  const base = results.find(r => r.artifact.id === reference) ?? results[0];
  const label = (r: EvaluationRecord) => roundName(r.round) + ' · ' + r.artifact.id;
  const missing = [...new Set(state.nodes.map(n => n.iteration).filter((n): n is number => typeof n === 'number'))]
    .filter(n => !results.some(r => r.round === n)).sort((a,b) => a-b);
  return <><Button size="small" onClick={() => setOpen(true)}>迭代汇总</Button>
    <Modal open={open} title="研究迭代汇总" width={980} footer={null} onCancel={() => setOpen(false)}>
      <section className="research-evidence"><h3>{state.session.title || state.session.brief || '本次研究'}</h3>
      {results.length === 0 && <p>尚无评估产物。完成评估后即可在这里对比。</p>}
      {missing.length > 0 && <p>{missing.map(roundName).join('、')}：尚无评估产物。</p>}
      {state.session.workflow_demo ? results.map(r => <div key={r.artifact.id}><h4>{roundName(r.round)} · 模拟数据</h4>
        <WorkflowDemoArtifact artifact={r.artifact}/></div>) : base && <>
        <EvaluationTrends records={results}/>
        {results.length > 1 && <label>比较基准 <select value={base.artifact.id} onChange={e => setReference(e.target.value)}>
          {results.map(r => <option key={r.artifact.id} value={r.artifact.id}>{label(r)}</option>)}</select></label>}
        <div className="evidence-scroll" tabIndex={0}><table><caption>各次评估的实验组结果与相对基准的变化</caption>
          <thead><tr>{['轮次与来源','实验设置',...measures.map(m=>m.label),'比较条件'].map(t=><th key={t}>{t}</th>)}</tr></thead>
          <tbody>{results.map(r => {
            const isBase = r === base;
            const issues = isBase ? [] : comparisonIssues(r,base);
            const changes = isBase ? [] : designChanges(r,base);
            const parent = results.find(item => item.artifact.id === r.parentId);
            return <tr key={r.artifact.id}><th scope="row">{roundName(r.round)}
              <Button type="link" size="small" onClick={() => {setOpen(false);onInspect(r.artifact.node_id);}}>查看评估</Button>
              <small>{r.artifact.id}</small>{parent && <small>来源：{label(parent)}</small>}</th>
              <td>{r.hypothesis || '假设未记录'}<small>{r.model || '模型未记录'} · {windowName(r)}</small>
              {changes.length > 0 && <ul>{changes.map(c => <li key={c}>{c}</li>)}</ul>}
              <details><summary>因子与参数</summary>{r.factors.map(f=><p key={f}>{f}</p>)}
              <pre>{JSON.stringify(r.settings,null,2)}</pre></details></td>
              {measures.map(m => {const v=metricValue(r.experiment,m.key); return <td key={m.key}>{formatValue(v,m.rate)}
                {!isBase && !issues.length && <small>Δ {formatValue(difference(v,metricValue(base.experiment,m.key)),m.rate,true)}</small>}</td>;})}
              <td>{isBase ? '比较基准' : issues.length ? issues.join('、') : '评估口径一致'}</td></tr>;
          })}</tbody></table></div></>}
      </section>
    </Modal></>;
}
