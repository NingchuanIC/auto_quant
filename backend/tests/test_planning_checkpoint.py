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
