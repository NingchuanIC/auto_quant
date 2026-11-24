from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from app.research_v2.basic_check import CheckThresholds, basic_check


def days(split, a, b, count=20, instruments=12):
    start = date(2020, 1 if split == 'train' else 6, 1)
    return [dict(split=split, date=str(start + timedelta(days=i)), rank_ic_a=a, rank_ic_b=b,
                 delta_b_minus_a=b-a, valid_count=instruments, reasons=[], status='ok') for i in range(count)]


def inputs(rows, b_return=.12):
    daily = dict(status='available', rows=rows, sha256='source-hash', experiment_artifact_id='source-id')
    evaluation = SimpleNamespace(metadata={'evaluation_window': {'split': 'validation', 'start': '2020-06-01',
                                                                 'end': '2020-06-20'}},
                                 groups=[dict(group=g, metrics={'cumulative_return': r, 'annualized_return': 2.5})
                                         for g, r in [('control', .10), ('experiment', b_return)]])
    return daily, evaluation


@pytest.mark.parametrize('v_gain,b_return,status,codes', [
    (.025, .12, 'routine', []),
    (-.01, .12, 'needs_diagnosis', ['gain_reversed']),
    (.025, .65, 'needs_diagnosis', ['high_cumulative_return']),
])
def test_sufficient_scenarios(v_gain, b_return, status, codes):
    check = basic_check(*inputs(days('train', .02, .06) + days('validation', .015, .015 + v_gain), b_return))
    assert check['status'] == status and not check['evidence_gaps']
    assert [r['code'] for r in check['triggers']] == codes
    assert check['periods']['train']['mean_rank_ic_a'] == pytest.approx(.02)
    assert check['periods']['validation']['mean_rank_ic_b'] == pytest.approx(.015 + v_gain)
    assert check['periods']['train']['mean_gain'] == pytest.approx(.04)
    assert check['periods']['validation']['mean_gain'] == pytest.approx(v_gain)
    assert check['periods']['validation']['valid_days'] == check['periods']['train']['valid_days'] == 20
    assert check['absolute_gain_change'] == pytest.approx(abs(.04 - v_gain))
    assert check['thresholds']['high_cumulative_return'] == .50
    assert check['threshold_status'] == 'pending_calibration'
    if codes == ['high_cumulative_return']:
        assert check['triggers'][0]['group'] == 'experiment'
        assert '65.00%' in check['triggers'][0]['message']


def test_insufficient_scenario_shows_how_many_days_and_instruments_were_missing():
    train = days('train', .02, .06)
    valid = days('validation', .015, .04)
    for row in valid[4:]:
        row['valid_count'] = 3
    check = basic_check(*inputs(train + valid))
    assert check['status'] == 'insufficient_evidence' and not check['triggers']
    gap, = check['evidence_gaps']
    assert (gap['split'], gap['valid_days'], gap['low_breadth_days']) == ('validation', 4, 16)
    assert '至少 20 天' in gap['message'] and '少于 5 个' in gap['message']
    assert check['periods']['validation']['mean_gain'] == pytest.approx(.025)


@pytest.mark.parametrize('train_gain,valid_gain,code', [
    (.04, .005, 'gain_disappeared'), (.04, .01, 'gain_shrank'), (0, .08, 'high_validation_gain'),
])
def test_injected_limits_and_rule_boundaries(train_gain, valid_gain, code):
    limits = CheckThresholds(min_valid_days=1, min_shared_instruments=2)
    check = basic_check(*inputs(days('train', .02, .02 + train_gain, 1, 2) +
                                days('validation', .01, .01 + valid_gain, 1, 2)), limits)
    assert [trigger['code'] for trigger in check['triggers']] == [code]
    assert check['thresholds'] == limits.model_dump()
    assert check['absolute_gain_change'] == pytest.approx(abs(train_gain - valid_gain))


def test_only_paired_days_count_and_each_day_has_equal_weight():
    rows = days('train', 0, .02, 4)
    rows[1].update(rank_ic_a=.02, rank_ic_b=.10, delta_b_minus_a=.08, valid_count=900)
    rows[2].update(rank_ic_a=None, delta_b_minus_a=None, status='unavailable', reasons=['constant_control'])
    rows[3].update(status='unavailable', valid_count=0, reasons=['label_boundary_purged'])
    check = basic_check(*inputs(rows + days('validation', 0, .05)))
    p = check['periods']['train']
    assert (p['valid_days'], p['low_breadth_days'], p['unscorable_days']) == (2, 0, 1)
    assert (p['mean_rank_ic_a'], p['mean_rank_ic_b'], p['mean_gain']) == pytest.approx((.01, .06, .05))


def test_missing_daily_history_and_missing_return_still_produce_a_check():
    daily, evaluation = inputs([], None)
    daily = {'status': 'unavailable', 'experiment_artifact_id': daily['experiment_artifact_id']}
    check = basic_check(daily, evaluation)
    assert check['status'] == 'insufficient_evidence'
    assert [r['code'] for r in check['evidence_gaps']] == ['missing_daily_rank_ic', 'missing_return']
    assert check['periods']['train']['mean_gain'] is check['absolute_gain_change'] is None
    assert not check['triggers']
