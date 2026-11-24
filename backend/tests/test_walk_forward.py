from types import SimpleNamespace
import pandas as pd
import pytest
from app.research_v2.walk_forward import RollingRule, windows, score, decision

RULE = RollingRule(min_valid_days=1)
def rows(t, v):
    return [dict(split=s, valid_count=5, rank_ic_a=0., rank_ic_b=x, delta_b_minus_a=x, status='ok', reasons=[])
            for s,x in [('train', t), ('validation', v)]]

@pytest.mark.parametrize('hits', range(4))
def test_decision(hits):
    spans = [score({'number':i+1}, rows(.02, .005 if i < hits else .00500000000001), RULE) for i in range(3)]
    result = decision(spans, RULE)
    assert result['hits'] == hits
    assert result['status'] == ('stopped' if hits >= 2 else 'passed')
    assert decision(spans[:2], RULE)['status'] == 'insufficient'
    assert score({}, rows(.01999999999999, 0), RULE)['hit'] is False
    assert score({}, [], RULE)['hit'] is None

def test_approved_windows():
    days = pd.bdate_range('2018-01-01','2018-08-01').strftime('%Y-%m-%d').tolist()
    settings = SimpleNamespace(train_start=days[0], train_end=days[39], valid_start=days[40], valid_end=days[109])
    folds, reason = windows(days, settings)
    assert not reason
    assert [(w['score_start'], w['score_end']) for w in folds] == [(days[40],days[63]),(days[64],days[86]),(days[87],days[109])]
    assert folds[-1]['train_label_end'] == days[84] and folds[-1]['score_label_end'] == days[107]
    assert windows(days[:43],settings)[1]
    settings.valid_start=days[42]
    assert windows(days,settings)[1]

