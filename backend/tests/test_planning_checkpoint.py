import pytest
from fastapi.testclient import TestClient

from app.main import app, research_runtimes
from app.research_v2.agent import AgentReply
from app.research_v2.contracts import ResearchError
from test_research_v2_qlib import wait_until


def test_resume_event_checkpoint_preserves_trigger_and_is_idempotent():
    trigger = 'a 已完成\nb 已完成'
    calls = []

    async def agent(runtime, session_id, turn, key):
        calls.append((turn['source'], turn['message']))
        if len(calls) == 1:
            raise ResearchError('PLANNING_PREFLIGHT_FAILED', '引用未通过预检', retryable=True)
        return AgentReply('这一研究已收尾。')

    with TestClient(app) as client:
        runtime = research_runtimes[None]
        runtime.agent = agent
        sid = runtime.store.create('断点', 'stock')['id']
        base = '/api/research/sessions/' + sid
        with runtime.store.transaction(sid) as records:
            original = runtime._start_turn(records, 'previous', trigger, 'event')
            for idx, message in enumerate(trigger.splitlines()):
                records.put('observation', {'id': str(idx), 'message': message, 'turn_id': original['id'],
                                            'consumed': True})
            runtime._finish_turn(records, original['id'], content='下一阶段的输入校验未通过。当前研究中没有此记录')
        read = lambda: client.get(base).raise_for_status().json()
        assert read()['retryable_event_turn_id'] == 'previous'
        path = base + '/turns/previous/retry'
        retry = client.post(path).raise_for_status().json()
        failed = wait_until(read, lambda s: not s['session']['active_turn'])
        assert failed['agent_error']['code'] == 'PLANNING_PREFLIGHT_FAILED'
        assert failed['retryable_event_turn_id'] == retry['id']
        assert client.post(path).json()['id'] == retry['id']
        with runtime.store.transaction(sid) as records:
            assert all(item['consumed'] for item in records.items('observation'))
        resumed = client.post(base + '/turns/' + retry['id'] + '/retry').raise_for_status().json()
        done = wait_until(read, lambda s: not s['session']['active_turn'])
        assert done['retryable_event_turn_id'] is None and done['agent_error'] is None
        assert client.post(base + '/turns/' + resumed['id'] + '/retry').status_code == 409
        assert calls == [('event', trigger)] * 2
        assert not any(m['role'] == 'user' for m in done['messages'])
        assert done['executions'] == done['proposals'] == []
        audits = [e['payload'] for e in client.get(base + '/events').json() if e['type'] == 'agent.checkpoint_resumed']
        assert [(a['retry_of'], a['turn_id']) for a in audits] == [('previous', retry['id']), (retry['id'], resumed['id'])]
        assert all(a['observation_ids'] == ['0', '1'] for a in audits)


@pytest.mark.parametrize('legacy,restart,user_request', [(True, False, False), (False, True, False),
                                                      (False, False, False), (False, False, True)])
