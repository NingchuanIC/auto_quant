import pytest

from app.research_v2.conclusion_review import digest
from app.research_v2.contracts import ResearchError
from app.research_v2.criterion_publication import validate_criterion_publication
from app.research_v2.criterion_resume import reading_packets, recover_reading
from app.research_v2.criterion_review import ClosingDraft, bind_stop
from app.research_v2.criterion_validation import criterion_catalog
from app.research_v2.criterion_witnesses import (
    IndexedWitnessSelections, PacketWitnessSelections, WitnessSelections, indexed_witnesses, verified_subset,
)
from app.research_v2.store import SessionStore


@pytest.mark.parametrize('schema', [WitnessSelections, IndexedWitnessSelections, PacketWitnessSelections])
def test_invalid_owner_witness_only_abstains_on_its_clause_and_cannot_be_reused(tmp_path, schema):
    store = SessionStore(tmp_path / 'study')
    sid = store.create('多阶段设备校准', 'stock')['id']
    facts = {'evidence': [{'id': 'ready', 'kind': 'Preparation', 'quality': 'verified', 'observations': {'ready': True}},
                          {'id': 'result', 'kind': 'Calibration', 'quality': 'verified', 'observations': {'seconds': 5}}],
             'measurement_criteria': [{'evidence_id': 'ready', 'success_criteria': ['记录准备状态'],
                                       'failure_criteria': ['若校准时间超过五秒，停止校准。']}]}
    catalog = criterion_catalog(facts)
    first, second = [row['criterion_id'] for row in catalog]
    records_by_id = {e['id']: e for e in facts['evidence']}
    if schema is PacketWitnessSelections:
        records_by_id['ready']['observations'].update({f'sensor{n}': n for n in range(40)})
    index = indexed_witnesses(records_by_id)
    ids = {w['evidence_id']: w['id'] for w in index}
    wire = schema.model_validate({'readings': [
        {'criterion_id': first, 'status': 'met', 'stop_scope': 'none',
         'witness_ids': [w['id'] for w in index if w['evidence_id'] == 'ready'], 'atoms': []},
        {'criterion_id': second, 'status': 'met', 'stop_scope': 'line', 'witness_ids': [ids['result']], 'atoms': []},
    ]})
    batch, issues = verified_subset(wire, index, catalog, records_by_id)
    assert list(issues) == [second]
    assert [r.status for r in batch.readings] == ['met', 'undetermined']
    assert batch.readings[1].stop_scope == 'none' and batch.readings[1].observation_paths == []
    draft = ClosingDraft(outcome='inconclusive', answer='现有证据不足。', researcher_reason='本次记录结束。', stop_refs=[],
                         evidence_refs=['ready'], limitations=[])
    with pytest.raises(ResearchError) as blocked:
        bind_stop(facts, [batch.readings, batch.readings], draft.model_copy(update={'stop_refs': [second]}))
    assert blocked.value.code == 'CRITERION_STOP_INVALID'
    decision, check = bind_stop(facts, [batch.readings, batch.readings], draft)
    assert 'verification_issues' not in check['criteria'][0] and check['criteria'][1]['verification_issues']
    prior = {'id': 'prior', 'source': 'conclusion_revision', 'status': 'failed', 'base_turn_id': 'v2',
             'evidence_sha256': digest(facts), 'frozen': facts}
    current = {**prior, 'id': 'current', 'status': 'running'}
    calls = []
    text = {'position': 'undetermined', 'discrepancies': [], 'design_claims': [], 'unbound_rule_claims': []}
    with store.transaction(sid) as records:
        records.put('turn', prior)
        records.put('turn', current)
        for role in ('criterion_assessor', 'criterion_verifier'):
            for attempt in (1, 2):
                records.event('agent.activity', {'name': 'criterion_reference_rejected', 'role': role,
                              'evidence_id': 'ready', 'turn_id': prior['id'], 'attempt': attempt,
                              'submission': wire.model_dump(), 'error': issues[second]})
            call = {'role': role, 'response_id': role, 'status': 'success', 'attempt': 3}
            calls.append(call)
            records.event('agent.activity', {'name': 'conclusion_model_response', 'turn_id': 'prior', **call})
            records.event('agent.activity', {'name': 'criterion_reference_rejected', 'role': role,
                          'evidence_id': 'ready', 'turn_id': prior['id'], 'attempt': 3,
                          'submission': wire.model_dump(), 'error': issues[second]})
            records.event('agent.activity', {'name': 'criterion_reading', 'turn_id': 'prior', 'role': role,
                          'evidence_id': 'ready', 'response_id': role, 'wire_submission': wire.model_dump(),
                          'wire_schema_sha256': digest(schema.model_json_schema()),
                          'unverified_readings': issues, 'submission': batch.model_dump()})
        selector = {'role': 'stop_selector', 'response_id': 'current-selector', 'status': 'success'}
        calls.append(selector)
        records.event('agent.activity', {'name': 'conclusion_model_response', 'turn_id': 'prior', **selector})
        records.event('agent.activity', {'name': 'criterion_stop_selection', 'turn_id': 'prior',
                      'response_id': selector['response_id'], 'stop_refs': draft.stop_refs})
        records.event('agent.activity', {'name': 'criterion_accepted', 'draft': draft.model_dump(), 'turn_id': 'prior',
                      'text_check_sha256': digest(text), 'submission_sha256': digest(decision.model_dump())})
        audit = {'version': 2, 'criterion_check': check, 'text_check': text, 'calls': calls}
        validate_criterion_publication(records, 'prior', facts, decision, audit)
        mutations = [
            ("DELETE FROM events WHERE json_extract(payload,'$.name')='criterion_stop_selection'", ()),
            ("UPDATE events SET payload=json_set(payload,'$.stop_refs',json_array('forged')) "
             "WHERE json_extract(payload,'$.name')='criterion_stop_selection'", ()),
            ("UPDATE events SET payload=json_set(payload,'$.response_id','earlier-author') "
             "WHERE json_extract(payload,'$.name')='criterion_stop_selection'", ()),
            ("DELETE FROM events WHERE json_extract(payload,'$.name')='criterion_reference_rejected' "
             "AND json_extract(payload,'$.attempt')=2", ()),
            ("UPDATE events SET payload=json_set(payload,'$.submission.readings[0].status','not_met') "
             "WHERE json_extract(payload,'$.name')='criterion_reference_rejected' AND json_extract(payload,'$.attempt')=3",
             ()),
        ]
        for mutate, parameters in mutations:
            records.conn.execute('SAVEPOINT original_history')
            records.conn.execute(mutate, parameters)
            with pytest.raises(ResearchError) as refused:
                validate_criterion_publication(records, 'prior', facts, decision, audit)
            assert refused.value.code == 'CRITERION_PUBLICATION_MISMATCH'
            records.conn.execute('ROLLBACK TO original_history')
            records.conn.execute('RELEASE original_history')
        packet = reading_packets(facts, catalog)['ready']
        assert recover_reading(records, current, packet, 'criterion_verifier', 'test-model') is None
        check['criteria'][1].pop('verification_issues')
        with pytest.raises(ResearchError) as tampered:
            validate_criterion_publication(records, 'prior', facts, decision, audit)
        assert tampered.value.code == 'CRITERION_PUBLICATION_MISMATCH'


