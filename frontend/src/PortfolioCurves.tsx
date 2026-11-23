import {useEffect, useState} from 'react';
import {CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis} from 'recharts';
import type {CurvePoint} from './api';
import {researchApi} from './researchApi';
import {curveStyle} from './theme';

export default function PortfolioCurves({id, artifactId}: {id: string; artifactId: string}) {
  const [series, setSeries] = useState<Record<string, CurvePoint[]>>({});
  const [error, setError] = useState('');
  const [metric, setMetric] = useState<'cumulative_return' | 'drawdown' | 'daily_return'>('cumulative_return');
  useEffect(() => {
    let live = true;
    researchApi.series(id, artifactId).then(rows => { if (live) setSeries(rows); })
      .catch(e => { if (live) setError(e.message); });
    return () => { live = false; };
  }, [id, artifactId]);
  const dates = new Map<string, Record<string, string | number | null>>();
  for (const [group, points] of Object.entries(series)) {
    for (const point of points) {
      const row = dates.get(point.date) ?? {date: point.date};
      row[group] = point[metric];
      dates.set(point.date, row);
    }
  }
  if (error) return <p role="alert">{error}</p>;
  if (dates.size === 0) return <p className="v2-muted">加载组合曲线…</p>;
  return <figure className="v2-chart"><figcaption>
    <select aria-label="组合曲线指标" value={metric} onChange={e => setMetric(e.target.value as typeof metric)}>
      <option value="cumulative_return">累计收益</option><option value="drawdown">回撤</option><option value="daily_return">每日收益</option>
    </select>
  </figcaption><ResponsiveContainer width="100%" height={240}>
    <LineChart data={[...dates.values()].sort((a, b) => String(a.date).localeCompare(String(b.date)))}>
      <CartesianGrid stroke="#e3e3e3" strokeDasharray="2 3" />
      <XAxis dataKey="date" minTickGap={48} tick={{fontSize: 11}} />
      <YAxis tickFormatter={x => `${(x * 100).toFixed(1)}%`} width={60} tick={{fontSize: 11}} />
      <Tooltip formatter={x => `${(Number(x) * 100).toFixed(3)}%`} /><Legend iconType="plainline" iconSize={22} />
      <Line dataKey="control" name="对照组" {...curveStyle.control} dot={false} isAnimationActive={false} />
      <Line dataKey="experiment" name="实验组" {...curveStyle.experiment} dot={false} isAnimationActive={false} />
    </LineChart>
  </ResponsiveContainer></figure>;
}
