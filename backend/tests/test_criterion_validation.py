from copy import deepcopy
from hashlib import sha256

import pytest

from app.research_v2.contracts import ResearchError
from app.research_v2.criterion_validation import (
    CriterionAssessment, audit_criteria, criterion_catalog, render_criterion_stop, resolve_observation,
)


@pytest.fixture
def facts():
    return {
        'hypotheses': [{'id': 'first-h', 'iteration': 1}, {'id': 'second-h', 'iteration': 2}],
        'evidence': [
            {'id': f'{name}-result', 'quality': 'verified', 'observations': {
                'hypothesis_id': f'{name}-h', 'timing': {'p95': duration, 'observations': 120},
                'failure_count': failures, 'backup_healthy': True, 'secondary': None,
            }}
            for name, duration, failures in [('first', 11.0, 1), ('second', 13.0, 6)]
        ],
        'measurement_criteria': [
            {'evidence_id': 'first-result', 'success_criteria': ['以同一计时协议给出分位数和样本量。'],
             'failure_criteria': ['丢失主要计时器数据时重采样。']},
            {'evidence_id': 'second-result', 'success_criteria': ['与第一轮采用同一计时协议。'],
             'failure_criteria': ['故障超过五次或备用系统不可用时，停止本次测试。']},
        ],
    }


def assess(facts):
    statuses = ['met', 'not_met', 'met', 'met']
    paths = [['/timing'], ['/timing/observations'], ['/timing', 'first-result#/timing'],
             ['/failure_count', '/backup_healthy']]
    assessments = []
    for row, status, pointers in zip(criterion_catalog(facts), statuses, paths, strict=True):
        refs = [row['evidence_id']]
        if len(pointers) > 1 and '#' in pointers[-1]:
            refs.append('first-result')
        atoms = [dict(atom_id=atom['atom_id'], status='met' if index == 0 or not
                      facts['evidence'][1]['observations']['backup_healthy'] else 'not_met',
                      observation_paths=[pointers[index]]) for index, atom in enumerate(row.get('logic', {}).get('atoms', []))]
        assessments.append(CriterionAssessment(criterion_id=row['criterion_id'], status=status,
                                               evidence_refs=refs, observation_paths=pointers, atoms=atoms))
    return assessments


def test_registration_is_verbatim_scoped_and_stable(facts):
    registered = criterion_catalog(facts)
    assert [c['iteration'] for c in registered] == [1, 1, 2, 2]
    row = registered[-1]
    assert row['text'] == facts['measurement_criteria'][1]['failure_criteria'][0]
    assert row['source_sha256'] == sha256(row['text'].encode()).hexdigest()
    assert len({c['criterion_id'] for c in registered}) == len(registered)
    shuffled = {**facts, 'evidence': list(reversed(facts['evidence'])),
                'measurement_criteria': list(reversed(facts['measurement_criteria']))}
    assert {c['criterion_id'] for c in registered} == {c['criterion_id'] for c in criterion_catalog(shuffled)}
    changed = deepcopy(facts)
    changed['measurement_criteria'][1]['failure_criteria'][0] = row['text'].replace('或', '且')
    other = criterion_catalog(changed)[-1]
    assert other['criterion_id'] != row['criterion_id'] and other['source_sha256'] != row['source_sha256']


@pytest.mark.parametrize('backup_healthy', [True, False])
def test_stop_preserves_registered_or_when_one_or_both_conditions_hold(facts, backup_healthy):
    facts['evidence'][1]['observations']['backup_healthy'] = backup_healthy
    claims = assess(facts)
    stop = claims[-1].criterion_id
    receipt = audit_criteria(facts, claims, claims, [stop])
    rendered = render_criterion_stop(receipt, '本次测试到此结束。')
    assert rendered == '本次测试到此结束。\n\n第 2 轮失败判据 1（已满足）\n「故障超过五次或备用系统不可用时，停止本次测试。」'
    assert [v['value'] for v in receipt['criteria'][-1]['observations']] == [6, backup_healthy]
    assert receipt['criteria'][2]['text'] == '与第一轮采用同一计时协议。'
    assert [v['value']['p95'] for v in receipt['criteria'][2]['observations']] == [13.0, 11.0]
    assert render_criterion_stop(audit_criteria(facts, claims, claims, []), '暂时停止。') == '暂时停止。'


