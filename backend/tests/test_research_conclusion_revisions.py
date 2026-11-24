import asyncio
from uuid import uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.research_v2 import conclusion_review
from app.research_v2.agent import AgentReply
from app.research_v2.api import router_for
from app.research_v2.contracts import ResearchConclusion, ResearchError, ReviseConclusion
from app.research_v2.criterion_review import ClauseReading, ClosingDraft, bind_stop
from app.research_v2.criterion_validation import criterion_catalog
from app.research_v2.runtime import ResearchRuntime, checksum
from app.research_v2.store import SessionStore


@pytest.fixture
def concluded_study(tmp_path):
    store = SessionStore(tmp_path / 'study.sqlite')
    sid = store.create('既有研究', 'stock')['id']
    original = {'turn_id': 'original-turn', 'outcome': 'contradicted', 'answer': '旧版结论',
                'stop_reason': '旧版理由', 'evidence_refs': ['measured'], 'limitations': [], 'created_at': 'old'}
    with store.transaction(sid) as r:
        r.update_session(brief='原始研究问题', conclusion=original)
        r.put('evidence', {'id': 'measured', 'kind': 'StageDiagnostic', 'quality': 'verified',
                           'node_id': 'measured-node', 'observations': {'rows': 10}})
        r.put('evidence', {'id': 'reflection', 'kind': 'StageReflection', 'quality': 'verified',
                           'observations': {'rationale': '旧版反思'}})
        r.put('node', {'id': 'measured-node', 'proposal_id': 'design', 'execution_id': 'run', 'status': 'completed'})
        r.put('proposal', {'id': 'design', 'status': 'approved', 'execution_id': 'run', 'research_question': '子问题',
                           'success_criteria': ['事先登记的标准'], 'failure_criteria': ['已登记的失败条件']})
        r.put('message', {'id': 'user', 'content': '原始研究问题', 'role': 'user', 'turn_id': 'first'})
        r.put('message', {'id': 'original-message', 'content': '旧版未校验的正文', 'role': 'assistant',
                          'turn_id': original['turn_id']})
        r.event('research.concluded', original)

    async def forbidden_normal_planner(*args):
        pytest.fail('A conclusion revision cannot invoke the general planning graph')

    return ResearchRuntime(store, None, agent=forbidden_normal_planner), sid, original


def revised_decision(runtime, sid, turn, ref='measured'):
    draft = ClosingDraft(outcome='inconclusive', answer='复核后的结论', researcher_reason='研究停止理由', stop_refs=[],
                         evidence_refs=[ref], limitations=['研究限制'])
    readings = [ClauseReading(criterion_id=row['criterion_id'], status='undetermined', stop_scope='none',
                              evidence_refs=[], observation_paths=[]) for row in criterion_catalog(turn['frozen'])]
    calls = []
    for role in ('criterion_assessor', 'criterion_verifier'):
        call = {'role': role, 'status': 'success', 'response_id': str(uuid4())}
        calls.append(call)
        runtime.activity(sid, turn['id'], {'name': 'conclusion_model_response', **call})
        runtime.activity(sid, turn['id'], {'name': 'criterion_reading', 'role': role, 'response_id': call['response_id'],
                         'evidence_id': 'measured', 'submission': {'readings': [r.model_dump() for r in readings]}})
    decision, check = bind_stop(turn['frozen'], [readings, readings], draft)
    selector = {'role': 'stop_selector', 'status': 'success', 'response_id': str(uuid4())}
    calls.append(selector)
    runtime.activity(sid, turn['id'], {'name': 'conclusion_model_response', **selector})
    runtime.activity(sid, turn['id'], {'name': 'criterion_stop_selection', 'response_id': selector['response_id'],
                                      'stop_refs': draft.stop_refs})
    text_check = {'position': 'undetermined', 'discrepancies': [], 'design_claims': [], 'unbound_rule_claims': []}
    approved = {'submission_sha256': checksum(decision.model_dump(mode='json')), 'text_check_sha256': checksum(text_check)}
    runtime.activity(sid, turn['id'], {'name': 'criterion_accepted', 'draft': draft.model_dump(mode='json'), **approved})
    return AgentReply(content='另一份未通过校验的内容', conclusion=decision,
                      conclusion_audit={'read_evidence': [ref], 'evidence_sha256': turn['evidence_sha256'],
                                        'version': 2, 'criterion_check': check, 'calls': calls, 'text_check': text_check,
                                        'submission_sha256': approved['submission_sha256']})


