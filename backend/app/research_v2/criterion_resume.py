"""Recover accepted clause readings from immutable events of a failed closing review."""
import json

from pydantic import ValidationError

from .criterion_validation import bind_assessments


# The first source-bound protocol recorded the instruction, full input and typed result,
# but the wire schema hash was not recorded separately. Restrict its compatibility to this exact pair.
_LEGACY_PROTOCOL = ('c3c86e5e31c51488259730ac53dd87bde5f320a15dd1889cd84d213b2bd065af',
                    'ebb27fc27429c2212e7a1e0140ed112db007eaece77fd5f7fddbb7a0d82a4c39')


def reading_instruction(base, indexed):
    return base + ' 此次引用改为 witness_ids，直接选择观测清单中对应字段的整数编号。' if indexed else base


def reading_packets(facts, catalog):
    from .criterion_review import observation_index

    evidence = {e['id']: e for e in facts['evidence']}
    measurements = {ref: observation_index(e.get('observations', {})) for ref, e in evidence.items()}
    by_owner = {}
    for row in catalog:
        by_owner.setdefault(row['evidence_id'], []).append(row)
    scopes = {owner: {'iteration': rows[0]['iteration'], 'kind': evidence[owner].get('kind')}
              for owner, rows in by_owner.items()}
    packets = {}
    for owner, rows in by_owner.items():
        comparable = [ref for ref in by_owner if scopes[ref]['kind'] == scopes[owner]['kind']]
        paths = sorted(path for path, value in measurements[owner].items()
                       if not isinstance(value, (dict, list)) and all(path in measurements[ref] for ref in comparable))
        aligned = {path: [measurements[ref][path] for ref in comparable] for path in paths}
        packets[owner] = {'evidence_id': owner, 'clauses': rows, 'scope_by_evidence_id': scopes,
                          'observations_by_evidence_id': measurements,
                          'cross_execution_fields': {'evidence_ids': comparable, 'values_by_path': aligned}}
    return packets


def turn_source(records, turn, origin=None):
    from .conclusion_review import digest

    row = records.conn.execute("""
        SELECT body FROM records WHERE session_id=? AND kind='turn' AND json_extract(body,'$.source')='conclusion_revision'
          AND rowid < (SELECT rowid FROM records WHERE session_id=? AND kind='turn' AND id=?)
          AND (? IS NULL OR id=?) ORDER BY rowid DESC LIMIT 1
    """, (records.session_id, records.session_id, turn['id'], origin, origin)).fetchone()
    if row:
        old = json.loads(row[0])
        if (old['status'] == 'failed' and old.get('base_turn_id') == turn.get('base_turn_id')
                and old.get('evidence_sha256') == turn.get('evidence_sha256') == digest(old.get('frozen'))):
            return old
    return None


def activity(records, source, role):
    rows = records.conn.execute("""
        SELECT seq,payload FROM events WHERE session_id=? AND type='agent.activity'
          AND json_extract(payload,'$.turn_id')=? AND json_extract(payload,'$.role')=? ORDER BY seq
    """, (records.session_id, source['id'], role)).fetchall()
    return [(seq, json.loads(p)) for seq, p in rows]


def verified_provider_call(events, role, model_name, instruction_hash, request, attempt):
    from .conclusion_checkpoint import provider_response
    from .conclusion_review import digest

    candidate = request
    last_seq = 0
    for format_attempt in (1, 2):
        matches = [(seq, e) for seq, e in events if seq > last_seq and e.get('name') == 'conclusion_model_response'
                   and e.get('model') == model_name and e.get('attempt') == attempt
                   and e.get('format_attempt', 1) == format_attempt and e.get('input_sha256') == digest(candidate)
                   and e.get('instruction_sha256') == instruction_hash and digest(e.get('instruction')) == instruction_hash]
        if len(matches) != 1:
            return None
        last_seq, call = matches[0]
        if provider_response(call, role, 'success'):
            return last_seq, call
        if not provider_response(call, role, 'error') or not call.get('format_error'):
            return None
        candidate = {**request, 'format_error': call['format_error']}
    return None


