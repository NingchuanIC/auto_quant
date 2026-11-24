import {useState} from 'react';
import type {IterationSummary} from './researchApi';
import {comparisonIssues, formatValue, measures, type EvaluationRecord} from './evaluationEvidence';

export type SummaryRow = {round: number; summary: IterationSummary; evaluation?: EvaluationRecord};

function scopeChange(previous: SummaryRow, current: SummaryRow) {
  const a = previous.evaluation;
  const b = current.evaluation;
  if (!a || !b || !comparisonIssues(a, b).length) return null;
  return a.start !== b.start || a.end !== b.end ? '换窗' : '口径变化';
}

export function EvaluationTrends({rows}: {rows: SummaryRow[]}) {
  const [selected, setSelected] = useState<(typeof measures)[number]['key']>('rank_ic');
  const available = measures.filter(metric => rows.some(row => row.summary[metric.key] !== null));
  const active = available.find(metric => metric.key === selected) ?? available[0];
  if (!active) return null;

  const points = rows.map(({summary}) => summary[active.key]);
  const values = points.filter((value): value is number => value !== null);
  const width = Math.max(420, 100 + rows.length * 72);
  const min = Math.min(0, ...values);
  const max = Math.max(0, ...values);
  const x = (index: number) => rows.length === 1 ? width / 2 : 78 + index * (width - 110) / (rows.length - 1);
  const y = (value: number) => max === min ? 77 : 130 - 106 * (value - min) / (max - min);
  const changes = rows.map((row, index) => index ? scopeChange(rows[index - 1], row) : null);

  return <section className="assessment-trends" aria-label="迭代指标趋势">
    <label className="trend-picker">趋势指标
      <select value={active.key} onChange={event => {
        const metric = available.find(item => item.key === event.target.value);
        if (metric) setSelected(metric.key);
      }}>
        {available.map(metric => <option key={metric.key} value={metric.key}>{metric.label}</option>)}
      </select>
    </label>
    <div className="trend-plot" tabIndex={0}>
      <svg width={width} height="164" viewBox={`0 0 ${width} 164`} role="img" aria-label={`${active.label}按研究轮次变化`}>
        {[...new Set([max, 0, min])].map(value => <g key={value} className="trend-guide">
          <line x1="65" x2={width - 18} y1={y(value)} y2={y(value)} />
          <text x="59" y={y(value) + 4} textAnchor="end">{formatValue(value, active.rate)}</text>
        </g>)}
        {changes.map((change, index) => {
          if (!change) return null;
          const midpoint = (x(index - 1) + x(index)) / 2;
          return <g key={rows[index].round} className="trend-scope">
            <line x1={midpoint} x2={midpoint} y1="18" y2="135" />
            <text x={midpoint} y="13" textAnchor="middle">{change}</text>
          </g>;
        })}
        {rows.map(({round}, index) => {
          const value = points[index];
          const previous = points[index - 1];
          return <g key={round}>
            {previous != null && value !== null && !changes[index] && round === rows[index - 1].round + 1 &&
              <line className="trend-line" x1={x(index - 1)} x2={x(index)} y1={y(previous)} y2={y(value)} />}
            {value !== null && <circle className="trend-point" cx={x(index)} cy={y(value)} r="4">
              <title>第 {round} 轮 · {active.label} {formatValue(value, active.rate)}</title>
            </circle>}
            <text x={x(index)} y="154" textAnchor="middle">第 {round} 轮</text>
          </g>;
        })}
      </svg>
    </div>
    <small>缺少指标、轮次不连续或回测比较条件变化时，折线断开。</small>
  </section>;
}
