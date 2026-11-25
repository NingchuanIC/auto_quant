import {useState} from 'react';
import {InputNumber} from 'antd';
import {ApprovalFrame, type ApprovalProps} from './ApprovalFrame';
import type {ResultProps} from './result';

type Method = 'parameter_sensitivity' | 'marginal_contribution' | 'ablation' | 'robustness'
  | 'statistical_significance' | 'risk_exposure';
type Dates = {start: string; end: string};
type Factor = {key: string; name: string; expression: string};
type Scope = {
  split: 'validation' | 'test'; window: Dates; signal_window: Dates; expected_signal_days: number; pool: string;
  label_horizon_days: number; source_artifact_ids: string[]; min_valid_days: number; min_instruments: number;
  candidates?: Factor[]; baseline?: Factor[]; risk?: 'lagged_volatility' | 'industry_and_size';
};
type Input = Partial<Scope> & {
  scope?: Scope; variants?: {scope: Scope; value: number}[]; parameter?: string; reference_experiment_id?: string;
  factor_name?: string; factor_id?: string;
  windows?: {window: Dates; signal_window: Dates | null}[];
  training?: {preparation: {settings: {model: string; train_start: string; train_end: string}}};
};
type Coverage = {
  available_days: number; available_rows: number; valid_days: number; valid_rows: number;
  observed: Dates | null; excluded_days: Record<string, number>;
};
type Delta = {
  coverage: Coverage; control_ic: number | null; experiment_ic: number | null; ic_delta: number | null;
  control_rank_ic: number | null; experiment_rank_ic: number | null; rank_ic_delta: number | null;
};
type RiskRow = {name: string; expression: string; statistic: 'pearson' | 'correlation_ratio'; coverage: Coverage;
  control_mean: number | null; experiment_mean: number | null; control_mean_abs: number | null;
  experiment_mean_abs: number | null; abs_delta: number | null};
type Report = Scope & {summary: string; status: 'complete' | 'partial' | 'insufficient'; method: string;
  limitations: string[]; sample_sha256: string; dataset_fingerprint: string} & (
  {method_id: 'parameter_sensitivity'; parameter: string; reference_experiment_id: string;
    comparisons: (Delta & {experiment_id: string; value: number; gap_vs_reference: number | null})[]} |
  {method_id: 'marginal_contribution'; comparison: Delta; candidates: Factor[]} |
  {method_id: 'ablation'; comparison: Delta; factor_name: string; factor_id: string;
    recorders: {group: string; recorder_id: string}[]} |
  {method_id: 'robustness'; windows: {window: Dates; signal_window: Dates | null; comparison: Delta}[]} |
  {method_id: 'statistical_significance'; comparison: Delta; bandwidth: number | null; standard_error: number | null;
    ci95: [number, number] | null; p_value: number | null; gap: string | null;
    daily_rank_ic: {date: string; control: number; experiment: number; rows: number}[]} |
  {method_id: 'risk_exposure'; exposures: RiskRow[]}
);

const methods: Record<Method, string> = {
  parameter_sensitivity: '锁定因子、模型、训练与验证样本，只比较指定参数的多个取值。',
  marginal_contribution: '在共同样本上比较基准模型和新增因子后的模型。多个新增因子按整组解释。',
  ablation: '按冻结设置重训全量组和只移除指定因子的对照组，两组在共同验证样本评分。',
  robustness: '将交易日均分为三个连续子窗，剔除各窗越界标签后分别计算配对指标。',
  statistical_significance: '以配对日度 Rank IC 增量为唯一主要指标。双侧 5% 检验，至少 30 个配对日、80% 日历覆盖。',
  risk_exposure: '在共同样本上核查两组模型评分的风险暴露。',
};
const riskNames = {lagged_volatility: '截至前一交易日的 20 日实现波动率', industry_and_size: '有可得时点声明的历史行业与对数总市值'};
const statusNames = {complete: '指标齐全', partial: '部分指标可用', insufficient: '有效证据不足'};
const range = ({start, end}: Dates) => `${start} 至 ${end}`;
const metric = (value: number | null) => value === null ? '—' : value.toFixed(4);

