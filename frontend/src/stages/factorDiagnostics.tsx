import {useState} from 'react';
import {InputNumber} from 'antd';
import {ApprovalFrame, type ApprovalProps} from './ApprovalFrame';
import type {ResultProps} from './result';

type Range = {start: string; end: string};
type Factor = {key: string; name: string; expression: string};
type Risk = 'lagged_volatility' | 'industry_and_size';
type Scope = {
  source_artifact_ids: string[]; split: 'validation' | 'test'; window: Range; signal_window: Range;
  pool: string; label_horizon_days: number; min_valid_days: number; min_instruments: number; expected_signal_days: number; risk?: Risk;
};
type Input = Scope & {baseline: Factor[]; candidates: Factor[]; fields: string[]};
type Coverage = {
  available_days: number; available_rows: number; valid_days: number; valid_rows: number;
  observed: Range | null; excluded_days: Record<string, number>;
};
type Pair = {
  candidate: Factor; baseline: Factor; coverage: Coverage;
  mean_daily_value_rank_correlation: number | null; daily_ic_correlation: number | null;
  forward_spread_correlation: number | null; gaps: string[];
};
type Metrics = {ic: number; rank_ic: number; max_abs_exposure: number};
type Residual = {
  factor: Factor; coverage: Coverage; before: Metrics | null; after: Metrics | null;
  ic_delta: number | null; rank_ic_delta: number | null; mean_explained_variance: number | null;
  dependent_control_days: number; gap: string | null;
};
type Report = Scope & {
  status: 'complete' | 'partial' | 'insufficient'; summary: string; method: string; limitations: string[];
  sample_sha256: string; dataset_fingerprint: string;
} & ({method_id: 'factor_correlation'; comparisons: Pair[]} |
  {method_id: 'orthogonalization' | 'neutralization'; comparisons: Residual[]; controls: Factor[]});

const riskNames = {lagged_volatility: '滞后 20 日实现波动率', industry_and_size: '历史行业与对数总市值'};
const statusNames = {complete: '指标齐全', partial: '部分指标可用', insufficient: '有效证据不足'};
const range = ({start, end}: Range) => `${start} 至 ${end}`;
const number = (value: number | null | undefined) => value == null ? '—' : value.toFixed(4);

function SampleScope({input}: {input: Scope}) {
  return <>
    <p>{input.split === 'validation' ? '验证期 · 可用于迭代' : '测试期 · 仅评议冻结方案'}
      {' · '}{range(input.window)} · {input.pool} · {input.label_horizon_days} 日标签</p>
    <p>剔除边界标签后的信号范围 {range(input.signal_window)} · 日历共 {input.expected_signal_days} 日</p>
    {input.risk && <p>风险暴露 {riskNames[input.risk]}</p>}
  </>;
}

function Factors({factors}: {factors: Factor[]}) {
  return <ul>{factors.map(factor => <li key={factor.key}>{factor.name} <code>{factor.expression}</code></li>)}</ul>;
}

export function DiagnosticApproval({method, ...props}: ApprovalProps & {method: Report['method_id']}) {
  const input = props.proposal.preflight.stage_input as Input | undefined;
  const days = input?.min_valid_days ?? 10;
  const instruments = input?.min_instruments ?? 20;
  const [minDays, setDays] = useState<number | null>(days);
  const [minInstruments, setInstruments] = useState<number | null>(instruments);
  const editable = input?.split === 'validation';
  const context = {
    factor_correlation: '逐对比较两个因子的排序、逐日 IC 和理论分组收益。分组收益使用同日上下两端的前瞻标签。',
    orthogonalization: '以冻结的全部基准因子为回归项，在共同样本上核对处理前后的信号和线性暴露。',
    neutralization: '以显示的风险暴露为回归项，在共同样本上核对处理前后的信号和线性暴露。',
  };
  return <ApprovalFrame {...props} editLabel="编辑覆盖门槛"
    reset={() => {setDays(days); setInstruments(instruments);}}
    save={editable ? () => {
      if (minDays == null || !Number.isInteger(minDays) || minDays < 5 || minDays > 120 ||
          minInstruments == null || !Number.isInteger(minInstruments) || minInstruments < 5 || minInstruments > 3000) {
        throw new Error('有效交易日须为 5–120 的整数，每日标的数须为 5–3000 的整数。');
      }
      return {...props.proposal.parameters, min_valid_days: minDays, min_instruments: minInstruments};
    } : undefined}
    fields={() => <fieldset>
      <label>最少有效交易日 <InputNumber aria-label="最少有效交易日" min={5} max={120}
        precision={0} value={minDays} onChange={setDays} /></label>
      <label>每日最少共同标的 <InputNumber aria-label="每日最少共同标的" min={5} max={3000}
        precision={0} value={minInstruments} onChange={setInstruments} /></label>
    </fieldset>}
    summary={() => input?.signal_window && <section aria-label="因子分析审批范围">
      <SampleScope input={input} />
      <p>{context[method]}</p>
      <p>至少 {days} 个有效交易日，每日至少 {instruments} 个共同标的。</p>
      <p>来源实验 <code>{input.source_artifact_ids[0]}</code>
        {input.source_artifact_ids[1] && <> · 直接回测 <code>{input.source_artifact_ids[1]}</code></>}</p>
      {input.risk === 'industry_and_size' && <p>行业和总市值按日期与标的对齐，须有信号日收盘时点的可得性声明。</p>}
      <details><summary>因子公式与行情字段</summary>
        <p>新增因子</p><Factors factors={input.candidates} />
        {method !== 'neutralization' && <><p>基准因子</p><Factors factors={input.baseline} /></>}
        <p>读取字段 {input.fields.join('、')}</p>
      </details>
    </section>} />;
}

