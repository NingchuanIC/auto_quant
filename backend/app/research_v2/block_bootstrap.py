"""Non-wrapping moving-block percentile interval for a paired daily mean."""
from collections import Counter
from datetime import date
from itertools import groupby
from math import fsum

import numpy as np
from pydantic import Field

from app.contracts.base import Contract
from .basic_check import eligible_rank_ic_day


class BootstrapConfig(Contract):
    seed: int = Field(default=42, ge=0)
    confidence: float = Field(default=.95, gt=0, lt=1)
    block_length: int = Field(default=5, ge=2)
    draws: int = Field(default=2000, ge=100, le=100000)


class GainInterval(Contract):
    method: str = 'moving_block_percentile'
    config: BootstrapConfig
    valid_days: int
    mean_gain: float | None
    excluded_rows: dict[str, int]
    run_lengths: list[int]
    candidate_blocks: int
    completed_draws: int = 0
    lower: float | None = None
    upper: float | None = None
    reason: str | None = None


def paired_gain_interval(rows, thresholds, config):
    # Step 2 emitted one row per trading session, including days it could not score.
    dated = {}
    duplicates = set()
    excluded = Counter()
    for row in rows:
        if row['split'] != 'validation':
            continue
        try:
            day = date.fromisoformat(row['date'])
            if day.isoformat() != row['date']:
                raise ValueError('expected YYYY-MM-DD')
        except (KeyError, TypeError, ValueError):
            excluded['invalid_date'] += 1
            continue
        if day in dated:
            duplicates.add(day)
            excluded['duplicate_date'] += 1
        dated[day] = row

    ordered = []
    for day, row in sorted(dated.items()):
        if day in duplicates:
            excluded['duplicate_date'] += 1
            ordered.append(None)
        elif eligible_rank_ic_day(row, thresholds['min_shared_instruments']):
            ordered.append(row['delta_b_minus_a'])
        else:
            excluded['ineligible_day'] += 1
            ordered.append(None)

    runs = [list(run) for usable, run in groupby(ordered, key=lambda x: x is not None) if usable]
    lengths = [len(run) for run in runs]
    n = sum(lengths)
    size = config.block_length
    result = GainInterval(config=config, valid_days=n, mean_gain=fsum(map(fsum, runs))/n if n else None,
                          excluded_rows=dict(excluded), run_lengths=lengths,
                          candidate_blocks=sum(max(0, length-size+1) for length in lengths))
    if excluded['invalid_date'] or duplicates:
        result.reason = '验证期日期无效或重复，无法可靠定位交易日。'
    elif n < thresholds['min_valid_days']:
        result.reason = '验证期共同有效天数低于本轮基础检查门槛。'
    elif sum(length // size for length in lengths) < 2:
        result.reason = '连续样本不足以形成两个互不重叠的完整块。'
    elif min(lengths) < size:
        result.reason = '部分连续样本段短于块长度，无法用完整块覆盖全部有效日。'
    if result.reason:
        return result

    # Index every overlapping block within each run. Truncate only the last drawn block
    # to reproduce n daily observations per replicate. No block crosses an invalid day.
    whole, tail = divmod(n, size)
    full_sums, tail_sums = [], []
    for run in runs:
        prefix = np.r_[0., np.cumsum(run, dtype=np.float64)]
        count = len(run) - size + 1
        full_sums.extend(prefix[size:] - prefix[:count])
        if tail:
            tail_sums.extend(prefix[tail:tail + count] - prefix[:count])
    full_sums, tail_sums = np.asarray(full_sums), np.asarray(tail_sums)
    rng = np.random.Generator(np.random.PCG64(config.seed))
    means = np.empty(config.draws)
    for start in range(0, config.draws, 128):
        batch = min(128, config.draws - start)
        choices = rng.integers(len(full_sums), size=(batch, whole + bool(tail)))
        totals = full_sums[choices[:, :whole]].sum(axis=1)
        if tail:
            totals += tail_sums[choices[:, -1]]
        means[start:start + batch] = totals / n
    alpha = (1 - config.confidence) / 2
    result.lower, result.upper = map(float, np.quantile(means, [alpha, 1-alpha], method='linear'))
    result.completed_draws = config.draws
    return result
