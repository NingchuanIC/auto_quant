import {useState} from 'react';
import {InputNumber} from 'antd';
import {ApprovalFrame, type ApprovalProps} from '../ApprovalFrame';
import {dateRange, metricNames, metricValue, type Range, type Rule, type Trigger, type Window} from './summary';

type Input = {
  evaluation_id: string; experiment_id: string; assessment_window: Range;
  experiment: {preparation: {settings: {
    model: string; market: string; label_horizon_days?: number; train_start: string; valid_end: string;
  }}};
  windows: Window[]; calendar_gap: string; rule: Rule; trigger: Trigger[];
};

export default function Approval(props: ApprovalProps) {
  const input = props.proposal.preflight.stage_input as Input | undefined;
  const days = Number(props.proposal.parameters.min_valid_days ?? input?.rule?.min_valid_days ?? 10);
  const instruments = Number(props.proposal.parameters.min_shared_instruments ?? input?.rule?.min_shared_instruments ?? 5);
  const [minDays, setDays] = useState<number | null>(days);
  const [minInstruments, setInstruments] = useState<number | null>(instruments);
  const settings = input?.experiment?.preparation.settings;
  return <ApprovalFrame {...props} editLabel="编辑覆盖门槛"
    reset={() => {setDays(days); setInstruments(instruments);}}
    save={() => {
      if (minDays == null || !Number.isInteger(minDays) || minDays < 5 || minDays > 60 ||
          minInstruments == null || !Number.isInteger(minInstruments) || minInstruments < 3 || minInstruments > 100) {
        throw new Error('有效交易日须为 5–60 的整数，共同标的须为 3–100 的整数。');
      }
      return {min_valid_days: minDays, min_shared_instruments: minInstruments};
    }}
    fields={() => <fieldset>
      <label>每期最少有效交易日 <InputNumber aria-label="每期最少有效交易日"
        min={5} max={60} precision={0} value={minDays} onChange={setDays} /></label>
      <label>每日最少共同标的 <InputNumber aria-label="每日最少共同标的"
        min={3} max={100} precision={0} value={minInstruments} onChange={setInstruments} /></label>
    </fieldset>}
    summary={() => input?.rule && <section aria-label="滚动验证审批范围">
      <p>来源回测 <code>{input.evaluation_id}</code> · 来源实验 <code>{input.experiment_id}</code></p>
      <p>测试期仅作触发评议 {dateRange(input.assessment_window.start, input.assessment_window.end)}</p>
      <ul>{input.trigger.map(row => <li key={row.metric}>{metricNames[row.metric]} · 对照 {metricValue(row.metric, row.control)}
        {' · '}实验 {metricValue(row.metric, row.experiment)}</li>)}</ul>
      {settings && <p>开发期 {dateRange(settings.train_start, settings.valid_end)} · {settings.model} · {settings.market}
        {' · '}{settings.label_horizon_days ?? 1} 日收益标签</p>}
      {input.calendar_gap && <p>{input.calendar_gap}</p>}
      {!!input.windows.length && <ol>{input.windows.map(window => <li key={window.number}>
        训练 {dateRange(window.train_start, window.train_end)} · 样本外评分 {dateRange(window.score_start, window.score_end)}
        {' · '}剔除标签边界后评分最多 {window.score_capacity} 日
      </li>)}</ol>}
      <p>每窗训练期和评分期各需至少 {days} 个有效交易日，每日共同有效标的至少 {instruments} 个。</p>
      <p>三窗均有效时，若至少两窗训练增益 ≥ {input.rule.min_train_gain} 且样本外增益 ≤ {input.rule.max_validation_gain}，
        本次审批同时授权自动汇总和结束研究。</p>
    </section>} />;
}
