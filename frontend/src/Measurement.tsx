export type MeasurementEstimate = {
  metric: string; mean: number | null; ci95_low: number | null; ci95_high: number | null;
  hac_lag: number | null; days: number; rows: number;
};

const measurementMetrics: Record<string, string> = {
  ic: '线性相关（IC）', rank_ic: '秩相关（Rank IC）', quantile_returns: '分组后续收益',
  high_minus_low: '最高组 − 最低组', high_minus_rest: '最高组 − 其余样本', low_minus_rest: '最低组 − 其余样本',
};
const number = new Intl.NumberFormat('zh-CN', {maximumSignificantDigits: 5});
const percent = new Intl.NumberFormat('zh-CN', {style: 'percent', maximumFractionDigits: 4});
const count = new Intl.NumberFormat('zh-CN');

function format(value: number | null, isReturn: boolean) {
  return value !== null && Number.isFinite(value) ? (isReturn ? percent : number).format(value) : '—';
}

export function MeasurementEstimates({estimates}: {estimates: MeasurementEstimate[]}) {
  return <div className="v2-table-scroll"><table aria-label="测量指标估计"><thead><tr>
    {['指标', '日均估计', '95% 置信区间', '有效日', '有效样本行'].map(label => <th scope="col" key={label}>{label}</th>)}
  </tr></thead><tbody>{estimates.map(item => {
    const isReturn = ['high_minus_low', 'high_minus_rest', 'low_minus_rest'].includes(item.metric);
    return <tr key={item.metric}><th scope="row">{measurementMetrics[item.metric] ?? item.metric}</th>
      <td>{format(item.mean, isReturn)}</td>
      <td>{item.ci95_low == null || item.ci95_high == null ? '—' :
        `${format(item.ci95_low, isReturn)} 至 ${format(item.ci95_high, isReturn)}`}</td>
      <td>{count.format(item.days)}</td><td>{count.format(item.rows)}</td></tr>;
  })}</tbody></table></div>;
}