@pytest.mark.asyncio
async def test_revision_api_only_accepts_the_version_and_request_identity(concluded_study, monkeypatch):
    runtime, sid, original = concluded_study
    app = FastAPI()
    app.include_router(router_for(lambda _: runtime, lambda _: True))

    async def reviewer(rt, session_id, turn, key):
        return revised_decision(rt, session_id, turn)

    monkeypatch.setattr(conclusion_review, 'review_frozen_conclusion', reviewer)
    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as client:
        path = f'/api/research/sessions/{sid}'
        payload = {'request_id': str(uuid4()), 'base_turn_id': original['turn_id']}
        invalid = await client.post(path + '/conclusion-revisions', json={**payload, 'message': '指定新结论'})
        assert invalid.status_code == 422
        response = await client.post(path + '/conclusion-revisions', json=payload)
        assert response.status_code == 202 and response.json()['source'] == 'conclusion_revision'
        await runtime.turns[response.json()['id']]
        state = (await client.get(path)).json()
        assert [v['turn_id'] for v in state['conclusion_versions']] == [original['turn_id'], payload['request_id']]


@pytest.mark.asyncio
async def test_revision_preserves_history_freezes_inputs_and_publishes_only_accepted_answer(concluded_study, monkeypatch):
    runtime, sid, original = concluded_study
    before = runtime.store.snapshot(sid)
    release = asyncio.Event()
    inspected = []

    async def reviewer(rt, session_id, turn, key):
        inspected.append(turn['frozen'])
        await release.wait()
        return revised_decision(rt, session_id, turn)

    monkeypatch.setattr(conclusion_review, 'review_frozen_conclusion', reviewer)
    req = ReviseConclusion(request_id=uuid4(), base_turn_id=original['turn_id'])
    turn = runtime.revise_conclusion(sid, req)
    assert 'frozen' not in turn
    assert runtime.revise_conclusion(sid, req) == turn
    with pytest.raises(ResearchError, match='等待'):
        runtime.revise_conclusion(sid, req.model_copy(update={'request_id': uuid4()}))
    release.set()
    await runtime.turns[turn['id']]
    assert len(inspected) == 1
    frozen = inspected[0]
    assert frozen['brief'] == '原始研究问题'
    assert [e['id'] for e in frozen['evidence']] == ['measured']
    assert frozen['measurement_criteria'] == [{'evidence_id': 'measured', 'research_question': '子问题',
                                                'success_criteria': ['事先登记的标准'], 'failure_criteria': ['已登记的失败条件']}]
    assert '旧版' not in str(frozen)
    assert runtime.revise_conclusion(sid, req)['status'] == 'completed'
    state = runtime.store.snapshot(sid)
    for name in ('nodes', 'executions', 'proposals', 'evidence', 'artifacts', 'approvals'):
        assert state[name] == before[name]
    assert state['messages'][:-1] == before['messages']
    assert state['messages'][-1]['role'] == 'assistant' and state['messages'][-1]['content'] == '复核后的结论'
    v1, v2 = state['conclusion_versions']
    assert v1 == {**original, 'version': 1}
    assert v2 == state['session']['conclusion'] and v2['supersedes_turn_id'] == v1['turn_id']
    assert v2['evidence_sha256'] == checksum(frozen) and v2['validation']['read_evidence'] == ['measured']
    assert state['conclusion_revision']['status'] == 'completed'
    with runtime.store.transaction(sid, write=False) as r:
        assert r.events(0)[1]['payload'] == original
    with pytest.raises(ResearchError, match='版本'):
        runtime.revise_conclusion(sid, req.model_copy(update={'request_id': uuid4()}))
    with pytest.raises(ResearchError, match='其他决策'):
        runtime.revise_conclusion(sid, req.model_copy(update={'base_turn_id': turn['id']}))


