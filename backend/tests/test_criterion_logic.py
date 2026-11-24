import pytest

from app.research_v2.contracts import ResearchError
from app.research_v2.criterion_logic import combine, compile_condition
from app.research_v2.criterion_validation import CriterionAssessment, audit_criteria, criterion_catalog


def criterion_case(register, values, pointers, atom_states, reported='met'):
    facts = {'evidence': [{'id': 'test', 'quality': 'verified', 'observations': values}],
             'measurement_criteria': [{'evidence_id': 'test', 'failure_criteria': [register]}]}
    row, = criterion_catalog(facts)
    claim = CriterionAssessment(criterion_id=row['criterion_id'], status=reported, evidence_refs=['test'],
        observation_paths=pointers, atoms=[{'atom_id': atom['atom_id'], 'status': state, 'observation_paths': [p]}
            for atom, p, state in zip(row['logic']['atoms'], pointers, atom_states, strict=True)])
    return facts, row, claim


@pytest.mark.parametrize('op,values,expected', [
    ('and', [4, 9], 'not_met'), ('or', [4, 9], 'met'), ('and', [9, 22], 'not_met'), ('or', [9, 22], 'met'),
    ('and', [4, 22], 'met'), ('or', [4, 22], 'met'), ('and', [9, 9], 'not_met'), ('or', [9, 9], 'not_met'),
])
def test_wrong_reader_labels_cannot_override_bilateral_scalar_bindings(op, values, expected):
    clause = f'If count below 5 {op} duration above 20 milliseconds, stop the test.'
    facts, row, first = criterion_case(clause, dict(zip(['item_count', 'duration_ms'], values)),
                                      ['/item_count', '/duration_ms'], ['undetermined', 'met'])
    other = first.model_copy(update={'status': 'not_met'})
    result = audit_criteria(facts, [first], [other], [])['criteria'][0]
    assert result['status'] == expected
    assert result['author_status'] == 'met' and result['independent_status'] == 'not_met'
    assert [a['method'] for a in result['logic']['atoms']] == ['numeric_threshold'] * 2
    if expected == 'met':
        assert audit_criteria(facts, [first], [other], [row['criterion_id']])['stop_refs']
    else:
        with pytest.raises(ResearchError):
            audit_criteria(facts, [first], [other], [row['criterion_id']])


@pytest.mark.parametrize('source', [
    '若输出超过限制且负载上升或主机断开，停止任务。', '若(主机健康或链路健康)且超时，停止任务。',
    '平均数或中位数必须为正。', 'If rate above 10 or below 2, stop.',
    '若输入或输出超过 5 毫秒，停止。', 'If sensor or actuator pressure exceeds 4, stop.',
    '若链路未就绪或许会超时，结束测试。', '若温度过高或电路已断开，若备份不可用则停止。',
])
def test_ambiguous_or_non_conditional_registration_is_not_compiled(source):
    assert compile_condition(source, 'ref') is None


def test_unresolved_atom_remains_unknown_and_explicit_false_short_circuits_and():
    assert combine('and', ['met', 'undetermined']) == 'undetermined'
    assert combine('and', ['not_met', 'undetermined']) == 'not_met'
    assert combine('or', ['not_met', 'undetermined']) == 'undetermined'
    assert combine('or', ['met', 'undetermined']) == 'met'


def test_incompatible_units_never_turn_shared_numeric_text_into_threshold_proof():
    facts, row, claim = criterion_case('若采样次数少于 5 或持续时长超过 20 毫秒，停止校准。',
        {'record_count': 10, 'duration_s': 1}, ['/record_count', '/duration_s'], ['met', 'met'])
    result = audit_criteria(facts, [claim], [claim], [])['criteria'][0]
    assert result['logic']['atoms'][0]['method'] == 'numeric_threshold'
    assert result['logic']['atoms'][1]['method'] == 'unresolved'
    assert result['status'] == 'undetermined'
    with pytest.raises(ResearchError):
        audit_criteria(facts, [claim], [claim], [row['criterion_id']])


def test_opaque_atoms_require_separate_observations_and_missing_atoms_cannot_publish():
    facts, _, claim = criterion_case('若链路断开或缓存未就绪，停止这项测试。',
        {'link_up': False, 'cache_ready': True}, ['/link_up', '/cache_ready'], ['met', 'not_met'])
    result = audit_criteria(facts, [claim], [claim], [])['criteria'][0]
    assert result['logic']['operator'] == 'or' and result['status'] == 'met'
    assert [a['text'] for a in result['logic']['atoms']] == ['链路断开', '缓存未就绪']
    assert [a['method'] for a in result['logic']['atoms']] == ['paired_reading', 'paired_reading']
    with pytest.raises(ResearchError) as missing:
        audit_criteria(facts, [claim], [claim.model_copy(update={'atoms': []})], [])
    assert missing.value.code == 'CRITERION_ATOM_COVERAGE'
