export type MeasurementEstimate = {
  metric: string; mean: number | null; ci95_low: number | null; ci95_high: number | null;
  hac_lag: number | null; days: number; rows: number;
};

export type Measurement = {
  factor_id: string; expression: string; pool: string; label_horizon_days: number; label_expression: string;
  window: {start: string; end: string}; sample: 'validation' | 'test'; instrument_limit: number | null;
  metrics: string[]; quantiles: number | null;
  statistics: {
    signal_window: {start: string | null; end: string | null}; signal_days: number;
    universe_rows: number; signal_rows: number; paired_rows: number; instruments: number;
    estimates: MeasurementEstimate[];
    groups: {group: number; mean_return: number | null; days: number; rows: number; assigned_rows: number}[];
    limitations: string[]; sample_fingerprint: string;
  };
};

export const measurementMetrics: Record<string, string> = {
  ic: '线性相关（IC）', rank_ic: '秩相关（Rank IC）', quantile_returns: '分组后续收益',
  high_minus_low: '最高组 − 最低组', high_minus_rest: '最高组 − 其余样本', low_minus_rest: '最低组 − 其余样本',
};
export function MeasurementSettings({value, disabled, onChange}: {
  value: Record<string, unknown>; disabled: boolean; onChange: (next: Record<string, unknown>) => void;
}) {
  const metrics = Array.isArray(value.metrics) ? value.metrics.filter((key): key is string => typeof key === 'string') : [];
  function setMetrics(key: string, selected: boolean) {
    const nextMetrics = selected ? [...metrics, key] : metrics.filter(item => item !== key);
    const next: Record<string, unknown> = {...value, metrics: nextMetrics};
    if (!nextMetrics.some(metric => metric === 'quantile_returns' || metric === 'low_minus_rest')) delete next.quantiles;
    onChange(next);
  }
  return <fieldset className="lab-measurement-settings" disabled={disabled}><legend>测量设置</legend>
    <label>因子 ID<input value={String(value.factor_id ?? '')} placeholder="单一因子可留空"
      onChange={e => onChange({...value, factor_id: e.target.value || undefined})} /></label>
    <label>样本区间<select value={String(value.sample ?? '')} onChange={e => onChange({...value, sample: e.target.value})}>
      <option value="validation">验证集</option><option value="test">测试集</option>
    </select></label>
    <fieldset><legend>测量指标</legend>
      {['ic', 'rank_ic', 'quantile_returns', 'low_minus_rest'].map(key => <label key={key}>
        <input type="checkbox" checked={metrics.includes(key)} onChange={e => setMetrics(key, e.target.checked)} />
        {measurementMetrics[key]}</label>)}
    </fieldset>
    {metrics.some(metric => metric === 'quantile_returns' || metric === 'low_minus_rest') && <label>分组数<input type="number" min={2} max={10} step={1}
      value={typeof value.quantiles === 'number' ? value.quantiles : ''}
      onChange={e => onChange({...value, quantiles: e.target.value === '' ? null : Number(e.target.value)})} /></label>}
  </fieldset>;
}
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

export function MeasurementResult({result}: {result: Measurement}) {
  const stats = result.statistics;
  return <div className="lab-measurement">
    <section aria-label="测量设置">
      <dl className="lab-measurement-design">
        <div><dt>测量因子</dt><dd>{result.factor_id}<code>{result.expression}</code></dd></div>
        <div><dt>后续收益</dt><dd>信号后第 1 个交易日收盘至第 {result.label_horizon_days + 1} 个交易日收盘（{result.label_horizon_days} 日）
          <code>{result.label_expression}</code></dd></div>
        <div><dt>样本区间</dt><dd>{result.sample === 'test' ? '测试集' : '验证集'} · {result.window.start} 至 {result.window.end}</dd></div>
        <div><dt>标的池</dt><dd>{result.pool}{result.instrument_limit != null && ` · 最多 ${count.format(result.instrument_limit)} 个标的`}</dd></div>
        <div><dt>所选指标</dt><dd>{result.metrics.map(key => measurementMetrics[key] ?? key).join('、')}
          {result.quantiles != null && ` · ${result.quantiles} 组`}</dd></div>
      </dl>
    </section>
    <section aria-label="测量结果"><h3>测量结果</h3>
      <MeasurementEstimates estimates={stats.estimates} />
    </section>
    {!!stats.groups.length && <section><h3>按因子值分组</h3>
      <div className="v2-table-scroll"><table aria-label="分组后续收益"><thead><tr>
        {['因子值分组', '日均收益', '有效日', '有效收益行', '分入样本行'].map(label => <th scope="col" key={label}>{label}</th>)}
      </tr></thead><tbody>{stats.groups.map(group => <tr key={group.group}>
        <th scope="row">第 {group.group} 组{group.group === 1 ? ' · 最低' : group.group === result.quantiles ? ' · 最高' : ''}</th>
        <td>{format(group.mean_return, true)}</td><td>{count.format(group.days)}</td>
        <td>{count.format(group.rows)}</td><td>{count.format(group.assigned_rows)}</td>
      </tr>)}</tbody></table></div>
    </section>}
    <section><h3>样本覆盖</h3>
      <p>{count.format(stats.instruments)} 个标的 · {count.format(stats.signal_days)} 个可用信号日
        {stats.signal_window.start && stats.signal_window.end && `（${stats.signal_window.start} 至 ${stats.signal_window.end}）`}</p>
      <dl className="lab-measurement-counts">{([
        ['标的池样本行', stats.universe_rows], ['有效因子行', stats.signal_rows], ['因子与收益配对行', stats.paired_rows],
      ] as const).map(([label, n]) => <div key={label}><dt>{label}</dt><dd>{count.format(n)}</dd></div>)}</dl>
    </section>
    {!!stats.limitations.length && <section><h3>解释边界</h3><ul>{stats.limitations.map((item, i) => <li key={i}>{item}</li>)}</ul></section>}
    <details className="v2-disclosure"><summary>统计参数与样本指纹</summary><div>
      {stats.estimates.filter(item => item.hac_lag != null).map(item =>
        <p key={item.metric}>{measurementMetrics[item.metric] ?? item.metric} · HAC 滞后 {item.hac_lag}</p>)}
      <code>{stats.sample_fingerprint}</code>
    </div></details>
  </div>;
}
