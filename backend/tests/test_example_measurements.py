from copy import deepcopy
from math import sqrt

import pytest

from app.research_v2.example_studies import (
    DAYS, EXAMPLES, HOLD, _outcome, _score, example_result, generate_market, measure_windows,
)
from app.research_v2.store import SessionStore


def test_signal_definitions_match_hand_calculated_prices_and_volumes():
    t = 25
    prices = [999.0] * (t + 1)
    prices[t - 10], prices[t] = 80, 100
    assert _score('momentum', {'close': prices}, t) == pytest.approx(0.25)

    volume = [9000] * 5 + [100] * 10 + [300] * 10 + [500]
    assert _score('volume', {'volume': volume, 'close': prices}, t) == pytest.approx(2.5)

    # The 20 daily returns consist of 18 zeros, +10%, -10%. The quoted Qlib Std uses ddof=1.
    prices = [999.0] * 5 + [100.0] * 19 + [110.0, 99.0]
    assert _score('stability', {'close': prices}, t) == pytest.approx(sqrt(0.02 / 19))


@pytest.mark.parametrize(('closes', 'expected'), [
    ([100, 200, 150, 175, 120, 160], 0.40),  # Highest preceding close need not be the entry.
    ([120, 115, 119, 118, 117, 108], 0.10),  # The peak may be exactly the entry.
    ([120, 130, 110, 125, 140, 105], 0.25),  # The trough may be exactly the exit.
    ([100, 101, 102, 103, 104, 105], 0.0),
])
def test_drawdown_is_the_worst_peak_to_subsequent_trough_over_six_closes(closes, expected):
    assert _outcome('stability', closes) == pytest.approx(expected)
    for study in ('momentum', 'volume'):
        assert _outcome(study, closes) == pytest.approx(closes[-1] / closes[0] - 1)


@pytest.mark.parametrize('name', EXAMPLES)
def test_selection_uses_only_known_data_and_outcomes_start_after_signal(name):
    t = EXAMPLES[name]['lookback']
    market = {}
    for number, key in enumerate('ABCDE'):
        prices, volume = [100.0] * DAYS, [100.0] * DAYS
        if name == 'momentum':
            prices[t] = 130 if key == 'A' else 110
        elif name == 'volume':
            volume[t] = 400 if key == 'A' else 200
        elif key != 'A':
            prices[t - 1] = 110  # A has zero prior volatility.
        if key == 'A':
            prices[t + 1:t + 7] = [100, 200, 150, 175, 120, 160]
        else:
            # The comparison group's five-day returns are 10%, 20%, 30%, 40%.
            prices[t + 1:t + 7] = [100, 102, 104, 106, 108, 100 + number * 10]
        market[key] = {'close': prices, 'volume': volume}

    first = measure_windows(name, market)[0]
    assert first['top_ids'] == ['A']
    assert (first['signal_day'], first['entry_day'], first['exit_day']) == (t + 1, t + 2, t + 7)
    expected = (0.40, 0.0) if name == 'stability' else (0.60, 0.25)
    assert (first['selected'], first['other']) == pytest.approx(expected)
    assert first['gap'] == pytest.approx(expected[0] - expected[1])

    different_future = deepcopy(market)
    different_future['A']['close'][t + 1:t + 7] = [250] * 6
    different_future['E']['volume'][t + 1] = 100_000
    changed = measure_windows(name, different_future)[0]
    assert changed['top_ids'] == first['top_ids'] and changed['selected'] == pytest.approx(0)


def test_stability_averages_each_stocks_drawdown_before_group_comparison():
    t = EXAMPLES['stability']['lookback']
    market = {}
    for key in 'ABCDEFGHIJ':
        prices = [100.0] * DAYS
        if key == 'A':
            prices[t + 1:t + 7] = [100, 200, 100, 100, 100, 100]
        elif key == 'B':
            prices[t + 1:t + 7] = [100, 50, 100, 100, 100, 100]
        else:
            prices[t - 1] = 110  # Only A and B have zero previous volatility.
        market[key] = {'close': prices}
    first = measure_windows('stability', market)[0]
    assert first['top_ids'] == ['A', 'B']
    # Each stock loses 50% off its own peak. The mean price path would lose 20%.
    assert first['selected'] == pytest.approx(0.5)
    assert first['other'] == 0


@pytest.mark.parametrize('name', EXAMPLES)
def test_persisted_tables_and_report_match_raw_windows_and_chronological_split(name, tmp_path):
    store = SessionStore(tmp_path / 'examples.db')
    with store.transaction(name) as records:
        preparation = example_result(records, name, 'preparation')
        # Preparing the same example from its declared seed reproduces every price and volume.
        market = records.get('demo_prices', 'example-market')['series']
        assert market == generate_market(name)
        assert len(market) == 50 and all(len(item['close']) == DAYS for item in market.values())
        assert preparation['price_digest']
        experiment = example_result(records, name, 'experiment')
        records.put('artifact', {'id': 'experiment-result', 'content': experiment})
        evaluation = example_result(records, name, 'evaluation')
        records.put('artifact', {'id': 'evaluation-result', 'content': evaluation})
        report = example_result(records, name, 'report')

    windows = experiment['windows']
    lookback = EXAMPLES[name]['lookback']
    assert len(windows) == (48 if name == 'momentum' else 46)
    assert [row['signal_day'] for row in windows] == list(range(lookback + 1, DAYS - HOLD, HOLD))
    assert windows[-1]['exit_day'] == DAYS
    for index, row in enumerate(windows):
        assert row['entry_day'] == row['signal_day'] + 1 and row['exit_day'] - row['entry_day'] == HOLD
        assert len(set(row['top_ids'])) == 10
        if index:
            assert windows[index - 1]['exit_day'] == row['entry_day']
    for printed, row in zip(experiment['rows']['values'], windows[:3], strict=True):
        assert printed == [str(row['signal_day']), f"{row['selected']:.2%}", f"{row['other']:.2%}"]

    cut = 2 * len(windows) // 3
    for period, label, group, printed in zip(
        ('overall', 'early', 'later'), ('全部', '前段', '预留后段'),
        (windows, windows[:cut], windows[cut:]), evaluation['rows']['values'], strict=True,
    ):
        selected = sum(row['selected'] for row in group) / len(group)
        rest = sum(row['other'] for row in group) / len(group)
        count = sum(row['selected'] < row['other'] if name == 'stability' else row['selected'] > row['other']
                    for row in group)
        gap = selected - rest
        statistics = evaluation['statistics'][period]
        assert statistics == pytest.approx(dict(selected=selected, other=rest, gap=gap,
                                               expected_windows=count, window_count=len(group)))
        assert printed == [label, f'{selected:.2%}', f'{rest:.2%}', f'{gap * 100:+.2f} 个百分点']
    totals = evaluation['statistics']['overall']
    assert report['statistics'] == evaluation['statistics']
    assert f"{totals['selected']:.2%}" in report['summary']
    if totals['gap']:
        direction = '低' if totals['gap'] < 0 else '高'
        assert f"比其余股票{direction} {abs(totals['gap']) * 100:.2f} 个百分点" in report['summary']
    else:
        assert '与其余股票相同' in report['summary']
    facts = {item['label']: item['value'] for item in report['facts']}
    assert facts['符合预期的窗口'] == f"{totals['expected_windows']} / {len(windows)}"
    assert '模拟' in facts['解释范围']
