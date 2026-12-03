"""Independent pandas implementations. This module is evaluator-only."""

import numpy as np
import pandas as pd


def ratio(numerator, denominator):
    return numerator / denominator.where(denominator.ne(0))


def compute(raw, name):
    if raw.index.names != ['datetime', 'instrument'] or not raw.index.is_unique:
        raise ValueError('Reference input requires unique (datetime, instrument) keys.')
    panel = raw.sort_index().astype('float64').where(np.isfinite(raw.sort_index()))
    close, opening, high, low, volume = (panel[field] for field in ('close', 'open', 'high', 'low', 'volume'))

    def lag(series, n):
        return series.groupby(level='instrument', sort=False).shift(n)

    def rolling(series, n, operation):
        return series.groupby(level='instrument', sort=False).transform(
            lambda part: getattr(part.rolling(n, min_periods=n), operation)())

    if name in ('return_3', 'return_20'):
        return ratio(close, lag(close, int(name.split('_')[1]))) - 1
    if name == 'intraday_return':
        return ratio(close, opening) - 1
    if name == 'intraday_range':
        return ratio(high - low, opening)
    if name == 'overnight_gap':
        return ratio(opening, lag(close, 1)) - 1
    if name == 'close_location':
        return ratio(close - low, high - low)
    if name == 'body_to_range':
        return ratio(close - opening, high - low)
    if name == 'mean_close_5':
        return ratio(rolling(close, 5, 'mean'), close) - 1
    if name == 'volume_growth_5':
        return ratio(volume, lag(volume, 5)) - 1
    if name == 'close_range_10':
        bottom, top = rolling(close, 10, 'min'), rolling(close, 10, 'max')
        return ratio(close - bottom, top - bottom)
    if name == 'high_return_1':
        return ratio(high, lag(high, 1)) - 1
    raise ValueError(f'Unknown frozen reference {name}.')


def compare(reference, submitted, *, atol, rtol):
    reference = reference.sort_index()
    submitted = submitted.sort_index()
    if (reference.index.names != submitted.index.names or not reference.index.is_unique
            or not submitted.index.is_unique or not len(reference)):
        raise ValueError('Factor comparison requires nonempty, unique, consistently named reference keys.')
    missing = len(reference.index.difference(submitted.index))
    unexpected = len(submitted.index.difference(reference.index))
    expected = reference.to_numpy(dtype='float64')
    actual = submitted.reindex(reference.index).to_numpy(dtype='float64')
    masks = int(np.count_nonzero(np.isnan(expected) != np.isnan(actual)))
    finite = np.isfinite(expected) & np.isfinite(actual)
    infinity = int(np.count_nonzero(np.isinf(actual))) + int(np.count_nonzero(np.isinf(expected)))
    mismatches = int(np.count_nonzero(~np.isclose(actual[finite], expected[finite], atol=atol, rtol=rtol)))
    return {
        'equivalent': not any((missing, unexpected, masks, infinity, mismatches)) and bool(finite.any()),
        'reference_rows': len(reference), 'submitted_rows': len(submitted), 'missing_keys': missing,
        'unexpected_keys': unexpected, 'missing_mask_mismatches': masks, 'infinite_values': infinity,
        'compared_finite': int(finite.sum()), 'value_mismatches': mismatches,
        'max_absolute_error': float(np.max(np.abs(expected[finite] - actual[finite]))) if finite.any() else None,
        'atol': atol, 'rtol': rtol,
    }


def research_reference(root, name):
    import qlib
    from qlib.data import D

    from benchmark_research_view import fingerprint, inventory
    from check_factor_prefix import RESEARCH_SHA256

    if fingerprint(root, inventory(root)) != RESEARCH_SHA256:
        raise ValueError('Reference provider differs from the locked research snapshot.')
    qlib.init(provider_uri=str(root), region='cn', kernels=1, expression_cache=None, dataset_cache=None)
    key_frame = D.features(D.instruments('csi300'), ['$close'], start_time='2008-01-01', end_time='2020-08-01')
    keys = key_frame.index.reorder_levels(['datetime', 'instrument']).sort_values()
    symbols = keys.unique('instrument').tolist()
    fields = ['open', 'close', 'high', 'low', 'volume']
    values = D.features(symbols, [f'${field}' for field in fields],
                        start_time='2007-10-08', end_time='2020-08-01')
    # A missing quote still occupies its exchange-calendar position in shift and rolling operations.
    calendar = D.calendar(start_time='2007-10-08', end_time='2020-08-01', freq='day')
    grid = pd.MultiIndex.from_product([calendar, symbols], names=['datetime', 'instrument'])
    values = values.set_axis(fields, axis='columns').reorder_levels(['datetime', 'instrument']).reindex(grid)
    return compute(values, name).reindex(keys)