function SampleCoverage({coverage}: {coverage: Coverage}) {
  return <>
    <p>配对有效 {coverage.valid_days}/{coverage.available_days} 个 Recorder 信号日 ·
      {' '}{coverage.valid_rows}/{coverage.available_rows} 条标的日观测</p>
    {coverage.observed && <p>实际有效日期 {range(coverage.observed)}</p>}
    {Object.entries(coverage.excluded_days).map(([reason, count]) => <p key={reason}>{reason} · {count} 日</p>)}
  </>;
}

function PairResult({row}: {row: Pair}) {
  return <details>
    <summary>{row.candidate.name} × {row.baseline.name} · 因子值 {number(row.mean_daily_value_rank_correlation)}
      {' · '}IC {number(row.daily_ic_correlation)} · 理论分组收益 {number(row.forward_spread_correlation)}</summary>
    <Factors factors={[row.candidate, row.baseline]} />
    <SampleCoverage coverage={row.coverage} />
    {row.gaps.map(gap => <p key={gap}>{gap}</p>)}
  </details>;
}

function ResidualResult({row}: {row: Residual}) {
  return <details>
    <summary>{row.factor.name} · Rank IC {number(row.before?.rank_ic)} → {number(row.after?.rank_ic)}
      {' · '}最大绝对暴露 {number(row.before?.max_abs_exposure)} → {number(row.after?.max_abs_exposure)}</summary>
    <Factors factors={[row.factor]} />
    {row.before && row.after && <p>IC {number(row.before.ic)} → {number(row.after.ic)} ·
      {' '}IC 差 {number(row.ic_delta)} · Rank IC 差 {number(row.rank_ic_delta)} ·
      {' '}平均解释方差比例 {number(row.mean_explained_variance)}</p>}
    {row.after && <p>残差最大绝对暴露 {row.after.max_abs_exposure.toExponential(3)}</p>}
    {row.dependent_control_days > 0 && <p>存在常量或线性相关回归项 · {row.dependent_control_days} 日</p>}
    <SampleCoverage coverage={row.coverage} />
    {row.gap && <p>{row.gap}</p>}
  </details>;
}

export default function DiagnosticResult({result}: ResultProps) {
  if (!result) return null;
  const report = result.content as Report;
  return <section aria-label="独立因子分析结果">
    <p><strong>{statusNames[report.status]}</strong> · {report.summary}</p>
    <SampleScope input={report} />
    {report.method_id === 'factor_correlation'
      ? report.comparisons.map(row => <PairResult key={`${row.candidate.key}-${row.baseline.key}`} row={row} />)
      : report.comparisons.map(row => <ResidualResult key={row.factor.key} row={row} />)}
    <details><summary>计算口径、来源与限制</summary>
      <p>{report.method}</p>
      {report.method_id !== 'factor_correlation' && <Factors factors={report.controls} />}
      <p>审批门槛 {report.min_valid_days} 日 · 每日 {report.min_instruments} 个共同标的</p>
      <ul>{report.source_artifact_ids.map(id => <li key={id}><code>{id}</code></li>)}</ul>
      <p>行情指纹 <code>{report.dataset_fingerprint}</code></p>
      <p>计算样本摘要 <code>{report.sample_sha256}</code></p>
      <ul>{report.limitations.map(item => <li key={item}>{item}</li>)}</ul>
    </details>
  </section>;
}