@pytest.mark.parametrize('schema', [IndexedWitnessSelections, PacketWitnessSelections])
def test_indexed_witness_budget_is_checked_per_clause_after_deduplication(schema):
    evidence = {'owner': {'id': 'owner', 'quality': 'verified', 'observations': {str(n): n for n in range(40)}}}
    facts = {'evidence': list(evidence.values()), 'measurement_criteria': [
        {'evidence_id': 'owner', 'success_criteria': ['记录温度', '记录振幅', '记录湿度'], 'failure_criteria': []}]}
    catalog = criterion_catalog(facts)
    index = indexed_witnesses(evidence)
    choices = [[1] * 40, list(range(1, 41)), list(range(1, 31)) + [41]]
    wire = schema.model_validate({'readings': [
        {'criterion_id': row['criterion_id'], 'status': 'met', 'stop_scope': 'line', 'witness_ids': ids}
        for row, ids in zip(catalog, choices, strict=True)]})
    batch, issues = verified_subset(wire, index, catalog, evidence)
    checked, overflow, unknown = batch.readings
    assert checked.status == 'met' and checked.observation_paths == [index[0]['path']]
    if schema is PacketWitnessSelections:
        assert overflow.status == 'met' and overflow.observation_paths == [w['path'] for w in index]
        assert list(issues) == [unknown.criterion_id]
    else:
        assert overflow.status == 'undetermined' and '30' in issues[overflow.criterion_id]['message']
    assert unknown.status == 'undetermined' and unknown.stop_scope == 'none'
    assert '41' in issues[unknown.criterion_id]['message']


@pytest.mark.parametrize('ids,expected', [([1] * 40, 'met'), (list(range(1, 41)), 'met'),
                                         (list(range(1, 31)) + [41], 'undetermined')])
def test_atom_witnesses_share_the_checked_path_budget(ids, expected):
    evidence = {'owner': {'id': 'owner', 'quality': 'verified', 'observations': {str(n): n for n in range(40)}}}
    facts = {'evidence': list(evidence.values()), 'measurement_criteria': [{'evidence_id': 'owner',
        'failure_criteria': ['If temperature below 20 or humidity above 65, stop the test.']}]}
    catalog = criterion_catalog(facts)
    row, = catalog
    atoms = [{'atom_id': a['atom_id'], 'status': 'met', 'witness_ids': ids} for a in row['logic']['atoms']]
    wire = PacketWitnessSelections.model_validate({'readings': [
        {'criterion_id': row['criterion_id'], 'status': 'met', 'stop_scope': 'line', 'witness_ids': [], 'atoms': atoms}]})
    batch, issues = verified_subset(wire, indexed_witnesses(evidence), catalog, evidence)
    checked, = batch.readings
    assert checked.status == expected and all(atom.status == expected for atom in checked.atoms)
    assert bool(issues) == (expected == 'undetermined')
    if expected == 'met':
        assert all(len(atom.observation_paths) == len(set(ids)) for atom in checked.atoms)
