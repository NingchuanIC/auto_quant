import numpy as np
import pandas as pd
import pytest

from app.integrations.qlib.daily_rank_ic import daily_rank_ic


def series(day, values):
    return pd.Series(list(values.values()), index=pd.MultiIndex.from_product(
        [[pd.Timestamp(day)], values.keys()], names=['datetime', 'instrument']), dtype=float)


def test_hand_calculation_shuffled_rows_and_different_missing_instruments():
    dates = pd.bdate_range('2020-02-03', periods=3)
    control = pd.concat([series(dates[0], dict(x=3, y=2, z=1)),
                         series(dates[1], dict(x=1, y=0, z=2, w=np.nan, v=3)),
                         series(dates[2], dict(x=5, y=5, z=5))])
    experiment = pd.concat([series(dates[0], dict(y=3, z=2, x=1)),
                            series(dates[1], dict(v=1, w=8, z=2, y=np.inf, x=3)),
                            series(dates[2], dict(z=4, y=2, x=1))]).swaplevel().iloc[::-1]
    label = pd.concat([series(dates[0], dict(y=.02, x=.01, z=.03)),
                       series(dates[1], dict(x=.01, y=.05, z=.02, w=.09, v=.03)),
                       series(dates[2], dict(x=.01, y=.02, z=.03))])
    rows = daily_rank_ic('validation', dates, dates[-1], control, experiment, label)
    for row, date in zip(rows, dates, strict=True):
        assert (row['date'], row['split'], row['valid_count']) == (date.date().isoformat(), 'validation', 3)
    for row, expected in zip(rows[:2], [(-1, .5, 1.5), (1, -1, -2)], strict=True):
        assert row['status'] == 'ok' and not row['reasons']
        assert (row['rank_ic_a'], row['rank_ic_b'], row['delta_b_minus_a']) == pytest.approx(expected)
    assert rows[2]['status'] == 'unavailable' and rows[2]['reasons'] == ['constant_control']
    assert rows[2]['rank_ic_b'] == pytest.approx(1)
    assert rows[2]['rank_ic_a'] is rows[2]['delta_b_minus_a'] is None


@pytest.mark.parametrize('a,b,y,count,reasons', [
    ([1, 2], [1, 2], [np.inf, np.nan], 0, ['invalid_label', 'insufficient_shared_instruments']),
    ([1, 2], [np.nan, 2], [1, 2], 1, ['insufficient_shared_instruments']),
    ([1, 2], [2, 1], [1, 1], 2, ['constant_label']),
    ([2, 1], [4, 4], [1, 2], 2, ['constant_experiment']),
    ([1, 1], [2, 2], [1, 2], 2, ['constant_control', 'constant_experiment']),
])
def test_uncomputable_days(a, b, y, count, reasons):
    dates = pd.bdate_range('2020-02-03', periods=3)
    inputs = [series(dates[0], dict(zip('xy', values))) for values in (a, b, y)]
    observed, empty, purged = daily_rank_ic('train', dates, dates[1], *inputs)
    assert observed['valid_count'] == count
    assert observed['reasons'] == reasons
    assert empty['reasons'] == ['no_observations']
    assert purged['reasons'] == ['label_boundary_purged']
    for row in (observed, empty, purged):
        assert row['status'] == 'unavailable' and row['delta_b_minus_a'] is None


def test_tied_ranks_use_average_and_duplicate_keys_are_rejected():
    dates = pd.bdate_range('2020-02-03', periods=1)
    control = series(dates[0], dict(x=1, y=1, z=9))
    label = series(dates[0], dict(x=1, y=2, z=3))
    row, = daily_rank_ic('train', dates, dates[0], control, label, label)
    assert row['rank_ic_a'] == pytest.approx(np.sqrt(3) / 2)
    with pytest.raises(ValueError, match='唯一'):
        daily_rank_ic('train', dates, dates[0], pd.concat([control, control]), label, label)
