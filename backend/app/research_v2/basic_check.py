"""Deterministic screening of development evidence. Rank IC gains are in IC points."""
from math import isfinite
from statistics import fmean

from pydantic import BaseModel, ConfigDict, Field


class CheckThresholds(BaseModel):
    model_config = ConfigDict(frozen=True, extra='forbid', allow_inf_nan=False, validate_default=True)
    min_valid_days: int = Field(default=20, ge=1)
    min_shared_instruments: int = Field(default=5, ge=2)
    positive_train_gain: float = Field(default=.02, gt=0, le=2)
    negligible_validation_gain: float = Field(default=.005, ge=0, le=2)
    large_gain_drop: float = Field(default=.03, gt=0, le=4)
    high_validation_gain: float = Field(default=.08, gt=0, le=2)
    high_cumulative_return: float = Field(default=.50, gt=0)


DEVELOPMENT_DEFAULTS = CheckThresholds()
SPLITS = {'train': '训练期', 'validation': '验证期'}


def finite(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and isfinite(value)


def eligible_rank_ic_day(row, min_shared):
    return ('label_boundary_purged' not in row['reasons'] and row['valid_count'] >= min_shared
            and row['status'] == 'ok'
            and all(finite(row[key]) for key in ('rank_ic_a', 'rank_ic_b', 'delta_b_minus_a')))


def summarize(rows, split, thresholds):
    eligible = []
    narrow_days = unscorable_days = 0
    for row in rows:
        if row['split'] != split or 'label_boundary_purged' in row['reasons']:
            continue
        if row['valid_count'] < thresholds.min_shared_instruments:
            narrow_days += 1
        elif eligible_rank_ic_day(row, thresholds.min_shared_instruments):
            eligible.append(row)
        else:
            unscorable_days += 1
    return {
        'valid_days': len(eligible), 'low_breadth_days': narrow_days, 'unscorable_days': unscorable_days,
        **{name: fmean(row[key] for row in eligible) if eligible else None for name, key in
           [('mean_rank_ic_a', 'rank_ic_a'), ('mean_rank_ic_b', 'rank_ic_b'), ('mean_gain', 'delta_b_minus_a')]},
    }


def basic_check(daily, evaluation, thresholds=DEVELOPMENT_DEFAULTS):
    if evaluation.metadata['evaluation_window']['split'] != 'validation':
        raise ValueError('基础检查仅适用于开发验证期')
    source_available = daily['status'] == 'available'
    rows = daily['rows'] if source_available else []
    periods = {key: summarize(rows, key, thresholds) for key in SPLITS}
    gaps, flags = [], []
    if not source_available:
        gaps.append({'code': 'missing_daily_rank_ic', 'message': '来源实验缺少逐日 Rank IC，无法核实两期增益。'})
    for split, label in SPLITS.items():
        p = periods[split]
        if source_available and p['valid_days'] < thresholds.min_valid_days:
            gaps.append({
                'code': 'insufficient_days', 'split': split, **p,
                'message': (f"{label}有效 {p['valid_days']} 天，要求至少 {thresholds.min_valid_days} 天。"
                            f"{p['low_breadth_days']} 天的共同有效标的少于 {thresholds.min_shared_instruments} 个，"
                            f"另有 {p['unscorable_days']} 天无法同时计算 A、B 的 Rank IC。"),
            })

    train, valid = (periods[k]['mean_gain'] for k in ('train', 'validation'))
    difference = abs(train - valid) if train is not None and valid is not None else None
    # Compare at greater precision than the displayed statistics, including exact threshold boundaries.
    if all(p['valid_days'] >= thresholds.min_valid_days for p in periods.values()):
        t, v = round(train, 12), round(valid, 12)
        if t >= thresholds.positive_train_gain:
            reason = None
            if v < 0:
                reason = ('gain_reversed', '转为负值')
            elif v <= thresholds.negligible_validation_gain:
                reason = ('gain_disappeared', f'降至接近零的范围（≤ {thresholds.negligible_validation_gain:g}）')
            elif round(train - valid, 12) >= thresholds.large_gain_drop:
                reason = ('gain_shrank', f'下降达到 {thresholds.large_gain_drop:g} 点的阈值')
            if reason:
                flags.append({'code': reason[0], 'train_gain': train, 'validation_gain': valid,
                              'absolute_gain_change': difference,
                              'message': (f'训练增益 {train:.4f} 达到 {thresholds.positive_train_gain:g}，'
                                          f'验证增益 {valid:.4f}，{reason[1]}。两期相差 {difference:.4f} 个 Rank IC 点。')})
    if periods['validation']['valid_days'] >= thresholds.min_valid_days and round(valid, 12) >= thresholds.high_validation_gain:
        flags.append({'code': 'high_validation_gain', 'validation_gain': valid,
                      'message': f'验证期平均增益 {valid:.4f} 达到 {thresholds.high_validation_gain:g} 个 Rank IC 点的阈值。'})

    returns = {}
    for group in evaluation.groups:
        name = group['group']
        label = 'A' if name == 'control' else 'B'
        value = group['metrics'].get('cumulative_return')
        returns[name] = value if finite(value) else None
        if not finite(value):
            gaps.append({'code': 'missing_return', 'group': name, 'message': f'{label} 组缺少有效的验证期累计收益。'})
        elif round(value, 12) >= thresholds.high_cumulative_return:
            flags.append({'code': 'high_cumulative_return', 'group': name, 'cumulative_return': value,
                          'message': (f'{label} 组验证期累计收益 {value:.2%}，达到累计收益阈值 '
                                      f'{thresholds.high_cumulative_return:.2%}。')})

    status = 'insufficient_evidence' if gaps else 'needs_diagnosis' if flags else 'routine'
    return {
        'version': 1, 'status': status, 'threshold_status': 'pending_calibration',
        'thresholds': thresholds.model_dump(), 'periods': periods, 'absolute_gain_change': difference,
        'cumulative_returns': returns, 'evaluation_window': evaluation.metadata['evaluation_window'],
        'experiment_artifact_id': daily['experiment_artifact_id'], 'daily_rank_ic_sha256': daily.get('sha256'),
        'evidence_gaps': gaps, 'triggers': flags,
    }
