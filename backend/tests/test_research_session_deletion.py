import asyncio
from concurrent.futures import ThreadPoolExecutor
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from starlette.requests import Request

from app.main import app, research_runtimes
from app.research_v2.api import router_for
from app.research_v2.contracts import CreateSession, ResearchError
from app.research_v2.runtime import ResearchRuntime
from app.research_v2.store import SessionStore
from app.research_v2.workbench_demo import advance_demo, start_demo


def runtime_for(path):
    return ResearchRuntime(SessionStore(path), library=None, agent=lambda *_: None)


def test_delete_cascades_content_and_all_demo_generations_and_keeps_other_studies(tmp_path):
    with TestClient(app) as client:
        runtime = research_runtimes[None]
        source = runtime.store.create('原研究', 'stock', brief='研究内容')['id']
        another = runtime.store.create('保留', 'stock')['id']
        other_snapshot = runtime.store.snapshot(another)
        home = start_demo(runtime, None)
        other_demo = start_demo(runtime, another)
        previous = start_demo(runtime, source)['session_id']
        for step in range(21):
            advance_demo(runtime, previous, step)
        current = start_demo(runtime, source, previous)['session_id']
        for step in range(2):
            advance_demo(runtime, current, step)
        # Awaiting manual approval has no background worker. An inline demo's running phase is also idle.
        shared = tmp_path / 'shared'
        shared.write_text('shared artifact')
        with runtime.store.transaction(source) as records:
            records.put('proposal', {'id': 'p', 'status': 'pending'})
            records.put('artifact', {'id': 'output', 'files': [{'path': str(shared), 'size': 15, 'sha256': 'shared'}]})
            records.event('proposal.created')
        runtime.library.add(asset_type='stock', category='research', name='保存的实验因子', expression='$close',
                            required_fields=['$close'], source='来源研究 ' + source)
        factors = runtime.library.list('stock')
        runtime.remember_key(source, 'test-credential')
        endpoint = '/api/research/sessions/' + source
        result = client.delete(endpoint)
        assert result.status_code == 204 and not result.content
        assert client.delete(endpoint).status_code == 204
        assert client.get(endpoint).status_code == 404
        assert client.get(endpoint + '/events').status_code == 404
        assert all(s['id'] != source for s in client.get('/api/research/sessions').json())
        for key in (source, previous, current):
            with runtime.store.transaction(key, write=False) as records:
                assert not records.events(0) and not records.conn.execute(
                    'SELECT 1 FROM records WHERE session_id=?', (key,)).fetchone()
        assert client.post('/api/research/workflow-demo', json={'source_id': source}).status_code == 404
        assert client.post('/api/research/workflow-demo/' + current + '/advance', json={'expected_step': 2}).status_code == 404
        assert runtime.store.snapshot(another) == other_snapshot
        assert start_demo(runtime, another) == other_demo and start_demo(runtime, None) == home
        assert shared.read_text() == 'shared artifact'
        assert runtime.library.list('stock') == factors
        assert source not in runtime.keys
        assert client.delete('/api/research/sessions/missing').status_code == 404


def test_concurrent_deletes_are_idempotent_and_old_creation_retries_cannot_revive_a_study(tmp_path):
    alice = runtime_for(tmp_path / 'alice.sqlite3')
    bob = runtime_for(tmp_path / 'bob.sqlite3')
    key = alice.store.create('待删', 'stock')['id']
    with pytest.raises(ResearchError) as missing:
        bob.delete_session(key)
    assert missing.value.http_status == 404
    with bob.store.transaction(key) as records:
        records.create_session('同 ID，另一个账号', 'stock')
    other = bob.store.snapshot(key)
    with ThreadPoolExecutor(max_workers=4) as threads:
        list(threads.map(lambda _: alice.delete_session(key), range(4)))
    assert bob.store.snapshot(key) == other
    restarted = runtime_for(tmp_path / 'alice.sqlite3')
    assert not restarted.store.sessions()
    with pytest.raises(ResearchError) as replay:
        restarted.create_session(CreateSession(hypothesis='重放', request_id=UUID(key)))
    assert replay.value.http_status == 410 and replay.value.code == 'SESSION_DELETED'
    assert not restarted.store.sessions()


@pytest.mark.parametrize('busy', ['turn', 'queued', 'running'])
def test_busy_requests_return_409_without_changing_any_records(busy):
    with TestClient(app) as client:
        runtime = research_runtimes[None]
        key = runtime.store.create('在途研究', 'stock')['id']
        with runtime.store.transaction(key) as records:
            if busy == 'turn':
                records.update_session(active_turn='ongoing')
                records.put('turn', {'id': 'ongoing', 'status': 'running'})
            else:
                records.put('execution', {'id': 'job', 'status': busy})
        before = runtime.store.snapshot(key)
        response = client.delete('/api/research/sessions/' + key)
        assert response.status_code == 409 and response.json()['error']['code'] == 'SESSION_BUSY'
        assert response.json()['error']['retryable']
        assert runtime.store.snapshot(key) == before
        with runtime.store.transaction(key) as records:
            if busy == 'turn':
                records.update_session(active_turn=None)
            else:
                records.put('execution', {'id': 'job', 'status': 'canceled'}, update=True)
        assert client.delete('/api/research/sessions/' + key).status_code == 204


def test_cancellation_unwind_blocks_only_its_own_study(tmp_path):
    runtime = runtime_for(tmp_path / 'local.sqlite3')
    key = runtime.store.create('停止中', 'stock')['id']
    other = runtime.store.create('其他研究', 'stock')['id']

    async def run():
        finished = asyncio.Event()
        worker = asyncio.create_task(finished.wait(), name=f'research:{key}')
        runtime.jobs['job'] = worker
        try:
            with pytest.raises(ResearchError) as busy:
                runtime.delete_session(key)
            assert busy.value.http_status == 409
            runtime.delete_session(other)
        finally:
            finished.set()
            await worker
        runtime.delete_session(key)

    asyncio.run(run())
    assert runtime.store.sessions() == []


def test_open_event_stream_notifies_another_tab_and_terminates_on_delete(tmp_path):
    runtime = runtime_for(tmp_path / 'events.sqlite3')
    key = runtime.store.create('另一标签页', 'stock')['id']
    api = router_for(lambda _: runtime, lambda _: lambda: True)
    endpoint = next(route.endpoint for route in api.routes if route.path.endswith('/stream'))

    async def read():
        async def receive():
            return {'type': 'http.request'}
        request = Request({'type': 'http', 'headers': []}, receive)
        response = await endpoint(request, key, 0)
        stream = response.body_iterator
        assert await anext(stream) == ': connected\n\n'
        runtime.delete_session(key)
        assert await anext(stream) == 'event: session.deleted\ndata: {}\n\n'
        with pytest.raises(StopAsyncIteration):
            await anext(stream)

    asyncio.run(read())
