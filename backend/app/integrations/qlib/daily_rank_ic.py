"""Paired cross-sectional Spearman correlations on the approved trading calendar."""
import numpy as np
import pandas as pd


FILENAME = 'daily_rank_ic.json'


def daily_rank_ic(split, calendar, eligible_end, control, experiment, label):
    columns = {}
    for name, values in [('control', control), ('experiment', experiment), ('label', label)]:
        if set(values.index.names) != {'datetime', 'instrument'} or not values.index.is_unique:
            raise ValueError(f'{name} 缺少唯一的日期和标的索引')
        columns[name] = values.reorder_levels(['datetime', 'instrument'])
    frame = pd.DataFrame(columns).replace([np.inf, -np.inf], np.nan)
    days = frame.groupby(level='datetime').indices
    calendar = pd.DatetimeIndex(calendar)
    eligible = calendar[calendar <= pd.Timestamp(eligible_end)]
    if not pd.Index(list(days)).isin(eligible).all():
        raise ValueError(f'{split} 预测或标签超出获批区间')

    rows = []
    for day in calendar:
        part = frame.iloc[days.get(day, [])]
        shared = part.dropna()
        row = dict(split=split, date=day.date().isoformat(), valid_count=len(shared),
                   rank_ic_a=None, rank_ic_b=None, delta_b_minus_a=None,
                   status='unavailable', reasons=[])
        reasons = row['reasons']
        if day > pd.Timestamp(eligible_end):
            reasons.append('label_boundary_purged')
        elif part.empty:
            reasons.append('no_observations')
        elif len(shared) < 2:
            paired = part.dropna(subset=['control', 'experiment'])
            if not paired.empty and paired.label.isna().any():
                reasons.append('invalid_label')
            reasons.append('insufficient_shared_instruments')
        elif shared.label.nunique() == 1:
            reasons.append('constant_label')
        else:
            ranks = shared.rank(method='average')
            for column, field in [('control', 'rank_ic_a'), ('experiment', 'rank_ic_b')]:
                if ranks[column].nunique() == 1:
                    reasons.append('constant_' + column)
                else:
                    row[field] = float(ranks[column].corr(ranks.label))
            if not reasons:
                row['status'] = 'ok'
                row['delta_b_minus_a'] = row['rank_ic_b'] - row['rank_ic_a']
        rows.append(row)
    return rows
