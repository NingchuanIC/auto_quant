import pytest

from app.research_v2.conclusion_evidence import (
    MeasurementBasis, audit_measurement_basis, interval_relation, measurement_catalog,
)
from app.research_v2.contracts import ResearchError
from app.research_v2.store import SessionStore


def add_measurement(records, key, bounds, metric='rank_ic', direction='unknown'):
    estimate = dict(zip(('ci95_low', 'mean', 'ci95_high'), bounds))
    estimate.update(metric=metric, days=30, rows=450, hac_lag=2)
    records.put('artifact', {'id': 'hyp-' + key, 'content': {
        'hypothesis_description': '动量与后续收益的关系',
        'factor_specifications': [{'factor_id': 'momentum', 'expected_direction': direction}],
    }})
    records.put('evidence', {
        'id': key, 'artifact_id': 'art-' + key, 'kind': 'StageMeasurement', 'quality': 'verified',
        'observations': {'factor_id': 'momentum', 'hypothesis_id': 'hyp-' + key,
                         'expression': '$close / Ref($close, 5) - 1', 'statistics': {'estimates': [estimate]}},
    })


def basis(refs, direction='positive', inference='directional_association', metric='rank_ic'):
    return MeasurementBasis(expected_direction=direction, inference=inference,
                            comparisons=[{'evidence_id': ref, 'metric': metric} for ref in refs])


def test_lower_group_spread_direction_is_relative_to_the_registered_raw_signal(tmp_path):
    store = SessionStore(tmp_path / 'lower-group.db')
    with store.transaction(store.create('实验', 'stock')['id']) as records:
        add_measurement(records, 'spread', (.02, .03, .05), 'low_minus_rest', direction='negative')
        lower_spread = basis(['spread'], direction='negative', metric='low_minus_rest')
        audit = audit_measurement_basis(records, 'supported', ['spread'], lower_spread)
        assert audit['comparisons'][0]['interval_relation'] == 'above_zero'
        with pytest.raises(ResearchError, match='区间'):
            audit_measurement_basis(records, 'contradicted', ['spread'], lower_spread)


def test_null_crossing_bounds_do_not_prove_opposite_mixed_or_equivalence(tmp_path):
    store = SessionStore(tmp_path / 'evidence.db')
    session = store.create('实验', 'stock')
    with store.transaction(session['id']) as records:
        add_measurement(records, 'first', (-.21, -.11, .03))
        add_measurement(records, 'second', (-.04, .02, .08))
        refs = ['first', 'second']
        for outcome in ('contradicted', 'supported', 'mixed'):
            with pytest.raises(ResearchError) as err:
                audit_measurement_basis(records, outcome, refs, basis(refs))
            assert err.value.code == 'CONCLUSION_INTERVAL_MISMATCH'
            assert 'contains_zero' in str(err.value) and 'inconclusive' not in str(err.value)
        for mode in ('equivalence', 'mechanism_exclusion'):
            with pytest.raises(ResearchError) as err:
                audit_measurement_basis(records, 'inconclusive', refs, basis(refs, inference=mode))
            assert err.value.code == 'CONCLUSION_DESIGN_MISMATCH'
        audit = audit_measurement_basis(records, 'inconclusive', refs, basis(refs))
        assert [(c['mean'], c['interval_relation']) for c in audit['comparisons']] == [(-.11, 'contains_zero'), (.02, 'contains_zero')]


def test_signed_direction_is_relative_to_registered_hypothesis_and_all_cited_comparisons(tmp_path):
    store = SessionStore(tmp_path / 'evidence.db')
    with store.transaction(store.create('实验', 'stock')['id']) as records:
        add_measurement(records, 'negative', (-.21, -.11, -.03), direction='negative')
        add_measurement(records, 'positive', (.01, .02, .08), direction='negative')
        add_measurement(records, 'unresolved', (None, .03, None), direction='negative')
        for outcome, refs in [('supported', ['negative', 'unresolved']), ('contradicted', ['positive']),
                              ('mixed', ['negative', 'positive']), ('inconclusive', ['unresolved'])]:
            result = audit_measurement_basis(records, outcome, refs, basis(refs, direction='negative'))
            assert [c['evidence_id'] for c in result['comparisons']] == refs
        with pytest.raises(ResearchError, match='方向'):
            audit_measurement_basis(records, 'contradicted', ['negative'], basis(['negative']))
        assert {m['registered_expectation'] for m in measurement_catalog(records)} == {'negative'}
        with pytest.raises(ResearchError, match='缺少对应'):
            audit_measurement_basis(records, 'supported', ['negative', 'positive'], basis(['negative'], direction='negative'))
        with pytest.raises(ResearchError, match='只能计一次'):
            audit_measurement_basis(records, 'supported', ['negative'], basis(['negative', 'negative'], direction='negative'))
        with pytest.raises(ResearchError, match='未测量'):
            audit_measurement_basis(records, 'inconclusive', ['negative'], basis(['negative'], direction='negative', metric='ic'))


