import json
from uuid import uuid4

import numpy as np
import pandas as pd
import pytest

from app.research_v2.contracts import ResearchError
from app.research_v2.measurement_worker import estimate, factor_outcomes, measure_outcomes


def observations(dates, observations_by_day):
    rows = [(date, f'S{index}', signal, outcome) for date, pairs in zip(dates, observations_by_day)
            for index, (signal, outcome) in enumerate(pairs)]
    return pd.DataFrame(rows, columns=['datetime', 'instrument', 'signal', 'outcome']).set_index(
        ['datetime', 'instrument'])


def test_quantile_membership_precedes_future_label_filter_and_does_not_split_ties():
    days = pd.date_range('2020-01-01', periods=3)
    frame = observations(days, [
        [(1, .01), (2, .02), (3, np.nan), (4, .04), (5, .05), (6, .06)],
        [(1, .02), (1, .04), (2, .06), (2, .08), (3, .10), (3, .12)],
        [(1, .01), (1, .02), (1, .03), (1, .04), (1, .05), (1, .06)],
    ])
    result = measure_outcomes(frame, days, ['rank_ic', 'quantile_returns'], 3, 1)
    assert result.universe_rows == result.signal_rows == 18 and result.paired_rows == 17
    assert [(g.assigned_rows, g.rows) for g in result.groups] == [(4, 4), (10, 9), (4, 4)]
    metrics = {m.metric: m for m in result.estimates}
    assert metrics['high_minus_low'].mean == pytest.approx((.04 + .08) / 2)
    assert metrics['high_minus_rest'].mean == pytest.approx(((.055 - .07 / 3) + (.11 - .05)) / 2)
    assert metrics['high_minus_low'].days == 2 and metrics['high_minus_low'].ci95_low is None
    assert metrics['rank_ic'].days == 2
    assert result.groups[1].days == 3
    assert result == measure_outcomes(frame.sample(frac=1, random_state=7), days, ['rank_ic', 'quantile_returns'], 3, 1)


def test_only_requested_measurements_and_contemporaneous_sample_limit():
    days = pd.date_range('2020-01-01', periods=5)
    frame = observations(days, [[(0, .01), (2, .03), (1, -.05)]] * len(days))
    output = measure_outcomes(frame, days, ['ic'], None, 1, instrument_limit=2)
    score, = output.estimates
    assert (score.metric, score.days, score.rows, output.instruments) == ('ic', 5, 10, 2)
    assert score.mean == pytest.approx(1) and score.ci95_low == score.ci95_high
    assert not output.groups and len(output.sample_fingerprint) == 64
    missing = frame.assign(outcome=np.nan)
    with pytest.raises(ResearchError, match='有限'):
        measure_outcomes(missing, days, ['ic'], None, 1)


def test_lowest_against_rest_is_opt_in_weighted_and_does_not_require_an_observed_top_group():
    days = pd.date_range('2020-01-01', periods=3)
    frame = observations(days, [[(1, .10), (2, .20), (3, .04), (4, .08), (5, .12), (6, np.nan)],
                                [(1, .02), (2, .04), (3, .06), (4, .12), (5, np.nan), (6, np.nan)],
                                [(1, .01), (2, .03), (3, np.nan), (4, .04), (5, .08), (6, .12)]])
    daily = []
    result = measure_outcomes(frame, days, ['low_minus_rest'], 3, 1, daily_records=daily)
    score, = result.estimates
    assert score.metric == 'low_minus_rest' and score.days == 3 and score.rows == 14
    diffs = [.15 - .08, .03 - .09, .02 - .08]
    assert score.mean == pytest.approx(np.mean(diffs))
    assert [row['estimates']['low_minus_rest']['value'] for row in daily] == pytest.approx(diffs)
    assert score.ci95_low < score.mean < score.ci95_high
    default = measure_outcomes(frame, days, ['quantile_returns'], 3, 1)
    assert {estimate.metric for estimate in default.estimates} == {'high_minus_low', 'high_minus_rest'}


def test_hac_time_distances_preserve_empty_trading_days():
    days = pd.date_range('2020-01-01', periods=12)
    # With three observations on separated days and lag=1, all cross-day lag products vanish.
    result = estimate('ic', [(days[0], 1., 2), (days[4], 0., 2), (days[8], -1., 2)], days, 1)
    assert result.days == 3 and result.hac_lag == 1 and result.mean == 0
    assert result.ci95_high == pytest.approx(1.95996398454 / np.sqrt(3))


def test_worker_keeps_historical_universe_and_no_out_of_window_exit_prices(monkeypatch, tmp_path):
    days = pd.bdate_range('2021-03-01', periods=10)
    class DailyData:
        def calendar(self, start_time, end_time, freq):
            return days

        def instruments(self, pool):
            assert pool == 'csi300'
            return {'market': pool}

        def features(self, universe, fields, start_time, end_time, freq):
            assert universe == {'market': 'csi300'} and fields == ['$close', 'Ref($close, -6)/Ref($close, -1)-1']
            assert start_time == days[0] and end_time == days[3]
            return observations(days[:4], [[(1, -.1), (2, .1)]] * 4)

    monkeypatch.setattr('qlib.data.D', DailyData())
    monkeypatch.setattr('app.research_v2.measurement_statistics.ARTIFACT_ROOT', tmp_path)
    run_id = str(uuid4())
    payload = {'window': {'start': str(days[0].date()), 'end': str(days[-1].date())}, 'label_horizon_days': 5,
               'expression': '$close', 'market': 'stock', 'pool': 'csi300', 'metrics': ['ic', 'quantile_returns'],
               'quantiles': 2, 'daily_output_id': run_id}
    result = factor_outcomes(payload)
    assert result['signal_days'] == 4
    receipt = json.loads((tmp_path / 'measurements' / run_id / 'daily.json').read_text())
    assert receipt['sample_fingerprint'] == result['sample_fingerprint']
    assert receipt['contract']['label_expression'] == 'Ref($close, -6)/Ref($close, -1)-1'
    assert [r['date'] for r in receipt['days']] == [str(date.date()) for date in days[:4]]
    assert sum(r['paired_rows'] for r in receipt['days']) == result['paired_rows']
    for row in receipt['days']:
        assert row['groups'][0] == {'group': 1, 'rows': 1, 'assigned_rows': 1, 'mean_return': -.1}
        assert row['estimates']['high_minus_low'] == {'value': .2, 'rows': 2}
    with pytest.raises(ValueError, match='未来|常量'):
        factor_outcomes({**payload, 'expression': 'Ref($close,-1)'})
