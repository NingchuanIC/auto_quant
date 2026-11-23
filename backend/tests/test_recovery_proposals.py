"""A hypothesis execution must receive the same user input that was approved."""
import pytest
from fastapi.testclient import TestClient

from app.main import app, research_runtimes
from app.modules.hypothesis.llm import LLMHypothesis
from app.modules.hypothesis.module import MockHypothesis
from app.research_v2.agent import AgentReply
from app.research_v2.contracts import Decision, Message, ProposalDraft
from app.research_v2.runtime import ResearchRuntime
from app.research_v2.store import SessionStore
from app.services.factor_library import FactorLibrary


ORIGINAL = '过去 10 个交易日涨幅靠前的股票，未来一周的平均收益会更高吗？'
CLARIFICATION = '请用收盘价计算十日涨幅，收益比较 t+1 收盘至 t+6 收盘。'
LATER = '下一轮我还想换一个股票池。'
PARAPHRASE = '比较强势股的后续表现。'


def hypothesis_draft():
    return ProposalDraft(capability_id='stage.hypothesis', skill='factor-research', title='比较动量分组',
                         research_question=PARAPHRASE, parameters={'research_request': PARAPHRASE},
                         rationale='控制比较日期', success_criteria=['原始问题与用户澄清可追溯'],
                         failure_criteria=['缺少收盘价'])


async def planner(runtime, session_id, turn, key):
    if turn['source'] == 'user' and turn['message'] != LATER:
        return AgentReply('请审批', hypothesis_draft())
    return AgentReply('已记录。')


def open_runtime(tmp_path):
    return ResearchRuntime(SessionStore(tmp_path / 'sessions.sqlite3'), FactorLibrary(tmp_path / 'factors.sqlite3'),
                           agent=planner, server_key='offline-test-key')


async def send(runtime, session_id, request_id, text):
    turn = runtime.send(session_id, Message(request_id=request_id, message=text))
    await runtime.turns[turn['id']]


def approve(runtime, session_id, proposal):
    return runtime.approve(session_id, proposal['id'], Decision(version=proposal['version'], digest=proposal['digest']))


@pytest.mark.asyncio
async def test_revised_hypothesis_freezes_user_words_through_reload_and_execution(tmp_path, monkeypatch):
    monkeypatch.setattr(LLMHypothesis, 'execute', MockHypothesis.execute)
    runtime = open_runtime(tmp_path)
    session_id = runtime.store.create('动量研究', 'stock')['id']
    await send(runtime, session_id, 'initial-question', ORIGINAL)
    first, = runtime.store.snapshot(session_id)['proposals']
    assert first['preflight']['stage_input']['context']['user_input'] == {'original_question': ORIGINAL}

    await send(runtime, session_id, 'clarified-terms', CLARIFICATION)
    old, revised = runtime.store.snapshot(session_id)['proposals']
    assert old['status'] == 'superseded'
    assert old['preflight'] == first['preflight']
    approved_input = revised['preflight']['stage_input']
    assert approved_input['research_request'] == PARAPHRASE
    assert approved_input['context']['user_input'] == {'original_question': ORIGINAL, 'latest_clarification': CLARIFICATION}
    await runtime.close()

    runtime = open_runtime(tmp_path)
    try:
        reread = runtime.store.snapshot(session_id)
        assert reread['session']['brief'] == ORIGINAL
        assert reread['proposals'][-1] == revised
        # Keep this approved execution queued while a later conversation updates the live transcript.
        monkeypatch.setattr(runtime, '_schedule', lambda *_: None)
        execution = approve(runtime, session_id, revised)
        await send(runtime, session_id, 'later-question', LATER)
        await runtime._execute(session_id, execution['id'])
        state = runtime.store.snapshot(session_id)
        assert state['executions'][0]['status'] == 'completed', state['executions'][0]['error']
        assert state['approvals'][0]['digest'] == revised['digest']
        assert state['artifacts'][0]['metadata']['stage_input'] == approved_input
        assert [m['content'] for m in state['messages'] if m['role'] == 'user'] == [ORIGINAL, CLARIFICATION, LATER]
    finally:
        await runtime.close()


@pytest.mark.asyncio
async def test_legacy_approval_without_user_input_executes_without_retrospective_changes(tmp_path, monkeypatch):
    monkeypatch.setattr(LLMHypothesis, 'execute', MockHypothesis.execute)
    runtime = open_runtime(tmp_path)
    session_id = runtime.store.create('升级前的待审批研究', 'stock')['id']
    # A fully signed pre-upgrade proposal, whose stage input has no separate user_input field.
    legacy = runtime.preview(session_id, hypothesis_draft())
    assert 'user_input' not in legacy['preflight']['stage_input']['context']
    with runtime.store.transaction(session_id) as records:
        records.update_session(brief=ORIGINAL)
        records.put('message', {'id': 'm1', 'role': 'user', 'content': ORIGINAL})
        records.put('message', {'id': 'm2', 'role': 'user', 'content': CLARIFICATION})
        records.put('proposal', legacy)
    await runtime.close()

    runtime = open_runtime(tmp_path)
    try:
        persisted, = runtime.store.snapshot(session_id)['proposals']
        assert persisted == legacy
        execution = approve(runtime, session_id, persisted)
        await runtime.jobs[execution['id']]
        state = runtime.store.snapshot(session_id)
        assert state['executions'][0]['status'] == 'completed', state['executions'][0]['error']
        assert state['approvals'][0]['digest'] == legacy['digest']
        assert state['artifacts'][0]['metadata']['stage_input'] == legacy['preflight']['stage_input']
    finally:
        await runtime.close()


@pytest.mark.parametrize(('code', 'retryable', 'status'), [
    ('HYPOTHESIS_BLOCKED', False, 409), ('PREPARATION_BLOCKED', False, 409), ('EXECUTION_TIMEOUT', True, 201),
])
def test_retry_endpoint_distinguishes_revision_from_transient_failure(tmp_path, monkeypatch, code, retryable, status):
    runtime = open_runtime(tmp_path)
    session_id = runtime.store.create('待恢复的研究', 'stock')['id']
    proposal = runtime.preview(session_id, hypothesis_draft())
    with runtime.store.transaction(session_id) as records:
        records.put('proposal', {**proposal, 'status': 'approved', 'execution_id': 'failed-run'})
        records.put('execution', {'id': 'failed-run', 'status': 'failed', 'proposal_id': proposal['id'],
                                  'error': {'code': code, 'retryable': retryable, 'message': '测试故障'}})
    with TestClient(app) as client:
        monkeypatch.setitem(research_runtimes, None, runtime)
        base = f'/api/research/sessions/{session_id}'
        response = client.post(base + '/executions/failed-run/retry')
        assert response.status_code == status
        proposals = client.get(base).raise_for_status().json()['proposals']
        if status == 409:
            assert response.json()['error']['code'] == 'REVISION_REQUIRED'
            assert [item['id'] for item in proposals] == [proposal['id']]
        else:
            assert response.json()['retry_of'] == 'failed-run'
            assert [item['status'] for item in proposals] == ['approved', 'pending']
