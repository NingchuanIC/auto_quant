"""Measure the observed relationship between a raw signal and a forward outcome."""
import hashlib
import json
from tempfile import NamedTemporaryFile
from pathlib import Path

import numpy as np
import pandas as pd

from app.integrations.qlib.expressions import compile_expression
from app.integrations.qlib.labels import label_expression, last_signal_day
from .contracts import ResearchError
from .measurement_statistics import MeasurementEstimate, MeasurementGroup, MeasurementStatistics, measurement_daily_path


def estimate(metric, daily, dates, horizon):
    # Retain actual trading-day distances even if no cross-section was usable on a day.
    values = pd.Series({day: value for day, value, _ in daily}, dtype=float).reindex(dates)
    rows = sum(count for _, _, count in daily)
    n = len(daily)
    mean = float(values.mean()) if n else None
    lower = upper = lag = None
    if n >= 3:
        lag = min(n - 2, max(horizon - 1, int(4 * (n / 100) ** (2 / 9))))
        centered = (values - mean).fillna(0).to_numpy()
        variance_sum = float(centered @ centered)
        for step in range(1, lag + 1):
            weight = 1 - step / (lag + 1)
            variance_sum += 2 * weight * float(centered[step:] @ centered[:-step])
        half_width = 1.95996398454 * np.sqrt(max(0., variance_sum) / (n * (n - 1)))
        lower, upper = mean - half_width, mean + half_width
    return MeasurementEstimate(metric=metric, mean=mean, ci95_low=lower, ci95_high=upper,
                               hac_lag=lag, days=n, rows=rows)


def observe_groups(day, cross_section, quantiles, group_stats, series, daily_groups):
    # Assign strata using only information at the signal close, before filtering on future labels.
    if len(cross_section) < quantiles:
        return
    ranks = cross_section.signal.rank(method='average')
    buckets = np.floor((ranks - 0.5) * quantiles / len(ranks)).astype(int) + 1
    stats = cross_section.outcome.groupby(buckets).agg(['size', 'count', 'mean'])
    for bucket, row in stats.iterrows():
        group = group_stats[bucket]
        group['assigned_rows'] += int(row['size'])
        group['rows'] += int(row['count'])
        if row['count']:
            group['means'].append(float(row['mean']))
        if daily_groups is not None:
            daily_groups.append({'group': int(bucket), 'assigned_rows': int(row['size']), 'rows': int(row['count']),
                                 'mean_return': float(row['mean']) if row['count'] else None})
    observed = stats[stats['count'] > 0]
    if 'high_minus_low' in series and {1, quantiles}.issubset(observed.index):
        high, low = observed.loc[quantiles], observed.loc[1]
        series['high_minus_low'].append((day, high['mean'] - low['mean'], int(high['count'] + low['count'])))
    for metric, bucket in [('high_minus_rest', quantiles), ('low_minus_rest', 1)]:
        if metric in series and bucket in observed.index and len(observed) > 1:
            rest = observed.drop(bucket)
            rest_mean = np.average(rest['mean'], weights=rest['count'])
            series[metric].append((day, observed.loc[bucket, 'mean'] - rest_mean, int(observed['count'].sum())))


