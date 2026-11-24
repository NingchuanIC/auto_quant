from copy import deepcopy
import json

import pytest

from app.research_v2.conclusion_review import digest
from app.research_v2.criterion_publication import validate_criterion_publication
from app.research_v2.criterion_resume import reading_instruction, reading_packets, recover_reading
from app.research_v2.criterion_review import ClauseReading, ClauseReadings, ClosingDraft, _CLAUSE_REVIEW, bind_stop
from app.research_v2.criterion_validation import criterion_catalog
from app.research_v2.criterion_witnesses import (
    IndexedWitnessSelections, PacketWitnessSelections, WitnessSelections, cited_readings, indexed_witnesses,
)
from app.research_v2.contracts import ResearchError
from app.research_v2.store import SessionStore


def add_call(records, turn, role, packet, response_id, attempt=1, format_attempt=1, failure=False, indexed=False):
    instruction = reading_instruction(_CLAUSE_REVIEW, indexed)
    event = dict(name='conclusion_model_response', turn_id=turn['id'], role=role, model='test-model',
                 input_sha256=digest(packet), instruction=instruction, instruction_sha256=digest(instruction),
                 response_id=response_id, attempt=attempt, format_attempt=format_attempt, usage={'output_tokens': 25},
                 status='error' if failure else 'success')
    if failure:
        event['format_error'] = {'schema': 'ClauseReadings', 'issues': []}
    records.event('agent.activity', event)
    return event


@pytest.fixture
def stored(tmp_path):
    store = SessionStore(tmp_path / 'study')
    sid = store.create('设备计时项目', 'stock')['id']
    facts = {'evidence': [{'id': 'result', 'kind': 'Timing', 'quality': 'verified',
                          'observations': {'count': 20, **{f'time{n}': n for n in range(35)}}}],
             'measurement_criteria': [{'evidence_id': 'result', 'success_criteria': ['给出样本量']}]}
    catalog = criterion_catalog(facts)
    old = {'id': 't1', 'source': 'conclusion_revision', 'status': 'failed', 'base_turn_id': 'v2',
           'evidence_sha256': digest(facts), 'frozen': facts}
    new = {**old, 'id': 't2', 'status': 'running'}
    packet = reading_packets(facts, catalog)['result']
    reading = ClauseReading(criterion_id=catalog[0]['criterion_id'], status='met', evidence_refs=['result'],
                            observation_paths=['/count'], stop_scope='none')
    batch = ClauseReadings(readings=[reading])
    with store.transaction(sid) as records:
        records.put('turn', old)
        for role in ('criterion_assessor', 'criterion_verifier'):
            add_call(records, old, role, packet, role)
            records.event('agent.activity', {'name': 'criterion_reading', 'role': role, 'turn_id': old['id'],
                          'evidence_id': 'result', 'response_id': role, 'submission': batch.model_dump()})
        records.put('turn', new)
    return store, sid, old, new, packet, batch


@pytest.mark.parametrize('changed', ['model', 'input', 'instruction', 'schema', 'base', 'frozen', 'completed',
                                     'unbound', 'degraded'])
def test_only_same_frozen_input_and_protocol_can_be_reused(stored, changed):
    store, sid, old, new, packet, _ = stored
    role, model = 'criterion_assessor', 'test-model'
    with store.transaction(sid) as records:
        assert recover_reading(records, new, packet, role, model)
        if changed == 'model':
            model = 'other-model'
        elif changed == 'input':
            packet = {**packet, 'protocol_revision': True}
        elif changed in ('base', 'frozen'):
            new = {**new, **({'base_turn_id': 'v3'} if changed == 'base' else {'frozen': {}})}
        elif changed == 'completed':
            records.put('turn', {**old, 'status': 'completed'}, update=True)
        else:
            name = 'conclusion_model_response' if changed == 'instruction' else 'criterion_reading'
            seq, data = records.conn.execute("""
                SELECT seq,payload FROM events WHERE session_id=? AND json_extract(payload,'$.role')=?
                  AND json_extract(payload,'$.name')=? ORDER BY seq LIMIT 1
            """, (sid, role, name)).fetchone()
            payload = json.loads(data)
            if changed == 'instruction':
                payload['instruction'] += 'changed'
            elif changed == 'schema':
                payload['schema_sha256'] = 'another-schema'
            elif changed == 'degraded':
                payload['unverified_readings'] = {packet['clauses'][0]['criterion_id']: {'code': 'CRITERION_EVIDENCE'}}
            else:
                payload['submission']['readings'][0]['observation_paths'] = ['/unknown']
            records.conn.execute('UPDATE events SET payload=? WHERE seq=?', (json.dumps(payload), seq))
        assert recover_reading(records, new, packet, role, model) is None


