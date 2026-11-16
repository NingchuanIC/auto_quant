import asyncio
import pytest
from unittest.mock import AsyncMock
from httpx import ASGITransport, AsyncClient

from app.agent.interactions import state_revision
from app.main import app
from app.services.research import ResearchService
from app.services.factor_library import FactorLibrary
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage


@pytest.mark.asyncio
async def test_chat_action_rejects_stale_revision_and_replays_same_action(tmp_path, monkeypatch):
    service = ResearchService(delay=0, history_dir=tmp_path / 'research',
                              factor_library=FactorLibrary(tmp_path / 'factors.sqlite3'))
    monkeypatch.setattr('app.main.service', service)
    monkeypatch.setattr('app.main.factor_library', service.factor_library)
    monkeypatch.setattr('app.main.STATE_ROOT', tmp_path / 'state')
    run = await service.start('momentum', 2)
    for _ in range(100):
        state = await service.state(run['run_id'])
        if state['run_status'] == 'WAITING_FOR_APPROVAL': break
        await asyncio.sleep(.01)
    assert state['run_status'] == 'WAITING_FOR_APPROVAL'
    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as client:
        created = await client.post('/api/chat/conversations', json={'run_id': run['run_id']})
        assert created.status_code == 201
        cid = created.json()['id']
        interaction = (await client.get(f'/api/chat/conversations/{cid}/interaction')).json()
        assert interaction['revision'] == state_revision(state)
        body = {'action_id': 'action-12345', 'run_id': run['run_id'], 'revision': interaction['revision'],
                'kind': 'decision', 'decision': 'REJECT'}
        first = await client.post(f'/api/chat/conversations/{cid}/actions', json=body)
        assert first.status_code == 200
        repeated = await client.post(f'/api/chat/conversations/{cid}/actions', json=body)
        assert repeated.json() == first.json()
        stale = await client.post(f'/api/chat/conversations/{cid}/actions', json={**body, 'action_id': 'action-67890'})
        assert stale.status_code == 409


@pytest.mark.asyncio
async def test_chat_rejects_viewed_iteration_outside_bound_research(tmp_path, monkeypatch):
    service = ResearchService(delay=0, history_dir=tmp_path / 'research',
                              factor_library=FactorLibrary(tmp_path / 'factors.sqlite3'))
    run_id = '00000000-0000-0000-0000-000000000099'
    service.runs[run_id] = {'run_id':run_id,'run_status':'COMPLETED','current_stage':'reflection',
                            'iteration_number':2,'iteration_history':[{'iteration_number':1}],
                            'pending_approval':False}
    service.state = AsyncMock(return_value=service.runs[run_id])
    monkeypatch.setattr('app.main.service', service)
    monkeypatch.setattr('app.main.factor_library', service.factor_library)
    monkeypatch.setattr('app.main.STATE_ROOT', tmp_path / 'state')
    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as client:
        cid = (await client.post('/api/chat/conversations', json={'run_id':run_id})).json()['id']
        result = await client.post(f'/api/chat/conversations/{cid}/turns/start', json={
            'request_id':'view-check-123','message':'这个研究怎么样？',
            'deepseek_api_key':'fake-for-test','view_iteration':9})
        assert result.status_code in (400,409)
        assert (await client.get(f'/api/chat/conversations/{cid}')).json()['messages'] == []


