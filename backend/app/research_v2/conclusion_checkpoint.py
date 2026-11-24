"""Recover the exact submitted draft when only its independent reader's output was malformed."""
import json

from pydantic import ValidationError

from .conclusion_review import digest, model_evidence, review_packet
from .criterion_review import ClosingDraft, MixedClosingDraft
from .contracts import ResearchConclusion


def verified_reader_inputs(facts, decision, readers, draft=None):
    # Earlier receipts hashed an evidence view that retained the storage links.
    archived_view = {**facts,
        'evidence': [{'evidence_id': row['id'], **{k: v for k, v in row.items() if k != 'id'}}
                     for row in facts['evidence']],
        'hypotheses': [{'artifact_id': row['id'], **{k: v for k, v in row.items() if k != 'id'}}
                       for row in facts['hypotheses']]}
    for research in (model_evidence(facts), model_evidence(facts, display_units=False), archived_view):
        packet = review_packet(research, decision, draft)
        request = packet
        for index, (_, reader) in enumerate(readers, 1):
            if reader.get('format_attempt', 1) != index or reader['input_sha256'] != digest(request):
                break
            request = {**packet, 'format_error': reader.get('format_error')}
        else:
            return True
    return False


def provider_response(event, role, status):
    return (event.get('name') == 'conclusion_model_response' and event.get('role') == role
            and event.get('status') == status and event.get('model') and event.get('response_id')
            and event.get('input_sha256') and event.get('instruction_sha256')
            and (event.get('usage') or {}).get('output_tokens'))


def author_origin(records, previous, responses, rejection_seq, submission_sha256):
    if responses:
        author_seq, author = responses[-1]
        if provider_response(author, 'author', 'success'):
            return author_seq, author, rejection_seq
        return None
    inherited = previous.get('reader_checkpoint')
    if (not inherited or inherited.get('evidence_sha256') != previous['evidence_sha256']
            or inherited.get('submission_sha256') != submission_sha256
            or digest(inherited.get('submission')) != submission_sha256):
        return None
    source_rejection = inherited.get('source_rejection_event', inherited['rejection_event'])
    row = records.conn.execute("""
        SELECT a.seq,a.payload,r.payload FROM events a
        JOIN records t ON t.session_id=a.session_id AND t.kind='turn' AND t.id=json_extract(a.payload,'$.turn_id')
        JOIN events r ON r.session_id=t.session_id AND r.type='agent.activity' AND json_extract(r.payload,'$.turn_id')=t.id
        WHERE a.session_id=? AND a.type='agent.activity' AND a.seq=? AND r.seq=? AND a.seq<r.seq AND t.id=?
          AND json_extract(t.body,'$.base_turn_id')=? AND json_extract(t.body,'$.evidence_sha256')=?
    """, (records.session_id, inherited['author_event'], source_rejection, inherited['source_turn_id'],
          previous['base_turn_id'], previous['evidence_sha256'])).fetchone()
    if row:
        author = json.loads(row[1])
        original_failure = json.loads(row[2])
        if (provider_response(author, 'author', 'success')
                and (original_failure.get('error') or {}).get('code') == 'CONCLUSION_FORMAT_INVALID'
                and original_failure.get('attempt') == author['attempt']
                and digest(original_failure.get('submission')) == submission_sha256
                and author['response_id'] == inherited['author_receipt']['response_id']):
            return row[0], author, source_rejection
    return None