@pytest.mark.parametrize('problem', ['unfrozen_reference', 'plan', 'proposal', 'changed_evidence', 'changed_answer',
                                     'missing_audit', 'provider', 'changed_registration', 'incorrect_reading',
                                     'missing_attestation', 'forged_reason', 'missing_call', 'confirmed_without_reads'])
@pytest.mark.asyncio
async def test_failed_revision_leaves_effective_conclusion_and_can_retry(concluded_study, monkeypatch, problem):
    runtime, sid, original = concluded_study

    async def reject(rt, session_id, turn, key):
        if problem == 'provider':
            raise RuntimeError('provider unavailable')
        if problem == 'unfrozen_reference':
            return revised_decision(rt, session_id, turn, 'reflection')
        if problem == 'confirmed_without_reads':
            decision = ResearchConclusion(outcome='inconclusive', answer='复核后的结论', stop_reason='经过审核',
                                          evidence_refs=['measured'], limitations=[])
            return AgentReply(content=decision.answer, conclusion=decision, conclusion_audit={
                'version': 2, 'evidence_sha256': turn['evidence_sha256'], 'submission_sha256': checksum(decision.model_dump()),
                'criterion_check': {'criteria': [], 'stop_refs': []}, 'text_check': {'position': 'undetermined'}})
        reply = revised_decision(rt, session_id, turn)
        if problem == 'changed_evidence':
            with rt.store.transaction(session_id) as r:
                item = r.get('evidence', 'measured')
                r.put('evidence', {**item, 'observations': {'rows': 11}}, update=True)
        elif problem == 'proposal':
            reply.proposal = {'capability_id': 'stage.measurement'}
        elif problem == 'missing_audit':
            reply.conclusion_audit = None
        elif problem == 'changed_answer':
            reply.conclusion = reply.conclusion.model_copy(update={'answer': '未经复核的新断言'})
        elif problem in ('changed_registration', 'incorrect_reading'):
            row = reply.conclusion_audit['criterion_check']['criteria'][0]
            if problem == 'changed_registration':
                row['text'] = '窜改后的登记条件'
                row['source_sha256'] = checksum(row['text'])
            else:
                row['status'] = 'met'
        elif problem == 'missing_attestation':
            reply.conclusion_audit.pop('criterion_check')
        elif problem == 'missing_call':
            reply.conclusion_audit['calls'].pop()
        elif problem == 'forged_reason':
            reply.conclusion = reply.conclusion.model_copy(update={'stop_reason': '所有条件都已触发'})
            reply.conclusion_audit['criterion_check']['researcher_reason'] = reply.conclusion.stop_reason
            reply.conclusion_audit['submission_sha256'] = checksum(reply.conclusion.model_dump())
        else:
            reply.plan = {'next': 'new experiment'}
        return reply

    monkeypatch.setattr(conclusion_review, 'review_frozen_conclusion', reject)
    req = ReviseConclusion(request_id=uuid4(), base_turn_id=original['turn_id'])
    turn = runtime.revise_conclusion(sid, req)
    await runtime.turns[turn['id']]
    state = runtime.store.snapshot(sid)
    assert state['session']['conclusion'] == original
    assert state['conclusion_versions'] == [{**original, 'version': 1}]
    assert state['session']['active_turn'] is None and state['conclusion_revision']['status'] == 'failed'
    assert len(state['messages']) == 2 and len(state['proposals']) == 1 and not state['executions']
    assert runtime.store.experiment_register()[0]['activity_status'] == 'concluded'
    assert runtime.revise_conclusion(sid, req)['status'] == 'failed'

    async def accept(rt, session_id, turn, key):
        return revised_decision(rt, session_id, turn)

    monkeypatch.setattr(conclusion_review, 'review_frozen_conclusion', accept)
    retry = runtime.revise_conclusion(sid, req.model_copy(update={'request_id': uuid4()}))
    await runtime.turns[retry['id']]
    assert runtime.store.snapshot(sid)['session']['conclusion']['version'] == 2
