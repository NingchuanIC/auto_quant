import type {ResultProps} from '../result';
import {DataView} from '../../DataView';
import {dateRange, decimal, type Range, type Rule, type Window} from './summary';

type Period = {valid_days: number; low_breadth_days: number; unscorable_days: number;
  mean_rank_ic_a: number | null; mean_rank_ic_b: number | null; mean_gain: number | null};
type ScoredWindow = Window & {train: Period; validation: Period; hit: boolean | null; gap: string;
  recorders: Record<string, unknown>; segments: Record<string, unknown>};
type Report = {
  status: 'stopped' | 'passed' | 'insufficient'; summary: string; source_artifact_ids: string[];
  assessment_window: Range; development_window: Range; windows: ScoredWindow[]; valid_windows: number;
  hits: number; rule: Rule; method: string; limitations: string[];
};

const statusNames = {stopped: '命中停止规则', passed: '未命中停止规则', insufficient: '样本覆盖不足'};

function PeriodSummary({name, period}: {name: string; period: Period}) {
  return <p>{name} · 对照 {decimal(period.mean_rank_ic_a)} · 实验 {decimal(period.mean_rank_ic_b)}
    {' · '}增益 {decimal(period.mean_gain)} · 有效 {period.valid_days} 日
    {' · '}共同标的不足 {period.low_breadth_days} 日 · 其余不可评分 {period.unscorable_days} 日</p>;
}

export default function Result({result}: ResultProps) {
  if (!result) return null;
  const report = result.content as Report;
  return <section aria-label="Walk-forward 过拟合检测结果">
    <p><strong>{statusNames[report.status]}</strong> · 有效窗口 {report.valid_windows}/3 · 命中 {report.hits} 窗</p>
    <p>{report.summary}</p>
    <p>开发验证范围 {dateRange(report.development_window.start, report.development_window.end)}</p>
    {report.windows.map(window => <details key={window.number}>
      <summary>窗口 {window.number} · 样本外 {dateRange(window.score_start, window.score_end)}
        {' · '}{window.hit === null ? '样本不足' : window.hit ? '命中' : '未命中'}</summary>
      <p>扩展训练 {dateRange(window.train_start, window.train_end)} · 评分标签边界 {window.score_label_end}</p>
      <PeriodSummary name="训练期 Rank IC" period={window.train} />
      <PeriodSummary name="样本外 Rank IC" period={window.validation} />
      {window.gap && <p>{window.gap}</p>}
      {!!Object.keys(window.recorders).length && <DataView value={{recorders: window.recorders, segments: window.segments}} />}
    </details>)}
    <details><summary>计算口径、来源与限制</summary>
      <p>{report.method}</p><p>触发测试期 {dateRange(report.assessment_window.start, report.assessment_window.end)}</p>
      <p>每期最少有效交易日 {report.rule.min_valid_days} · 每日最少共同标的 {report.rule.min_shared_instruments}</p>
      <ul>{report.source_artifact_ids.map(id => <li key={id}><code>{id}</code></li>)}</ul>
      <ul>{report.limitations.map(item => <li key={item}>{item}</li>)}</ul>
    </details>
  </section>;
}