def measure_outcomes(frame, dates, metrics, quantiles, horizon, instrument_limit=None, daily_records=None):
    if frame.empty:
        raise ResearchError('INSUFFICIENT_COVERAGE', '窗口内没有标的池样本')
    if set(frame.index.names) != {'datetime', 'instrument'} or not frame.index.is_unique:
        raise ResearchError('INCOMPATIBLE_DATASET', '原始信号与标签需要唯一的交易日和标的联合索引')
    frame = frame.reorder_levels(['datetime', 'instrument']).sort_index()
    if not frame.index.get_level_values('datetime').isin(dates).all():
        raise ResearchError('INCOMPATIBLE_DATASET', '行情信号日超出核准窗口')
    if instrument_limit is not None:
        frame = frame.groupby(level='datetime', sort=False).head(instrument_limit)
    frame = frame.astype('float64').replace([np.inf, -np.inf], np.nan)
    finite_signal = frame.dropna(subset=['signal'])
    paired = finite_signal.dropna(subset=['outcome'])
    if paired.empty:
        raise ResearchError('INSUFFICIENT_COVERAGE', '未取得同时具有有限原始信号和未来收益的样本')
    correlations = [metric for metric in metrics if metric in ('ic', 'rank_ic')]
    series = {metric: [] for metric in correlations}
    group_stats = {}
    if {'quantile_returns', 'low_minus_rest'}.intersection(metrics):
        group_stats = {i: {'means': [], 'rows': 0, 'assigned_rows': 0} for i in range(1, quantiles + 1)}
    if 'quantile_returns' in metrics:
        series.update(high_minus_low=[], high_minus_rest=[])
    if 'low_minus_rest' in metrics:
        series['low_minus_rest'] = []

    receipts = {}
    if daily_records is not None:
        rows = frame.groupby(level='datetime').size()
        signals = finite_signal.groupby(level='datetime').size()
        outcomes = paired.groupby(level='datetime').size()
        receipts = {day: {'date': str(day.date()), 'universe_rows': int(rows.get(day, 0)),
                          'signal_rows': int(signals.get(day, 0)), 'paired_rows': int(outcomes.get(day, 0)),
                          'groups': [], 'estimates': {}} for day in dates}

    for day, sample in finite_signal.groupby(level='datetime', sort=True):
        observed = sample.dropna(subset=['outcome'])
        if correlations and len(observed) >= 2 and (observed.nunique() > 1).all():
            for metric in correlations:
                # Pearson on average ranks is Spearman, including tied observations.
                values = observed.rank() if metric == 'rank_ic' else observed
                value = values.signal.corr(values.outcome)
                if np.isfinite(value):
                    series[metric].append((day, float(value), len(observed)))
        if group_stats:
            observe_groups(day, sample, quantiles, group_stats, series, receipts[day]['groups'] if receipts else None)

    if daily_records is not None:
        for metric, observations in series.items():
            for day, value, rows in observations:
                receipts[day]['estimates'][metric] = {'value': float(value), 'rows': rows}
        daily_records.extend(receipts.values())

    groups = [MeasurementGroup(group=bucket, days=len(stats['means']), rows=stats['rows'],
                               assigned_rows=stats['assigned_rows'],
                               mean_return=float(np.mean(stats['means'])) if stats['means'] else None)
              for bucket, stats in group_stats.items()]
    limitations = [
        '原始信号与收盘至收盘的未来收益按信号日、标的配对。只计入区间内可结算的标签；缺失标签剔除可能产生样本偏差。',
        '同一交易日内计算统计，再按有效交易日等权平均。收益未扣交易成本，观察性结果不能识别因果关系。',
        '95% 区间为日统计均值的渐近 Newey–West 区间，使用 Bartlett 权重与重叠期限调整；少于三个有效日不估计区间。',
    ]
    if group_stats:
        limitations.append('每天先以有效信号的平均秩分组，同值保持同组，组内标的等权。少于分组数的截面跳过；'
                           '组均值各用本组有效日，两项收益差仅用比较双方都有收益的同日。')
    if instrument_limit is not None:
        limitations.append(f'每日从当日有效成分中按代码排序取前 {instrument_limit} 个标的，再检查信号与标签。')
    fingerprint = hashlib.sha256(pd.util.hash_pandas_object(frame, index=True).values.tobytes()).hexdigest()
    return MeasurementStatistics(signal_window={'start': dates[0].date(), 'end': dates[-1].date()},
                                 signal_days=len(dates), universe_rows=len(frame), signal_rows=len(finite_signal),
                                 paired_rows=len(paired), instruments=paired.index.get_level_values('instrument').nunique(),
                                 sample_fingerprint=fingerprint, groups=groups, limitations=limitations,
                                 estimates=[estimate(metric, values, dates, horizon) for metric, values in series.items()])


def factor_outcomes(payload):
    from qlib.data import D

    window = payload['window']
    horizon = payload['label_horizon_days']
    expression = compile_expression(payload['expression'], payload['market'])
    calendar = pd.DatetimeIndex(D.calendar(start_time=window['start'], end_time=window['end'], freq='day'))
    try:
        end = last_signal_day(calendar, horizon)
    except ValueError as exc:
        raise ResearchError('INSUFFICIENT_COVERAGE', str(exc)) from exc
    dates = calendar[calendar <= end]
    frame = D.features(D.instruments(payload['pool']), [expression, label_expression(horizon)],
                       start_time=dates[0], end_time=end, freq='day')
    frame.columns = ['signal', 'outcome']
    run_id = payload.get('daily_output_id')
    records = [] if run_id is not None else None
    result = measure_outcomes(frame, dates, payload['metrics'], payload.get('quantiles'),
                              horizon, payload.get('instrument_limit'), records)
    if records is not None:
        path = measurement_daily_path(run_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        contract = {key: payload.get(key) for key in ('expression', 'market', 'pool', 'window', 'label_horizon_days',
                                                       'instrument_limit', 'metrics', 'quantiles')}
        contract['label_expression'] = label_expression(horizon)
        receipt = {'version': 1, 'contract': contract, 'sample_fingerprint': result.sample_fingerprint, 'days': records}
        with NamedTemporaryFile(dir=path.parent, delete=False) as temp:
            pending = Path(temp.name)
        try:
            pending.write_text(json.dumps(receipt, ensure_ascii=False, allow_nan=False), encoding='utf-8')
            pending.replace(path)
        finally:
            pending.unlink(missing_ok=True)
    return result.model_dump(mode='json')