def recover_reading(records, turn, packet, role, model_name):
    from .conclusion_review import digest
    from .contracts import ResearchError
    from .criterion_review import ClauseReadings, _CLAUSE_REVIEW
    from .criterion_witnesses import cited_readings, indexed_wire_schema, indexed_witnesses

    if (turn.get('source') != 'conclusion_revision' or not model_name
            or digest(turn.get('frozen')) != turn.get('evidence_sha256')):
        return None
    source = turn_source(records, turn)
    if not source:
        return None
    owner = packet['evidence_id']
    events = activity(records, source, role)
    markers = [(seq, e) for seq, e in events if e.get('name') in ('criterion_reading', 'criterion_reading_reused')
               and e.get('evidence_id') == owner]
    if len(markers) != 1:
        return None
    seq, marker = markers[0]
    if marker['name'] == 'criterion_reading_reused':
        source = turn_source(records, source, marker.get('source_turn_id'))
        if not source:
            return None
        events = activity(records, source, role)
        markers = [(n, e) for n, e in events if n == marker.get('source_reading_event')
                   and e.get('name') == 'criterion_reading' and e.get('evidence_id') == owner
                   and e.get('response_id') == marker.get('response_id')]
        if len(markers) != 1:
            return None
        seq, marker = markers[0]
    if 'unverified_readings' in marker:
        return None
    schema_hash, instruction_hash = digest(ClauseReadings.model_json_schema()), digest(_CLAUSE_REVIEW)
    legacy = 'schema_sha256' not in marker
    if legacy and (instruction_hash, schema_hash) != _LEGACY_PROTOCOL:
        return None
    if not legacy and (marker.get('schema_sha256') != schema_hash or marker.get('protocol') != 'indexed-v1'):
        return None
    evidence = {e['id']: e for e in source['frozen']['evidence']}
    request = packet
    earlier = [(n, e) for n, e in events if n < seq]
    try:
        for attempt in (1, 2, 3):
            indexed = 'witness_index' in request
            schema = indexed_wire_schema(marker.get('wire_schema_sha256')) if indexed else ClauseReadings
            if schema is None:
                return None
            instruction = reading_instruction(_CLAUSE_REVIEW, indexed)
            response = verified_provider_call(earlier, role, model_name, digest(instruction), request, attempt)
            if not response:
                return None
            call_seq, call = response
            if call['response_id'] == marker['response_id']:
                if not legacy and marker.get('wire_schema_sha256') != digest(schema.model_json_schema()):
                    return None
                if indexed:
                    wire = schema.model_validate(marker['wire_submission'])
                    batch = cited_readings(wire, request['witness_index'], owner)
                    if batch.model_dump(mode='json') != marker['submission']:
                        return None
                else:
                    batch = ClauseReadings.model_validate(marker['submission'])
                bind_assessments(packet['clauses'], evidence, batch.readings)
                provenance = {'source_turn_id': source['id'], 'source_reading_event': seq,
                              'source_event': call_seq, 'schema_sha256': schema_hash,
                              'base_input_sha256': digest(packet), 'response_id': call['response_id']}
                receipt = {k: call[k] for k in ('role', 'attempt', 'format_attempt', 'status', 'model',
                           'response_id', 'usage', 'input_sha256', 'instruction_sha256')}
                return batch, {**receipt, **provenance, 'reused': True}
            rejected = [(n, e) for n, e in earlier if n > call_seq and e.get('name') == 'criterion_reference_rejected'
                        and e.get('evidence_id') == owner and e.get('attempt') == attempt]
            if len(rejected) != 1:
                return None
            reject_seq, rejection = rejected[0]
            submitted = schema.model_validate(rejection['submission'])
            try:
                previous = cited_readings(submitted, request['witness_index'], owner) if indexed else submitted
                bind_assessments(packet['clauses'], evidence, previous.readings)
            except ResearchError as exc:
                if rejection.get('error') != {'code': exc.code, 'message': str(exc)}:
                    return None
            else:
                return None
            request = {**packet, 'reference_error': rejection['error'], 'previous_readings': rejection['submission']}
            if not legacy:
                request['witness_index'] = indexed_witnesses(evidence)
            earlier = [(n, e) for n, e in earlier if n > reject_seq]
    except (ResearchError, ValidationError, KeyError, TypeError):
        return None
    return None