def test_disagreement_on_nonstop_clause_is_explicit_and_cannot_authorize_stop(facts):
    first = assess(facts)
    second = first.copy()
    second[2] = first[2].model_copy(update={'status': 'undetermined'})
    result = audit_criteria(facts, first, second, [first[-1].criterion_id])['criteria'][2]
    assert (result['status'], result['author_status'], result['independent_status']) == ('undetermined', 'met', 'undetermined')
    with pytest.raises(ResearchError) as exc:
        audit_criteria(facts, first, second, [first[2].criterion_id])
    assert exc.value.code == 'CRITERION_DISAGREEMENT'
    with pytest.raises(ResearchError) as exc:
        audit_criteria(facts, first, first, [first[1].criterion_id])
    assert exc.value.code == 'CRITERION_STOP_INVALID'


@pytest.mark.parametrize('change,code', [
    ('missing', 'CRITERION_COVERAGE'), ('duplicate', 'CRITERION_COVERAGE'), ('foreign_ref', 'CRITERION_EVIDENCE'),
    ('foreign_scope', 'CRITERION_EVIDENCE'), ('missing_path', 'CRITERION_EVIDENCE'),
    ('duplicate_stop', 'CRITERION_STOP_INVALID'), ('invented_stop', 'CRITERION_STOP_INVALID'),
])
def test_invalid_frozen_rule_source_or_observation_cannot_authorize_stop(facts, change, code):
    claims = assess(facts)
    readers = list(claims)
    stops = [claims[-1].criterion_id]
    if change == 'missing':
        readers.pop()
    elif change == 'duplicate':
        readers[0] = readers[1]
    elif change == 'foreign_ref':
        readers[-1] = readers[-1].model_copy(update={'evidence_refs': ['other-session']})
    elif change == 'foreign_scope':
        readers[-1] = readers[-1].model_copy(update={'evidence_refs': ['first-result'],
                                                    'observation_paths': ['first-result#/failure_count']})
    elif change == 'missing_path':
        readers[-1] = readers[-1].model_copy(update={'observation_paths': ['/invented']})
    elif change == 'duplicate_stop':
        stops += stops
    else:
        stops = ['not-a-registered-rule']
    with pytest.raises(ResearchError) as exc:
        audit_criteria(facts, claims, readers, stops)
    assert exc.value.code == code


def test_missing_historical_iteration_is_not_guessed_and_absent_data_stays_unresolved(facts):
    facts['hypotheses'] = []
    row = criterion_catalog(facts)[0]
    assert row['iteration'] is None
    claims = assess(facts)
    claims[0] = CriterionAssessment(criterion_id=row['criterion_id'], status='undetermined',
                                    evidence_refs=['first-result'], observation_paths=[])
    assert audit_criteria(facts, claims, claims, [])['criteria'][0]['status'] == 'undetermined'
    assert not criterion_catalog({'evidence': [], 'measurement_criteria': []})


def test_pointer_resolution_confirms_zero_false_null_and_rejects_absence_or_invalid_index():
    observed = {'a/b': {'~': [False, 0, None]}}
    assert resolve_observation(observed, '/a~1b/~0/0') is False
    assert resolve_observation(observed, '/a~1b/~0/1') == 0
    assert resolve_observation(observed, '/a~1b/~0/2') is None
    for pointer in ('', '/', '/a~2b', '/a~1b/~0/02', '/a~1b/~0/-1', '/missing'):
        with pytest.raises(ValueError):
            resolve_observation(observed, pointer)
