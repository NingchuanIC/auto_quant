"""Replay registered-clause audits inside the same transaction that publishes a conclusion."""
import json

from pydantic import ValidationError

from .conclusion_review import RegisteredTextAudit, check_text, digest
from .contracts import ResearchError
from .criterion_review import ClauseReadings, MixedClosingDraft, bind_stop, check_free_fields
from .criterion_resume import reading_packets, recover_reading
from .criterion_validation import criterion_catalog
from .criterion_witnesses import cited_readings, indexed_wire_schema, indexed_witnesses, verified_subset


def validate_criterion_publication(records, turn_id, facts, decision, audit):
    catalog = criterion_catalog(facts)
    if not catalog:
        return
    error = ResearchError('CRITERION_PUBLICATION_MISMATCH', '预设判据、原始盲评或已审停止理由与提交内容不一致', 409)
    if audit.get('version') != 2 or not isinstance(audit.get('criterion_check'), dict):
        raise error
    owners = {row['criterion_id']: row['evidence_id'] for row in catalog}
    roles = ('criterion_assessor', 'criterion_verifier')
    pending = {(role, owner) for role in roles for owner in set(owners.values())}
    paired = {role: [] for role in roles}
    accepted = None
    returned = {}
    reference_rejections = {}
    selection = None
    used_calls = set()
    cited_calls = {(c.get('role'), c.get('response_id')) for c in audit.get('calls', []) if c.get('status') == 'success'}
    events = records.conn.execute("""
        SELECT seq,payload FROM events WHERE session_id=? AND type='agent.activity'
        AND json_extract(payload,'$.turn_id')=?
        AND json_extract(payload,'$.name') IN ('conclusion_model_response', 'criterion_reading',
                                               'criterion_reading_reused', 'criterion_reference_rejected',
                                               'criterion_stop_selection', 'criterion_accepted')
        ORDER BY seq
    """, (records.session_id, turn_id)).fetchall()
    verified_packets = None
    try:
        for seq, payload in events:
            event = json.loads(payload)
            if accepted is not None:
                raise error
            if event['name'] == 'conclusion_model_response':
                if event.get('status') == 'success' and event.get('response_id'):
                    returned[(event.get('role'), event['response_id'])] = (seq, event)
                continue
            if event['name'] == 'criterion_reference_rejected':
                key = (event['role'], event['evidence_id'])
                reference_rejections.setdefault(key, []).append((seq, event))
                continue
            if event['name'] == 'criterion_stop_selection':
                call = ('stop_selector', event['response_id'])
                if pending or call not in returned or call not in cited_calls or event['response_id'] in used_calls:
                    raise error
                _, response = returned[call]
                matches = [c for c in audit['calls'] if (c.get('role'), c.get('response_id')) == call]
                if len(matches) != 1 or matches[0].get('reused') or any(
                    matches[0].get(k) != response.get(k) for k in
                    ('status', 'model', 'input_sha256', 'instruction_sha256', 'attempt', 'format_attempt', 'usage')
                ):
                    raise error
                used_calls.add(event['response_id'])
                selection = event['stop_refs']
                continue
            if event['name'] == 'criterion_accepted':
                if pending or selection is None or selection != event['draft']['stop_refs']:
                    raise error
                accepted = event
                continue
            role, owner = event['role'], event['evidence_id']
            call = (role, event['response_id'])
            if (role, owner) not in pending or call not in cited_calls or event['response_id'] in used_calls:
                raise error
            if event['name'] == 'criterion_reading_reused':
                if verified_packets is None:
                    verified_packets = reading_packets(facts, catalog)
                recovered = recover_reading(records, records.get('turn', turn_id), verified_packets[owner],
                                            role, event.get('model'))
                if not recovered:
                    raise error
                batch, original = recovered
                if original not in audit['calls'] or any(event.get(k) != v for k, v in original.items()):
                    raise error
                readings = batch.readings
            else:
                if call not in returned:
                    raise error
                if 'unverified_readings' in event:
                    call_seq, response = returned[call]
                    failures = reference_rejections.get((role, owner), [])
                    schema = indexed_wire_schema(event.get('wire_schema_sha256'))
                    if (response.get('attempt') != 3 or [f['attempt'] for _, f in failures] != [1, 2, 3]
                            or not failures[-2][0] < call_seq < failures[-1][0] < seq
                            or failures[-1][1]['submission'] != event['wire_submission']
                            or schema is None):
                        raise error
                    evidence = {e['id']: e for e in facts['evidence']}
                    rows = [r for r in catalog if r['evidence_id'] == owner]
                    submitted = schema.model_validate(event['wire_submission'])
                    batch, issues = verified_subset(submitted, indexed_witnesses(evidence), rows, evidence)
                    if issues != event['unverified_readings'] or batch.model_dump(mode='json') != event['submission']:
                        raise error
                    readings = batch.readings
                elif 'wire_submission' in event:
                    schema = indexed_wire_schema(event.get('wire_schema_sha256'))
                    if schema is None:
                        raise error
                    evidence = {e['id']: e for e in facts['evidence']}
                    wire = schema.model_validate(event['wire_submission'])
                    batch = cited_readings(wire, indexed_witnesses(evidence), owner)
                    if batch.model_dump(mode='json') != event['submission']:
                        raise error
                    readings = batch.readings
                else:
                    if event.get('wire_schema_sha256') not in (None, digest(ClauseReadings.model_json_schema())):
                        raise error
                    readings = ClauseReadings.model_validate(event['submission']).readings
            used_calls.add(event['response_id'])
            if any(owners.get(reading.criterion_id) != owner for reading in readings):
                raise error
            pending.remove((role, owner))
            paired[role].extend(readings)
        if not accepted or accepted['submission_sha256'] != digest(decision.model_dump(mode='json')):
            raise error
        if accepted['text_check_sha256'] != digest(audit.get('text_check')):
            raise error
        draft = MixedClosingDraft.model_validate(accepted['draft'])
        check_free_fields(draft)
        text_check = RegisteredTextAudit.model_validate(audit['text_check'])
        if text_check.unbound_rule_claims:
            raise error
        check_text(text_check, decision)
        rebuilt, receipt = bind_stop(facts, [paired[role] for role in roles], draft)
        if digest(receipt) != digest(audit['criterion_check']) or rebuilt.stop_reason != decision.stop_reason:
            raise error
    except (ValidationError, KeyError, TypeError) as exc:
        raise error from exc
