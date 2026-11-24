import {RollingStatus, type RollingCheck} from './RollingStatus';
import {ThresholdDetails, type BasicCheckResult} from './BasicCheck';

type Period = {valid_days?: number | null; mean_rank_ic_a?: number | null;
  mean_rank_ic_b?: number | null; mean_gain?: number | null};
type Interval = {lower: number | null; upper: number | null; valid_days: number; reason?: string | null;
  completed_draws: number; config: {confidence: number; block_length: number; seed: number}};
type RiskEvidence = {walk_forward?: RollingCheck; status: 'unrecorded' | 'routine' | 'diagnosed' | 'insufficient'; evaluation_id: string;
  diagnosis_id: string | null; periods: Partial<Record<'train' | 'validation', Period>>; interval: Interval | null;
  thresholds?: BasicCheckResult['thresholds'] | null; absolute_gain_change?: number | null;
  triggers: string[]; gaps: string[]; conclusion: string; findings: string[]; interpretation: string | null; next_step: string | null};
export type Report = {risk_evidence?: RiskEvidence; window_role?: 'validation' | 'test'; test_window: string;
  summary: string; limitations: string[]; evaluation_warnings: string[];
  findings: {metric: string; control: number | null; experiment: number | null; interpretation: string}[]};

const statusText = {routine: '未触发深入检查', diagnosed: '已完成深入诊断', insufficient: '证据不足', unrecorded: '证据不足'};
const rankFormat = new Intl.NumberFormat('zh-CN', {minimumFractionDigits: 3, maximumFractionDigits: 6});
function points(value?: number | null, signed = false) {
  if (value == null) return '缺失';
  return (value < 0 ? '−' : signed && value > 0 ? '+' : '') + rankFormat.format(Math.abs(value));
}

function RiskSection({risk}: {risk?: RiskEvidence}) {
  if (risk?.walk_forward) return <RollingStatus check={risk.walk_forward}/>;
  const missing = !risk || risk.status === 'unrecorded';
  const ci = risk?.interval;
  return <section aria-label="过拟合风险检查">
    <h3>过拟合风险检查</h3>
    <p><strong>{statusText[risk?.status ?? 'unrecorded']}</strong></p>
    {missing ? <p>该轮未记录此项诊断</p> : <div className="v2-report-table"><table aria-label="逐日 Rank IC 均值">
      <thead><tr><th>时间段</th><th>对照组 A Rank IC</th><th>实验组 B Rank IC</th><th>增益 B−A</th><th>有效天数</th></tr></thead>
      <tbody>{(['train', 'validation'] as const).map(key => {
        const p = risk.periods[key];
        return <tr key={key}><th scope="row">{key === 'train' ? '训练期' : '验证期'}</th>
          <td>{points(p?.mean_rank_ic_a)}</td><td>{points(p?.mean_rank_ic_b)}</td>
          <td>{points(p?.mean_gain, true)}</td><td>{p?.valid_days ?? '缺失'}</td></tr>;
      })}</tbody></table></div>}
    {!missing && risk.absolute_gain_change != null && <p>两期平均增益相差 {points(risk.absolute_gain_change)} 个 Rank IC 点。</p>}
    {risk?.triggers.map(t => <p key={t}>触发原因 · {t}</p>)}
    {risk?.gaps.map(t => <p key={t}>{t}</p>)}
    {ci && <><p><strong>验证期平均增益的 {numberFormat.format(ci.config.confidence * 100)}% 区间</strong>{' '}
      {ci.lower == null || ci.upper == null ? '不可估计' : `[${points(ci.lower, true)}, ${points(ci.upper, true)}]`}</p>
      <p>配对交易日分块抽样 · {ci.valid_days} 个有效日 · 块长 {ci.config.block_length} 日 · 完成 {ci.completed_draws} 次抽样 · 种子 {ci.config.seed}</p></>}
    {ci?.reason && <p>{ci.reason}</p>}
    {risk?.thresholds && <ThresholdDetails thresholds={risk.thresholds} />}
    {risk?.conclusion && <p><strong>{risk.conclusion}</strong></p>}
    {risk?.interpretation && <p>{risk.interpretation}</p>}
    {risk?.findings.length ? <details><summary>诊断依据</summary><ul>{risk.findings.map(f => <li key={f}>{f}</li>)}</ul></details> : null}
    {risk?.next_step && <p>诊断建议 · {risk.next_step}</p>}
    {risk?.evaluation_id && <small>来源评估 {risk.evaluation_id}{risk.diagnosis_id && ` · 诊断 ${risk.diagnosis_id}`}</small>}
  </section>;
}

const measureLabel: Record<string, string> = {ic: 'IC', icir: 'ICIR', rank_ic: 'Rank IC', rank_icir: 'Rank ICIR',
  cumulative_return: '累计收益', annualized_return: '年化收益', max_drawdown: '最大回撤',
  risk_adjusted_return: '收益风险比', excess_information_ratio: '超额信息比率',
  average_turnover: '平均换手率', total_cost: '累计成本', days: '回测交易日'};
const numberFormat = new Intl.NumberFormat('zh-CN', {maximumSignificantDigits: 6});
const percentageFormat = new Intl.NumberFormat('zh-CN', {style: 'percent', maximumFractionDigits: 3});

function reportValue(metric: string, value: number | null) {
  if (value === null) return '—';
  return (/^(cumulative_return|annualized_return|max_drawdown|average_turnover|total_cost)$/.test(metric)
    ? percentageFormat : numberFormat).format(value);
}

export function AnalysisReport({report}: {report: Report}) {
  return <section className="v2-report-card">
    <p className="v2-muted">{report.window_role === 'validation' ? '验证区间' : '测试区间'} {report.test_window}</p><p>{report.summary}</p>
    <div className="v2-report-table"><table>
      <thead><tr><th scope="col">指标</th><th scope="col">对照组</th><th scope="col">实验组</th><th scope="col">分析</th></tr></thead>
      <tbody>{report.findings.map(item => <tr key={item.metric}>
        <th scope="row">{measureLabel[item.metric] ?? item.metric}</th>
        <td>{reportValue(item.metric, item.control)}</td><td>{reportValue(item.metric, item.experiment)}</td><td>{item.interpretation}</td>
      </tr>)}</tbody>
    </table></div>
    <RiskSection risk={report.risk_evidence} />
    <h3>结论边界</h3><ul>{[...new Set([...report.limitations, ...report.evaluation_warnings])].map(item => <li key={item}>{item}</li>)}</ul>
  </section>;
}