def test_derived_records_cannot_substitute_for_their_measurements_and_schemas_remain_scoped(tmp_path):
    store = SessionStore(tmp_path / 'evidence.db')
    with store.transaction(store.create('实验', 'stock')['id']) as records:
        records.put('evidence', {'id': 'reflection', 'kind': 'StageReflection', 'quality': 'verified'})
        assert audit_measurement_basis(records, 'inconclusive', ['reflection'], None) is None
        for kind in ['StageHypothesis', 'StagePreparation', 'StageReflection', 'ResearchReport']:
            records.put('evidence', {'id': kind, 'kind': kind, 'quality': 'verified'})
            with pytest.raises(ResearchError) as err:
                audit_measurement_basis(records, 'supported', [kind], None)
            assert err.value.code == 'CONCLUSION_EVIDENCE_MISSING'
        add_measurement(records, 'direct', (-.01, .02, .05))
        with pytest.raises(ResearchError) as err:
            audit_measurement_basis(records, 'supported', ['reflection'], None)
        assert err.value.code == 'CONCLUSION_EVIDENCE_MISSING'
        records.put('evidence', {'id': 'portfolio', 'kind': 'StageEvaluation', 'quality': 'verified',
                                 'observations': {'control': {'ic': .05}, 'experiment': {'ic': .08}}})
        assert audit_measurement_basis(records, 'inconclusive', ['portfolio'], None) is None
        with pytest.raises(ResearchError, match='缺少'):
            audit_measurement_basis(records, 'supported', ['direct'], None)


@pytest.mark.parametrize('kind', ['StageEvaluation', 'StageDiagnostic', 'StageExperiment', 'SignalEvaluation',
                                  'FitDiagnostics', 'RobustnessResult', 'BacktestResult', 'RegimeResult'])
def test_a_measured_subclaim_and_the_overall_model_comparison_are_checked_separately(tmp_path, kind):
    store = SessionStore(tmp_path / 'evidence.db')
    with store.transaction(store.create('模型是否提升', 'stock')['id']) as records:
        add_measurement(records, 'factor-return', (-.03, .01, .05))
        observations = ({'groups': [{'group': 'control', 'best_metrics': {'valid_mse': .02}},
                                    {'group': 'experiment', 'best_metrics': {'valid_mse': .01}}]}
                        if kind == 'StageExperiment' else {'control': .1, 'experiment': .3})
        records.put('evidence', {'id': 'model-result', 'kind': kind, 'quality': 'verified',
                                 'observations': observations})
        refs = ['factor-return', 'model-result']
        direct = basis(['factor-return'])
        with pytest.raises(ResearchError, match='区间'):
            audit_measurement_basis(records, 'supported', refs, direct)

        def component(outcome, primary):
            return MeasurementBasis(**{**direct.model_dump(), 'context': {
                'claim': '单因子是否与后续收益呈正向关系', 'outcome': outcome, 'primary_evidence_refs': primary}})

        scoped = component('inconclusive', ['model-result'])
        audit = audit_measurement_basis(records, 'supported', refs, scoped)
        assert audit['measured_outcome'] == 'inconclusive' and audit['context']['primary_evidence_refs'] == ['model-result']
        # The narrower statistical assertion still has to pass exactly the same interval checks.
        with pytest.raises(ResearchError, match='区间'):
            audit_measurement_basis(records, 'supported', refs, component('supported', ['model-result']))
        for omitted, scope in [(['factor-return'], scoped), (refs, component('inconclusive', ['factor-return']))]:
            with pytest.raises(ResearchError, match='主判断'):
                audit_measurement_basis(records, 'supported', omitted, scope)
        # Adding a tool-availability result or an empty record cannot unlock a different label.
        for invalid_kind, observations in [('ValidatedFactor', {'finite_rows': 20}), ('StagePreparation', {'ready': True}),
                                          ('StageDiagnostic', {'status': 'ok'}), ('StageEvaluation', {}),
                                          ('StageExperiment', {'groups': [{'best_iteration': 8, 'best_metrics': {}}]})]:
            records.put('evidence', {'id': 'model-result', 'kind': invalid_kind, 'quality': 'verified',
                                     'observations': observations}, update=True)
            with pytest.raises(ResearchError, match='主判断'):
                audit_measurement_basis(records, 'supported', refs, scoped)
            with pytest.raises(ResearchError, match='实测结果'):
                audit_measurement_basis(records, 'supported', ['model-result'], None)


@pytest.mark.parametrize('bounds,expected', [
    ((0., .001, .01), 'contains_zero'), ((-.01, -.001, 0.), 'contains_zero'),
    ((0., 0., 0.), 'contains_zero'), ((.01, .02, .03), 'above_zero'),
    ((.01, .02, .015), 'unavailable'), ((None, None, None), 'unavailable'),
])
def test_interval_at_or_across_null_and_malformed_values(bounds, expected):
    entry = dict(zip(('ci95_low', 'mean', 'ci95_high'), bounds), rows=200, days=20)
    assert interval_relation(entry) == expected