function SampleScope({scope}: {scope: Scope}) {
  return <>
    <p>{scope.split === 'validation' ? '验证期 · 可用于迭代' : '测试期 · 仅评议冻结方案'}
      {' · '}{range(scope.window)} · {scope.pool} · {scope.label_horizon_days} 日标签</p>
    <p>合格信号范围 {range(scope.signal_window)} · {scope.expected_signal_days} 个交易日</p>
    {scope.risk && <p>风险暴露 {riskNames[scope.risk]}</p>}
  </>;
}

function Factors({factors}: {factors: Factor[]}) {
  return <ul>{factors.map(factor => <li key={factor.key}>{factor.name} <code>{factor.expression}</code></li>)}</ul>;
}

export function ExperimentCheckApproval({method, ...props}: ApprovalProps & {method: Method}) {
  const input = props.proposal.preflight.stage_input as Input | undefined;
  const scope = input?.scope ?? input?.variants?.[0]?.scope ?? input as Scope | undefined;
  const settings = input?.training?.preparation.settings;
  const days = Number(props.proposal.parameters.min_valid_days ?? scope?.min_valid_days ?? 10);
  const instruments = Number(props.proposal.parameters.min_instruments ?? scope?.min_instruments ?? 20);
  const [minDays, setDays] = useState<number | null>(days);
  const [minInstruments, setInstruments] = useState<number | null>(instruments);
  return <ApprovalFrame {...props} editLabel="编辑覆盖门槛"
    reset={() => {setDays(days); setInstruments(instruments);}}
    save={scope?.split === 'validation' ? () => {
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
    summary={() => scope?.signal_window && <section aria-label="独立实验检验审批范围">
      <SampleScope scope={scope} />
      <p>{methods[method]}</p>
      <p>至少 {method === 'statistical_significance' ? Math.max(30, days) : days} 个有效交易日，每日至少 {instruments} 个共同标的。</p>
      {input?.variants ? <>
        <p>比较参数 <code>{input.parameter}</code> · 参考实验 <code>{input.reference_experiment_id}</code></p>
        <ul>{input.variants.map(variant => <li key={variant.value}>{variant.value} · <code>{variant.scope.source_artifact_ids[0]}</code></li>)}</ul>
      </> : <p>来源 <code>{scope.source_artifact_ids.join(' · ')}</code></p>}
      {input?.factor_id && <p>移除因子 {input.factor_name} · <code>{input.factor_id}</code></p>}
      {settings && <p>重训 {settings.model} · 训练范围 {settings.train_start} 至 {settings.train_end}</p>}
      {input?.windows && <ol>{input.windows.map(row => <li key={row.window.start}>
        {range(row.window)} · {row.signal_window ? '合格信号 ' + range(row.signal_window) : '无合格信号'}
      </li>)}</ol>}
      {(method === 'ablation' || method === 'marginal_contribution') && scope.candidates && <details>
        <summary>冻结的新增因子及公式</summary><Factors factors={scope.candidates} />
      </details>}
    </section>} />;
}

function SampleCoverage({coverage}: {coverage: Coverage}) {
  return <>
    <p>有效交易日 {coverage.valid_days}/{coverage.available_days} · 共用标的日 {coverage.valid_rows}/{coverage.available_rows}</p>
    {coverage.observed && <p>有效样本 {range(coverage.observed)}</p>}
    {Object.entries(coverage.excluded_days).map(([reason, count]) => <p key={reason}>{reason} · {count} 日</p>)}
  </>;
}

function SignalComparison({row, ablation = false}: {row: Delta; ablation?: boolean}) {
  return <>
    <p>{ablation ? '移除指定因子组 → 全量组' : '基准组 → 实验组'}</p>
    <p>IC {metric(row.control_ic)} → {metric(row.experiment_ic)} · 增量 {metric(row.ic_delta)}</p>
    <p>Rank IC {metric(row.control_rank_ic)} → {metric(row.experiment_rank_ic)} · 增量 {metric(row.rank_ic_delta)}</p>
    <details><summary>有效样本与缺失原因</summary><SampleCoverage coverage={row.coverage} /></details>
  </>;
}

function Details({report}: {report: Report}) {
  switch (report.method_id) {
    case 'parameter_sensitivity':
      return <><p>比较参数 <code>{report.parameter}</code> · 参考实验 <code>{report.reference_experiment_id}</code></p>
        {report.comparisons.map(row => <details key={row.experiment_id}>
          <summary>{row.value} · Rank IC 增量 {metric(row.rank_ic_delta)} · 相对参考 {metric(row.gap_vs_reference)}</summary>
          <p>来源 <code>{row.experiment_id}</code></p><SignalComparison row={row} />
        </details>)}</>;
    case 'marginal_contribution':
      return <><SignalComparison row={report.comparison} /><details><summary>新增因子</summary>
        <Factors factors={report.candidates} /></details></>;
    case 'ablation':
      return <><p>移除因子 {report.factor_name} · <code>{report.factor_id}</code></p><SignalComparison row={report.comparison} ablation />
        <details><summary>重训 Recorder</summary><ul>{report.recorders.map(row =>
          <li key={row.group}>{row.group === 'control' ? '移除指定因子组' : '全量组'} <code>{row.recorder_id}</code></li>)}</ul></details></>;
    case 'robustness':
      return <>{report.windows.map(row => <details key={row.window.start}>
        <summary>{range(row.window)} · Rank IC 增量 {metric(row.comparison.rank_ic_delta)}</summary>
        <p>{row.signal_window ? '合格信号 ' + range(row.signal_window) : '子窗没有标签未越界的信号'}</p>
        <SignalComparison row={row.comparison} />
      </details>)}</>;
    case 'statistical_significance':
      return <>
        {report.ci95 && <p>95% 置信区间 {report.ci95.map(metric).join(' 至 ')} · 双侧 p {report.p_value?.toPrecision(4)}
          {' · '}滞后 {report.bandwidth} 日 · 标准误 {metric(report.standard_error)}</p>}
        {report.gap && <p>{report.gap}</p>}
        <SignalComparison row={report.comparison} />
        {report.daily_rank_ic.length > 0 && <details><summary>逐日配对 Rank IC</summary>
          <table><thead><tr><th>交易日</th><th>基准</th><th>实验</th><th>标的</th></tr></thead>
            <tbody>{report.daily_rank_ic.map(row => <tr key={row.date}><td>{row.date}</td>
              <td>{metric(row.control)}</td><td>{metric(row.experiment)}</td><td>{row.rows}</td></tr>)}</tbody></table>
        </details>}
      </>;
    case 'risk_exposure':
      return <>{report.exposures.map(row => <details key={row.name}>
        <summary>{row.name} · 平均绝对暴露 {metric(row.control_mean_abs)} → {metric(row.experiment_mean_abs)}
          {' · '}变化 {metric(row.abs_delta)}</summary>
        <p>{row.statistic === 'pearson' ? 'Pearson 相关' : '行业相关比 η'}的逐日均值 · 基准 {metric(row.control_mean)}
          {' · '}实验 {metric(row.experiment_mean)}</p>
        <p>风险字段 <code>{row.expression}</code></p><SampleCoverage coverage={row.coverage} />
      </details>)}</>;
  }
}

export default function ExperimentCheckResult({result}: ResultProps) {
  if (!result) return null;
  const report = result.content as Report;
  return <section aria-label="独立实验检验结果">
    <p><strong>{statusNames[report.status]}</strong> · {report.summary}</p>
    <SampleScope scope={report} />
    <Details report={report} />
    <details><summary>计算口径、来源与限制</summary>
      <p>{report.method}</p>
      <p>审批门槛 {report.min_valid_days} 日 · 每日 {report.min_instruments} 个共同标的</p>
      <ul>{report.source_artifact_ids.map(id => <li key={id}><code>{id}</code></li>)}</ul>
      <p>行情指纹 <code>{report.dataset_fingerprint}</code></p>
      <p>计算样本摘要 <code>{report.sample_sha256}</code></p>
      <ul>{report.limitations.map(item => <li key={item}>{item}</li>)}</ul>
    </details>
  </section>;
}
