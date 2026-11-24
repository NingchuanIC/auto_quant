export type Range = {start: string; end: string};
export type Trigger = {metric: 'rank_ic' | 'cumulative_return'; control: number; experiment: number; gain: number};
export type Rule = {min_valid_days: number; min_shared_instruments: number; min_train_gain: number; max_validation_gain: number};
export type Window = {number: number; train_start: string; train_end: string; score_start: string; score_end: string;
  train_label_end: string; score_label_end: string; train_capacity: number; score_capacity: number};

export const metricNames = {rank_ic: 'Rank IC', cumulative_return: '累计收益'};
export const dateRange = (start: string, end: string) => start + ' 至 ' + end;
export const decimal = (value: number | null) => value == null ? '缺失' : value.toFixed(4);
export function metricValue(metric: Trigger['metric'], value: number) {
  return metric === 'cumulative_return' ? (value * 100).toFixed(2) + '%' : decimal(value);
}
