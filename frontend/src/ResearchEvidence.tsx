import {EvaluationTrends, type SummaryRow} from './EvaluationTrends';
import {useState} from 'react';
import {Button, Modal} from 'antd';
import {LineChartOutlined} from '@ant-design/icons';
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

function EvaluationComparison({results, onInspect}: {results: EvaluationRecord[]; onInspect: (nodeId: string) => void}) {
  const [reference,setReference] = useState('');
  const base = results.find(r => r.artifact.id === reference) ?? results[0];
  const label = (r: EvaluationRecord) => roundName(r.round) + ' · ' + r.artifact.id;
  if (!base) return null;
  return <details className="iteration-evidence-details" aria-label="回测证据与比较">
        <summary>回测证据与比较</summary>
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
              <Button type="link" size="small" onClick={() => onInspect(r.artifact.node_id)}>查看评估</Button>
              <small>{r.artifact.id}</small>{parent && <small>来源：{label(parent)}</small>}</th>
              <td>{r.hypothesis || '假设未记录'}<small>{r.model || '模型未记录'} · {windowName(r)}</small>
              {changes.length > 0 && <ul>{changes.map(c => <li key={c}>{c}</li>)}</ul>}
              <details><summary>因子与参数</summary>{r.factors.map(f=><p key={f}>{f}</p>)}
              <pre>{JSON.stringify(r.settings,null,2)}</pre></details></td>
              {measures.map(m => {const v=metricValue(r.experiment,m.key); return <td key={m.key}>{formatValue(v,m.rate)}
                {!isBase && !issues.length && <small>Δ {formatValue(difference(v,metricValue(base.experiment,m.key)),m.rate,true)}</small>}</td>;})}
              <td>{isBase ? '比较基准' : issues.length ? issues.join('、') : '评估口径一致'}</td></tr>;
          })}</tbody></table></div>
  </details>;
}

export function ResearchIterationSummary({state, onInspect}: {state: ResearchState; onInspect: (nodeId: string) => void}) {
  const [open, setOpen] = useState(false);
  const {session} = state;
  const demo = session.workflow_demo;
  const evaluations = open ? state.artifacts
    .filter(artifact => artifact.type === 'StageEvaluation' && (demo || artifact.quality === 'verified'))
    .map(artifact => evaluationRecord(state, artifact))
    .sort((a, b) => (a.round ?? Infinity) - (b.round ?? Infinity)) : [];
  const byRound = new Map(evaluations.map(record => [record.round, record]));
  const reflectionByRound = new Map<number, string>();
  if (open) {
    for (const artifact of state.artifacts) {
      if (artifact.type !== 'StageReflection' || (!demo && artifact.quality !== 'verified')) continue;
      const round = typeof artifact.metadata?.iteration === 'number' ? artifact.metadata.iteration : null;
      const text = typeof artifact.content?.hypothesis_assessment === 'string' && artifact.content.hypothesis_assessment.trim()
        ? artifact.content.hypothesis_assessment.trim()
        : null;
      if (round !== null && text) reflectionByRound.set(round, text);
    }
  }
  const rows: SummaryRow[] = Object.entries(open ? session.iteration_summaries ?? {} : {})
    .map(([key, summary]) => ({round: Number(key), summary, evaluation: byRound.get(Number(key))}))
    .sort((a, b) => a.round - b.round);

  return <><Button size="small" icon={<LineChartOutlined aria-hidden="true" />} aria-haspopup="dialog"
    onClick={() => setOpen(true)}>迭代汇总</Button>
    <Modal open={open} title="研究迭代汇总" width={860} footer={null} onCancel={() => setOpen(false)}>
      {open && <div className="research-evidence iteration-summary">
        {demo && (evaluations.length ? evaluations.map(({artifact, round}) => <section key={artifact.id}>
          <h3>{roundName(round)} · 模拟数据</h3><WorkflowDemoArtifact artifact={artifact} />
        </section>) : <p>模拟回测完成后，可在这里查看结果。</p>)}
        {!demo &&
          <>
            {rows.length > 0 ? <>
              <p>汇总采用每轮最近一次成功回测的实验组测试期指标，以及各轮迭代交接或反思的评价。</p>
              <EvaluationTrends rows={rows} />
              <div className="evidence-scroll" tabIndex={0}>
                <table className="iteration-summary-table">
                  <caption>各轮指标与评价</caption>
                  <thead><tr><th scope="col">轮次</th>{measures.map(metric => <th scope="col" key={metric.key}>{metric.label}</th>)}
                    <th scope="col">本轮评价</th></tr></thead>
                  <tbody>{rows.map(({round, summary}) => <tr key={round}>
                    <th scope="row">{roundName(round)}</th>
                    {measures.map(metric => <td key={metric.key}>{formatValue(summary[metric.key], metric.rate)}</td>)}
                    <td className="iteration-assessment">{summary.assessment ?? reflectionByRound.get(round) ?? '—'}</td>
                  </tr>)}</tbody>
                </table>
              </div>
            </> : <p>完成模型回测或迭代交接后，汇总会显示本轮记录。</p>}
            <EvaluationComparison results={evaluations} onInspect={nodeId => {setOpen(false); onInspect(nodeId);}} />
          </>}
      </div>}
    </Modal></>;
}