@pytest.mark.asyncio
async def test_chat_settings_draft_survives_reload_without_advancing_research(tmp_path, monkeypatch):
    service = ResearchService(delay=0, history_dir=tmp_path / 'research',
                              factor_library=FactorLibrary(tmp_path / 'factors.sqlite3'))
    monkeypatch.setattr('app.main.service', service)
    monkeypatch.setattr('app.main.factor_library', service.factor_library)
    monkeypatch.setattr('app.main.STATE_ROOT', tmp_path / 'state')
    run = await service.start('momentum', 2, require_preparation_confirmation=True)
    for _ in range(100):
        state = await service.state(run['run_id'])
        if state['run_status'] == 'WAITING_FOR_APPROVAL': break
        await asyncio.sleep(.01)
    await service.approve(run['run_id'], 'ACCEPT', wait=False)
    for _ in range(100):
        state = await service.state(run['run_id'])
        if state['run_status'] == 'WAITING_FOR_SETTINGS': break
        await asyncio.sleep(.01)
    assert state['run_status'] == 'WAITING_FOR_SETTINGS'
    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as client:
        cid = (await client.post('/api/chat/conversations', json={'run_id': run['run_id']})).json()['id']
        interaction = (await client.get(f'/api/chat/conversations/{cid}/interaction')).json()
        settings = {**interaction['settings'], 'model': 'XGBoost', 'baseline_factor_ids': ['base:KMID']}
        saved = await client.put(f'/api/chat/conversations/{cid}/draft', json={
            'run_id': run['run_id'], 'revision': interaction['revision'], 'settings': settings})
        assert saved.status_code == 200
        restored = (await client.get(f'/api/chat/conversations/{cid}/interaction')).json()
        assert restored['settings']['model'] == 'XGBoost'
        assert restored['settings']['baseline_factor_ids'] == ['base:KMID']
        assert (await service.state(run['run_id']))['run_status'] == 'WAITING_FOR_SETTINGS'


@pytest.mark.asyncio
async def test_chat_stop_action_kills_actual_bound_worker_once(tmp_path, monkeypatch):
    service = ResearchService(delay=0, real_experiment=True, history_dir=tmp_path / 'research',
                              factor_library=FactorLibrary(tmp_path / 'factors.sqlite3'))
    run_id = '00000000-0000-0000-0000-000000000005'
    state = {'run_id': run_id, 'run_status': 'RUNNING', 'current_stage': 'experiment',
             'iteration_number': 1, 'asset_type': 'stock'}
    service.runs[run_id] = state
    service.state = AsyncMock(return_value=state)

    class Worker:
        returncode = None
        kills = 0

        def kill(self): self.kills += 1

    worker = Worker()
    service.experiment_backend.processes[run_id] = worker
    monkeypatch.setattr('app.main.service', service)
    monkeypatch.setattr('app.main.factor_library', service.factor_library)
    monkeypatch.setattr('app.main.STATE_ROOT', tmp_path / 'state')
    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as client:
        cid = (await client.post('/api/chat/conversations', json={'run_id': run_id})).json()['id']
        interaction = (await client.get(f'/api/chat/conversations/{cid}/interaction')).json()
        body = {'action_id': 'stop-action-123', 'run_id': run_id,
                'revision': interaction['revision'], 'kind': 'stop'}
        first = await client.post(f'/api/chat/conversations/{cid}/actions', json=body)
        repeated = await client.post(f'/api/chat/conversations/{cid}/actions', json=body)
        assert first.status_code == 200 and repeated.json() == first.json()
        assert worker.kills == 1
        messages = (await client.get(f'/api/chat/conversations/{cid}')).json()['messages']
        assert any('停止实际计算' in item['content'] for item in messages)


@pytest.mark.asyncio
async def test_archived_waiting_research_cannot_expose_live_approval_card(tmp_path, monkeypatch):
    service = ResearchService(delay=0, history_dir=tmp_path / 'research',
                              factor_library=FactorLibrary(tmp_path / 'factors.sqlite3'))
    run_id = '00000000-0000-0000-0000-000000000006'
    state = {'run_id': run_id, 'run_status': 'WAITING_FOR_APPROVAL',
             'current_stage': 'hypothesis', 'approval_stage': 'hypothesis',
             'pending_approval': True, 'iteration_number': 1}
    service.archived[run_id] = {'state': state}
    monkeypatch.setattr('app.main.service', service)
    monkeypatch.setattr('app.main.factor_library', service.factor_library)
    monkeypatch.setattr('app.main.STATE_ROOT', tmp_path / 'state')
    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as client:
        cid = (await client.post('/api/chat/conversations', json={'run_id': run_id})).json()['id']
        interaction = (await client.get(f'/api/chat/conversations/{cid}/interaction')).json()
        assert interaction['type'] == 'none'
        assert '不可恢复' in interaction['blocked_reason']
        rejected = await client.post(f'/api/chat/conversations/{cid}/actions', json={
            'action_id': 'stale-approval-1', 'run_id': run_id, 'revision': interaction['revision'],
            'kind': 'decision', 'decision': 'ACCEPT'})
        assert rejected.status_code == 409


