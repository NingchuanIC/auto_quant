import {type ResultProps} from '../result';
type Handoff = {completed_iteration: number; next_hypothesis: string; assessment?: string | null;
  factors: {factor_id: string; factor_name: string; qlib_expression: string}[]};

export default function Result(props: ResultProps) {
  const {result} = props;
  if (!result) return null;
  const handoff = result.content as Handoff;
  return <section className="v2-handoff-card">
    <h3>第 {handoff.completed_iteration} 轮收尾</h3>
    {handoff.assessment && <section><h4>本轮评价</h4><p className="v2-message-text">{handoff.assessment}</p></section>}
    <p>以下 Qlib 表达式将作为第 {handoff.completed_iteration + 1} 轮「研究假设」的输入。</p>
    {handoff.factors.map(factor => <div key={factor.factor_id}><strong>{factor.factor_name}</strong>
      <pre><code>{factor.qlib_expression}</code></pre></div>)}
    <details className="v2-disclosure"><summary>下一轮假设</summary><p className="v2-message-text">{handoff.next_hypothesis}</p></details>
  </section>;
}