@pytest.mark.parametrize('wire_schema', [None, WitnessSelections, IndexedWitnessSelections, PacketWitnessSelections])
def test_reference_and_format_repairs_are_bound_to_the_event_stream(stored, wire_schema):
    store, sid, old, new, packet, batch = stored
    role = 'criterion_verifier'
    indexed = wire_schema is not None
    with store.transaction(sid) as records:
        records.conn.execute("DELETE FROM events WHERE session_id=? AND json_extract(payload,'$.role')=?", (sid, role))
        add_call(records, old, role, packet, 'rejected-response')
        invalid = batch.model_dump()
        invalid['readings'][0]['observation_paths'] = ['/missing']
        key = batch.readings[0].criterion_id
        reason = {'code': 'CRITERION_EVIDENCE', 'message': f'{key} 的 /missing 无法定位：记录中不存在这个观测字段'}
        records.event('agent.activity', {'name': 'criterion_reference_rejected', 'role': role,
                      'turn_id': old['id'], 'attempt': 1, 'evidence_id': 'result', 'error': reason, 'submission': invalid})
        correction = {**packet, 'reference_error': reason, 'previous_readings': invalid}
        extra = {}
        if indexed:
            index = indexed_witnesses({e['id']: e for e in old['frozen']['evidence']})
            correction['witness_index'] = index
            numbers = [index[0]['id']] * (40 if wire_schema is IndexedWitnessSelections else 1)
            if wire_schema is PacketWitnessSelections:
                numbers = [w['id'] for w in index]
            selected = wire_schema.model_validate({'readings': [{'criterion_id': key, 'status': 'met',
                'stop_scope': 'none', 'witness_ids': numbers, 'atoms': []}]})
            batch = cited_readings(selected, index, 'result')
            extra = {'schema_sha256': digest(ClauseReadings.model_json_schema()), 'protocol': 'indexed-v1',
                     'wire_schema_sha256': digest(wire_schema.model_json_schema()),
                     'wire_submission': selected.model_dump()}
        malformed = add_call(records, old, role, correction, 'format-error', 2, 1, True, indexed)
        add_call(records, old, role, {**correction, 'format_error': malformed['format_error']}, 'actual', 2, 2,
                 indexed=indexed)
        records.event('agent.activity', {'name': 'criterion_reading', 'role': role, 'turn_id': old['id'],
                      'evidence_id': 'result', 'response_id': 'actual', 'submission': batch.model_dump(), **extra})
        recovered, receipt = recover_reading(records, new, packet, role, 'test-model')
        assert recovered == batch and receipt['source_turn_id'] == old['id']
        assert (receipt['response_id'], receipt['attempt'], receipt['format_attempt']) == ('actual', 2, 2)


@pytest.mark.parametrize('reuse', [False, True])
def test_publication_replays_direct_indexes_or_reused_receipts_and_rejects_forgery(stored, reuse):
    store, sid, old, new, packet, batch = stored
    readings = []
    calls = []
    with store.transaction(sid) as records:
        for role in ('criterion_assessor', 'criterion_verifier'):
            if reuse:
                batch, receipt = recover_reading(records, new, packet, role, 'test-model')
                records.event('agent.activity', {'name': 'criterion_reading_reused', 'turn_id': new['id'],
                              'evidence_id': 'result', **receipt})
            else:
                index = indexed_witnesses({e['id']: e for e in new['frozen']['evidence']})
                receipt = add_call(records, new, role, {**packet, 'witness_index': index}, role, attempt=2, indexed=True)
                wire = PacketWitnessSelections.model_validate({'readings': [
                    {'criterion_id': packet['clauses'][0]['criterion_id'], 'status': 'met', 'stop_scope': 'none',
                     'witness_ids': [w['id'] for w in index]}]})
                batch = cited_readings(wire, index, 'result')
                assert len(batch.readings[0].observation_paths) == 36
                records.event('agent.activity', {'name': 'criterion_reading', 'turn_id': new['id'],
                              'role': role, 'response_id': role, 'evidence_id': 'result', 'submission': batch.model_dump(),
                              'wire_schema_sha256': digest(PacketWitnessSelections.model_json_schema()),
                              'wire_submission': wire.model_dump()})
            readings.append(batch.readings)
            calls.append(receipt)
        draft = ClosingDraft(outcome='inconclusive', answer='结果只覆盖一个时段', limitations=[], evidence_refs=['result'],
                             researcher_reason='本次测量已结束', stop_refs=[])
        decision, check = bind_stop(new['frozen'], readings, draft)
        selector = {'role': 'stop_selector', 'status': 'success', 'response_id': 'current-selector'}
        calls.append(selector)
        records.event('agent.activity', {'name': 'conclusion_model_response', 'turn_id': new['id'], **selector})
        records.event('agent.activity', {'name': 'criterion_stop_selection', 'turn_id': new['id'],
                      'response_id': selector['response_id'], 'stop_refs': draft.stop_refs})
        text = {'position': 'undetermined', 'discrepancies': [], 'design_claims': [], 'unbound_rule_claims': []}
        records.event('agent.activity', {'name': 'criterion_accepted', 'draft': draft.model_dump(),
                      'text_check_sha256': digest(text), 'submission_sha256': digest(decision.model_dump()),
                      'turn_id': new['id']})
        audit = {'version': 2, 'criterion_check': check, 'text_check': text, 'calls': calls}
        validate_criterion_publication(records, new['id'], new['frozen'], decision, audit)
        counterfeit = deepcopy(audit)
        if reuse:
            counterfeit['calls'][0]['source_event'] += 1
        else:
            records.conn.execute("""UPDATE events
                SET payload=json_remove(payload,'$.wire_submission.readings[0].witness_ids[0]')
                WHERE json_extract(payload,'$.turn_id')=? AND json_extract(payload,'$.name')='criterion_reading'""",
                (new['id'],))
        with pytest.raises(ResearchError, match='不一致'):
            validate_criterion_publication(records, new['id'], new['frozen'], decision, counterfeit)