def previous_reader_checkpoint(records, base_turn_id, evidence_sha256):
    row = records.conn.execute("""
        SELECT body FROM records WHERE session_id=? AND kind='turn'
        AND json_extract(body,'$.source')='conclusion_revision' ORDER BY rowid DESC LIMIT 1
    """, (records.session_id,)).fetchone()
    if not row:
        return None
    previous = json.loads(row[0])
    if (previous.get('status') != 'failed' or previous.get('base_turn_id') != base_turn_id
            or previous.get('evidence_sha256') != evidence_sha256 or digest(previous.get('frozen')) != evidence_sha256):
        return None

    rows = records.conn.execute("""
        SELECT seq,payload FROM events WHERE session_id=? AND type='agent.activity'
        AND json_extract(payload,'$.turn_id')=? ORDER BY seq
    """, (records.session_id, previous['id'])).fetchall()
    if not rows:
        return None
    rejection_seq, payload = rows[-1]
    rejection = json.loads(payload)
    if (rejection.get('name') != 'conclusion_validation' or rejection.get('status') != 'error'
            or (rejection.get('error') or {}).get('code') != 'CONCLUSION_FORMAT_INVALID'
            or not isinstance(rejection.get('attempt'), int) or rejection['attempt'] < 1
            or rejection.get('text_check') is not None or not rejection.get('submission')):
        return None
    responses = [(seq, json.loads(payload)) for seq, payload in rows[:-1]]
    responses = [(seq, event) for seq, event in responses if event.get('attempt') == rejection['attempt']
                 and event.get('role') in ('author', 'independent_reader')]
    first_reader = next((i for i, (_, event) in enumerate(responses) if event.get('role') == 'independent_reader'), None)
    if first_reader is None:
        return None
    readers = responses[first_reader:]
    if not all(provider_response(event, 'independent_reader', 'error') for _, event in readers):
        return None
    try:
        decision = ResearchConclusion.model_validate(rejection['submission'])
        draft = rejection.get('registered_draft')
        if draft:
            schema = MixedClosingDraft if 'context' in (draft.get('measurement_basis') or {}) else ClosingDraft
            typed = schema.model_validate(draft)
            for field in ('outcome', 'answer', 'limitations'):
                if getattr(typed, field) != getattr(decision, field):
                    return None
    except ValidationError:
        return None
    submission_sha256 = digest(rejection['submission'])
    if (digest(decision.model_dump(mode='json')) != submission_sha256
            or rejection.get('submission_sha256', submission_sha256) != submission_sha256
            or not verified_reader_inputs(previous['frozen'], decision, readers, draft)):
        return None
    origin = author_origin(records, previous, responses[:first_reader], rejection_seq, submission_sha256)
    if not origin:
        return None
    author_seq, author, source_rejection = origin
    earlier_rejections = records.conn.execute("""
        SELECT json_extract(e.payload,'$.submission') FROM events e
        JOIN records t ON t.session_id=e.session_id AND t.kind='turn' AND t.id=json_extract(e.payload,'$.turn_id')
        WHERE e.session_id=? AND e.type='agent.activity' AND e.seq<?
          AND json_extract(t.body,'$.source')='conclusion_revision'
          AND json_extract(t.body,'$.base_turn_id')=? AND json_extract(t.body,'$.evidence_sha256')=?
          AND json_extract(e.payload,'$.name')='conclusion_validation' AND json_extract(e.payload,'$.status')='error'
          AND json_extract(e.payload,'$.error.code')!='CONCLUSION_FORMAT_INVALID'
          AND json_type(e.payload,'$.submission')='object'
    """, (records.session_id, rejection_seq, base_turn_id, evidence_sha256))
    if any(digest(json.loads(row[0])) == submission_sha256 for row in earlier_rejections):
        return None
    receipt_fields = ('role', 'attempt', 'format_attempt', 'status', 'model', 'response_id', 'usage',
                      'input_sha256', 'instruction_sha256')
    return {
        **({'registered_draft': draft} if draft else {}),
        'source_turn_id': author['turn_id'], 'checkpoint_turn_id': previous['id'], 'submission': rejection['submission'],
        'submission_sha256': submission_sha256, 'evidence_sha256': evidence_sha256,
        'author_receipt': {k: author[k] for k in receipt_fields if k in author},
        'author_event': author_seq, 'source_rejection_event': source_rejection,
        'reader_events': [seq for seq, _ in readers], 'rejection_event': rejection_seq,
        'prior_reader_input_sha256': readers[0][1]['input_sha256'],
    }
