"""Offline checks for the opt-in live evaluation, never calls a model."""
from tests.evaluate_hypothesis_translation import cases, compare


def test_all_thirty_cases_have_unique_names_and_valid_targets():
    items = cases()
    assert [item[0] for item in items] == list(range(1, 31))
    assert len({item[1] for item in items}) == 30
    from app.integrations.qlib.expressions import validate_expression
    for _, _, _, expression in items:
        validate_expression(expression)


def test_comparison_detects_changed_window_and_accepts_reordered_product():
    assert compare('Mean($close, 20)*$volume', '$volume*Mean($close,20)')
    assert not compare('Mean($close, 10)*$volume', '$volume*Mean($close,20)')


def test_comparison_detects_conditional_difference():
    assert not compare('If($pe>0,$close,0)', 'If($pe>=0,$close,0) + 1')


def test_comparison_exercises_zero_volatility_guard():
    assert not compare('If(Std($change,20)>=0,$close,0)',
                       'If(Std($change,20)>1e-12,$close,0)')


def test_epsilon_must_not_turn_flat_close_into_negative_return():
    assert not compare('If($close/(Ref($close,20)+1e-12)-1<0,1,0)',
                       'If($close/Ref($close,20)-1<0,1,0)')


def test_comparison_covers_inclusive_zero_boundary():
    assert not compare('If($dv_ratio>0,$close,0)', 'If($dv_ratio>=0,$close,0)')


def test_comparison_distinguishes_price_and_volume_trend():
    assert not compare('If(WMA($close,5)>WMA($close,20),1,0)',
                       'If(WMA($volume,5)>WMA($volume,20),1,0)')