def test_retry_after_closing_receipt_skips_planning_and_publishes_first_version(monkeypatch, legacy, restart, user_request):
    from app.research_v2 import conclusion_review
    from app.research_v2.conclusion_inputs import freeze_conclusion_inputs
    from app.research_v2.contracts import ResearchConclusion
    from app.research_v2.runtime import checksum

    reviewed = []

    async def planner(*args):
        raise AssertionError('The research already chose to conclude')

    async def review(runtime, sid, turn, key):
        with runtime.store.transaction(sid, write=False) as records:
            frozen = freeze_conclusion_inputs(records)
        reviewed.append(turn['retry_of'])
        decision = ResearchConclusion(outcome='inconclusive', answer='当前观测的区间覆盖零。', stop_reason='研究者自主结束。',
                                      evidence_refs=[], limitations=[])
        return AgentReply(decision.answer, conclusion=decision, conclusion_audit={
            'evidence_sha256': checksum(frozen), 'submission_sha256': checksum(decision.model_dump(mode='json'))})

    monkeypatch.setattr(conclusion_review, 'review_frozen_conclusion', review)
    with TestClient(app) as client:
        runtime = research_runtimes[None]
        runtime.agent = planner
        sid = runtime.store.create('冻结收尾', 'stock')['id']
        base = '/api/research/sessions/' + sid
        with runtime.store.transaction(sid) as records:
            runtime._start_turn(records, 'original', '执行已经完成', 'user' if user_request else 'event')
            if not user_request:
                records.put('observation', {'id': 'o', 'message': '执行已经完成', 'turn_id': 'original', 'consumed': True})
        if legacy:
            runtime.activity(sid, 'original', {'name': 'conclusion_model_response', 'role': 'criterion_assessor',
                                               'status': 'success', 'response_id': 'provider-receipt'})
        else:
            runtime.freeze_first_closeout(sid, 'original', None)
        with runtime.store.transaction(sid) as records:
            runtime._finish_turn(records, 'original', error=ResearchError('CONCLUSION_FORMAT_INVALID', '结构校验', retryable=True))
        assert client.get(base).raise_for_status().json()['retryable_event_turn_id'] == 'original'
        if restart:
            client.portal.call(runtime._maybe_observe, sid)
        else:
            client.post(base + '/turns/original/retry').raise_for_status()
        read = lambda: client.get(base).raise_for_status().json()
        done = wait_until(read, lambda s: not s['session']['active_turn'], seconds=4)
        assert reviewed == ['original'] and len(done['conclusion_versions']) == 1
        assert done['session']['conclusion']['version'] == 1
        assert [m['content'] for m in done['messages'] if m['role'] == 'user'] == (['执行已经完成'] if user_request else [])
        assert not done['proposals'] and not done['executions']
        duplicate = client.post(base + '/turns/original/retry').raise_for_status().json()
        assert done['session']['conclusion']['turn_id'] == duplicate['id']
        resumed = [e['payload'] for e in client.get(base + '/events').json() if e['type'] == 'agent.checkpoint_resumed']
        assert [(e['retry_of'], e['phase']) for e in resumed] == [('original', 'conclusion')]


def test_closeout_checkpoint_rejects_changed_frozen_inputs_and_does_not_replan_on_restart():
    with TestClient(app) as client:
        runtime = research_runtimes[None]
        sid = runtime.store.create('冻结收尾', 'stock')['id']
        with runtime.store.transaction(sid) as records:
            runtime._start_turn(records, 'failed', '同一执行', 'event')
            records.put('observation', {'id': 'observation', 'message': '同一执行', 'turn_id': 'failed',
                                        'consumed': True})
        runtime.freeze_first_closeout(sid, 'failed', None)
        with runtime.store.transaction(sid) as records:
            runtime._finish_turn(records, 'failed', error=ResearchError('AGENT_TIMEOUT', '超时', retryable=True))
            records.update_session(brief='已经改变的研究')
        runtime.keys[sid] = 'fixture'
        client.portal.call(runtime._maybe_observe, sid)
        base = '/api/research/sessions/' + sid
        failed = client.post(base + '/turns/failed/retry')
        assert failed.status_code == 409 and 'STALE_CONCLUSION' in failed.text
        snapshot = client.get(base).raise_for_status().json()
        assert snapshot['session']['active_turn'] is None and not snapshot['conclusion_versions']
        with runtime.store.transaction(sid, write=False) as records:
            assert [turn['id'] for turn in records.items('turn')] == ['failed']


def test_provider_http_failure_records_status_without_payload_and_waits_for_explicit_retry():
    from anthropic import APIStatusError
    from httpx import Request, Response

    async def unavailable(runtime, sid, turn, key):
        response = Response(402, request=Request('POST', 'https://provider.invalid', content='private-payload'),
                            headers={'request-id': 'request-123'})
        raise APIStatusError('private-payload', response=response, body={'error': {'message': 'private-payload'}})

    with TestClient(app) as client:
        runtime = research_runtimes[None]
        runtime.agent = unavailable
        sid = runtime.store.create('供应商断点', 'stock')['id']
        base = '/api/research/sessions/' + sid
        with runtime.store.transaction(sid) as records:
            runtime._observe(records, '完成')
        client.portal.call(runtime._maybe_observe, sid)
        read = lambda: client.get(base).raise_for_status().json()
        first = wait_until(read, lambda s: not s['session']['active_turn'], seconds=4)
        previous = first['retryable_event_turn_id']
        assert previous and first['agent_error']['reason'] == 'HTTP_402'
        client.portal.call(runtime._maybe_observe, sid)
        assert read()['retryable_event_turn_id'] == previous
        events = client.get(base + '/events').raise_for_status()
        assert 'private-payload' not in events.text
        diagnostic, = [r['payload'] for r in events.json() if r['payload'].get('name') == 'model_provider_error']
        assert diagnostic == {'name': 'model_provider_error', 'http_status': 402, 'turn_id': previous, 'request_id': 'request-123'}
