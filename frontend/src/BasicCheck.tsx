type Period = {valid_days: number; mean_rank_ic_a: number | null; mean_rank_ic_b: number | null; mean_gain: number | null};
type Reason = {message: string};
export type BasicCheckResult = {
  status: 'routine' | 'needs_diagnosis' | 'insufficient_evidence';
  periods: {train: Period; validation: Period};
  absolute_gain_change: number | null;
  thresholds: {min_valid_days: number; min_shared_instruments: number; positive_train_gain: number;
    negligible_validation_gain: number; large_gain_drop: number; high_validation_gain: number; high_cumulative_return: number};
  triggers: Reason[]; evidence_gaps: Reason[];
};
const classification = {routine: '常规', needs_diagnosis: '需要诊断', insufficient_evidence: '证据不足'};
const points = (value: number | null) => value === null ? '—' : value.toFixed(4);

export function BasicCheck({check}: {check: BasicCheckResult}) {
  const t = check.thresholds;
  return <section className="evaluation-card" aria-label="过拟合基础检查">
    <h3>过拟合基础检查 · {classification[check.status]}</h3>
    <div className="v2-report-table"><table>
      <thead><tr><th>时间段</th><th>有效天数</th><th>A 平均 Rank IC</th><th>B 平均 Rank IC</th><th>平均增益 B−A</th></tr></thead>
      <tbody>{(['train', 'validation'] as const).map(split => {
        const p = check.periods[split];
        return <tr key={split}><th>{split === 'train' ? '训练期' : '验证期'}</th><td>{p.valid_days}</td>
          <td>{points(p.mean_rank_ic_a)}</td><td>{points(p.mean_rank_ic_b)}</td><td>{points(p.mean_gain)}</td></tr>;
      })}</tbody>
    </table></div>
    <p>两期平均增益的绝对差值 {points(check.absolute_gain_change)} 个 Rank IC 点</p>
    {check.status === 'routine' && <p>样本达到要求，未触发异常规则，可直接生成报告。</p>}
    {[...check.evidence_gaps, ...check.triggers].map(reason => <p key={reason.message}>{reason.message}</p>)}
    <ThresholdDetails thresholds={t} />
  </section>;
}

export function ThresholdDetails({thresholds: t}: {thresholds: BasicCheckResult['thresholds']}) {
  return <details><summary>本轮检查阈值（开发默认值，待校准）</summary>
      <p>每期至少 {t.min_valid_days} 个有效日，每天至少 {t.min_shared_instruments} 个共同有效标的；各有效日等权。</p>
      <p>Rank IC 增益以点计。明显为正 ≥ {t.positive_train_gain}，接近零为 0 至 {t.negligible_validation_gain}，
        明显下降 ≥ {t.large_gain_drop}，验证增益异常高 ≥ {t.high_validation_gain}。</p>
      <p>A 或 B 组验证期累计收益 ≥ {(100 * t.high_cumulative_return).toFixed(1)}% 时触发收益检查。</p>
    </details>;
}
