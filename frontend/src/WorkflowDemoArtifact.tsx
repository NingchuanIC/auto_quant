import type {ResearchArtifact} from './researchApi';
import './workbenchDemo.css';

type Comparison = {metric: string; selected_label: string; selected: number; other: number};
type DemoResult = {
  comparison?: Comparison;
  summary: string;
  facts: {label: string; value: string}[];
  formula?: string;
  formula_label?: string;
  rows?: {caption?: string; columns: string[]; values: string[][]};
};

function ComparisonChart({data}: {data: Comparison}) {
  const groups = [[data.selected_label, data.selected], ['其余股票', data.other]] as const;
  const min = Math.min(0, data.selected, data.other);
  const max = Math.max(0, data.selected, data.other);
  const range = max - min || 1;
  const zero = -min / range * 100;
  return <figure className="demo-comparison">
    <figcaption>两组平均{data.metric}</figcaption>
    {groups.map(([label, value]) => <div key={label} className="demo-compare-row">
      <span>{label}</span>
      <div className="demo-compare-track" aria-hidden="true">
        <i className="demo-compare-bar" style={{left: Math.min(zero, (value - min) / range * 100) + '%',
          width: Math.abs(value) / range * 100 + '%'}} />
        <i className="demo-compare-zero" style={{left: zero + '%'}} />
      </div>
      <b>{(value * 100).toFixed(2)}%</b>
    </div>)}
  </figure>;
}

export default function WorkflowDemoArtifact({artifact}: {artifact: ResearchArtifact}) {
  const {summary, facts, formula, formula_label, rows, comparison} = artifact.content as DemoResult;
  return <article className="workbench-demo-result" aria-label="模拟研究结果">
    <p className="workbench-demo-summary">{summary}</p>
    {comparison && <ComparisonChart data={comparison} />}
    {formula && <div className="workbench-demo-formula">
      <span>{formula_label ?? '十日涨幅公式'}</span><code>{formula}</code>
    </div>}
    <dl className="workbench-demo-facts">
      {facts.map(({label, value}) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}
    </dl>
    {rows && <div className="workbench-demo-table" role="region" aria-label="模拟结果明细" tabIndex={0}>
      <table><caption>{rows.caption ?? ({
        StageExperiment: '前三期的模拟交易', StageDiagnostic: '剔除极端窗口前后的收益差', StageEvaluation: '各时段的五日平均收益',
      } as Record<string, string>)[artifact.type] ?? '模拟结果明细'}</caption>
        <thead><tr>{rows.columns.map(label => <th scope="col" key={label}>{label}</th>)}</tr></thead>
        <tbody>{rows.values.map(([label, ...values]) => <tr key={label}>
          <th scope="row">{label}</th>{values.map((value, i) => <td key={rows.columns[i + 1]}>{value}</td>)}
        </tr>)}</tbody>
      </table>
    </div>}
  </article>;
}
