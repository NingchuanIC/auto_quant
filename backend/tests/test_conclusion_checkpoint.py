import json
from uuid import uuid4

import pytest
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda

from app.research_v2 import agent
from app.research_v2.conclusion_checkpoint import previous_reader_checkpoint
from app.research_v2.conclusion_inputs import freeze_conclusion_inputs
from app.research_v2.conclusion_review import TextAudit, digest, model_evidence, public_claims
from app.research_v2.contracts import ResearchConclusion, ReviseConclusion
from app.research_v2.runtime import ResearchRuntime
from app.research_v2.store import SessionStore


def seed_failure(store, sid, *, checkpoint=None, issue=None):
    with store.transaction(sid) as r:
        frozen = freeze_conclusion_inputs(r)
        frozen_sha = digest(frozen)
        candidate = ResearchConclusion(outcome='inconclusive', answer='这个区间无法判断方向。', stop_reason='现有数据已用完。',
                                      limitations=['单时段'], evidence_refs=['observation'])
        tid = str(uuid4())
        turn = {'id': tid, 'source': 'conclusion_revision', 'base_turn_id': 'original',
                'frozen': frozen, 'evidence_sha256': frozen_sha, 'status': 'failed'}
        if checkpoint:
            turn['reader_checkpoint'] = checkpoint
        r.put('turn', turn)
        attempt = 1 if checkpoint else 3

        def activity(**fields):
            r.event('agent.activity', {'turn_id': tid, 'attempt': attempt, **fields})

        submission = candidate.model_dump(mode='json')
        if issue == 'previous_scientific_rejection':
            activity(name='conclusion_validation', status='error', attempt=1, error={'code': 'CONCLUSION_DESIGN_MISMATCH'},
                     submission=submission)
        response = {'name': 'conclusion_model_response', 'instruction_sha256': 'c' * 64,
                    'usage': {'input_tokens': 100, 'output_tokens': 50, 'total_tokens': 150}, 'model': 'test-provider'}
        if not checkpoint:
            activity(**response, role='author', status='success', input_sha256='d' * 64,
                     response_id='' if issue == 'missing_receipt' else 'actual-origin')
        research = model_evidence(frozen)
        if issue == 'legacy':
            research = {**frozen,
                'evidence': [{'evidence_id': item['id'], **{k: v for k, v in item.items() if k != 'id'}}
                             for item in frozen['evidence']]}
        blind = {'research': research, 'submission': public_claims(candidate)}
        err = {'schema': 'TextAudit', 'issues': [], 'stop_reason': 'too_long'}
        for index in range(1, 2 if issue == 'legacy' else 3):
            request = blind if index == 1 else {**blind, 'format_error': err}
            activity(**response, role='independent_reader', response_id=f'reader-{index}', status='error',
                     format_attempt=index, format_error=err, input_sha256='bad' if issue == 'reader_digest' else digest(request))
        code = 'CONCLUSION_INTERVAL_MISMATCH' if issue == 'numerical' else 'CONCLUSION_FORMAT_INVALID'
        if issue == 'modified_draft':
            submission['answer'] = '另一份文字'
        activity(name='conclusion_validation', status='error', error={'code': code}, submission=submission,
                 submission_sha256=digest(submission))
        return turn


@pytest.fixture
def study(tmp_path):
    store = SessionStore(tmp_path / 'research.sqlite')
    sid = store.create('归因', 'stock', brief='原始研究问题')['id']
    with store.transaction(sid) as r:
        r.put('evidence', {'id': 'observation', 'kind': 'SignalEvaluation', 'quality': 'verified',
                           'observations': {'ic': -.01}})
        original = {'turn_id': 'original', 'outcome': 'mixed', 'answer': '原来结论'}
        r.update_session(conclusion=original)
        r.event('research.concluded', original)
    return store, sid


@pytest.mark.parametrize('issue', ['numerical', 'previous_scientific_rejection', 'modified_draft',
                                   'missing_receipt', 'reader_digest', 'base_changed', 'evidence_changed'])
def test_invalid_or_unrelated_draft_is_never_reused(study, issue):
    store, sid = study
    turn = seed_failure(store, sid, issue=issue)
    with store.transaction(sid, write=False) as records:
        assert previous_reader_checkpoint(records, 'other' if issue == 'base_changed' else 'original',
                    'f' * 64 if issue == 'evidence_changed' else turn['evidence_sha256']) is None


@pytest.mark.parametrize('legacy', [False, True])
@pytest.mark.asyncio
async def test_restore_reader_only_preserves_original_candidate_and_receipt(study, monkeypatch, legacy):
    store, sid = study
    original = seed_failure(store, sid, issue='legacy' if legacy else None)
    with store.transaction(sid, write=False) as records:
        old_checkpoint = previous_reader_checkpoint(records, 'original', original['evidence_sha256'])
    assert old_checkpoint and len(old_checkpoint['reader_events']) == (1 if legacy else 2)
    # The restored reader itself can fail to parse a second time without losing the original author.
    if not legacy:
        seed_failure(store, sid, checkpoint=old_checkpoint)
    calls = []

    class ReaderOnly:
        def with_structured_output(self, schema, **kwargs):
            assert schema is TextAudit
            def review(messages):
                packet = json.loads(messages[-1].content)
                calls.append(packet)
                return {'raw': AIMessage(content='', id='new-reader'), 'parsed': TextAudit(
                    position='undetermined', design_claims=[], discrepancies=[])}
            return RunnableLambda(review)

    monkeypatch.setattr(agent, 'research_model', lambda key: ReaderOnly())
    runtime = ResearchRuntime(store, None, server_key='offline')
    turn = runtime.revise_conclusion(sid, ReviseConclusion(request_id=uuid4(), base_turn_id='original'))
    assert 'reader_checkpoint' not in turn
    await runtime.turns[turn['id']]
    state = store.snapshot(sid)
    assert state['conclusion_revision']['status'] == 'completed'
    audit = state['session']['conclusion']['validation']
    author, reader = audit['calls']
    assert author['response_id'] == 'actual-origin' and reader['response_id'] == 'new-reader'
    assert author['source_turn_id'] == original['id'] and author['source_event'] == old_checkpoint['author_event']
    assert audit['submission_sha256'] == author['reused_submission_sha256'] == old_checkpoint['submission_sha256']
    assert len(calls) == 1 and 'outcome' not in calls[0]['submission']
    assert len(state['messages']) == 1 and len(state['conclusion_versions']) == 2