@pytest.mark.asyncio
async def test_failed_chat_action_does_not_block_later_turns(tmp_path, monkeypatch):
    service = ResearchService(delay=0, real_experiment=True, history_dir=tmp_path / 'research',
                              factor_library=FactorLibrary(tmp_path / 'factors.sqlite3'))
    run_id = '00000000-0000-0000-0000-000000000007'
    state = {'run_id':run_id,'run_status':'RUNNING','current_stage':'experiment',
             'iteration_number':1,'asset_type':'stock'}
    service.runs[run_id] = state
    service.state = AsyncMock(return_value=state)
    monkeypatch.setattr('app.main.service', service)
    monkeypatch.setattr('app.main.factor_library', service.factor_library)
    monkeypatch.setattr('app.main.STATE_ROOT', tmp_path / 'state')
    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as client:
        cid = (await client.post('/api/chat/conversations', json={'run_id':run_id})).json()['id']
        revision = (await client.get(f'/api/chat/conversations/{cid}/interaction')).json()['revision']
        body = {'action_id':'failed-stop-1','run_id':run_id,'revision':revision,'kind':'stop'}
        assert (await client.post(f'/api/chat/conversations/{cid}/actions', json=body)).status_code == 409
        restored = (await client.get(f'/api/chat/conversations/{cid}')).json()
        assert restored['pending_turns'] == []
        assert any('研究操作失败' in item['content'] for item in restored['messages'])
        assert (await client.post(f'/api/chat/conversations/{cid}/actions',
                                  json={**body,'action_id':'failed-stop-2'})).status_code == 409


@pytest.mark.asyncio
async def test_streamed_agent_turn_replays_after_refresh_without_reexecution(tmp_path, monkeypatch):
    from app.agent.runtime import build_agent as original_build

    class FakeModel(FakeMessagesListChatModel):
        def bind_tools(self, tools, **kwargs): return self

    def fake_build(research, factors, key, run_id, message, **kwargs):
        kwargs.pop('model_override', None)
        return original_build(research, factors, key, run_id, message,
                              model_override=FakeModel(responses=[AIMessage(content='模拟回复，仅验证传输。')]),
                              **kwargs)

    service = ResearchService(delay=0, history_dir=tmp_path / 'research',
                              factor_library=FactorLibrary(tmp_path / 'factors.sqlite3'))
    monkeypatch.setattr('app.main.service', service)
    monkeypatch.setattr('app.main.factor_library', service.factor_library)
    monkeypatch.setattr('app.main.STATE_ROOT', tmp_path / 'state')
    monkeypatch.setattr('app.agent.chat_service.build_agent', fake_build)
    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as client:
        cid = (await client.post('/api/chat/conversations', json={})).json()['id']
        turn = {'request_id':'stream-turn-123', 'message':'解释研究状态', 'deepseek_api_key':'fake'}
        started = await client.post(f'/api/chat/conversations/{cid}/turns/start', json=turn)
        assert started.status_code == 202 and not started.json()['completed']
        for _ in range(100):
            restored = (await client.get(f'/api/chat/conversations/{cid}')).json()
            if len(restored['messages']) == 2: break
            await asyncio.sleep(.01)
        assert restored['messages'][-1]['content'] == '模拟回复，仅验证传输。'
        replay = await client.get(f'/api/chat/conversations/{cid}/turns/stream-turn-123/events')
        assert replay.status_code == 200
        assert 'text_delta' in replay.text and 'completed' in replay.text
        duplicate = await client.post(f'/api/chat/conversations/{cid}/turns/start', json=turn)
        assert duplicate.json()['completed']
        assert len((await client.get(f'/api/chat/conversations/{cid}')).json()['messages']) == 2
