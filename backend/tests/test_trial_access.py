import asyncio
import os
import sys
import pytest
from httpx import ASGITransport, AsyncClient
from app.integrations.qlib.experiment import ExperimentCancelled
from app.services.compute_queue import ComputeQueue
from app.services.trial_auth import TrialAuth


@pytest.mark.asyncio
async def test_fifo_and_cancel_release():
    queue = ComputeQueue()
    release = asyncio.Event()
    entered = []
    async def work(name):
        entered.append(name)
        if name == 'a': await release.wait()
    a = asyncio.create_task(queue.execute('a', lambda: work('a')))
    await asyncio.sleep(0)
    b = asyncio.create_task(queue.execute('b', lambda: work('b')))
    c = asyncio.create_task(queue.execute('c', lambda: work('c')))
    await asyncio.sleep(0)
    assert entered == ['a'] and queue.position('b') == 1 and queue.position('c') == 2
    assert queue.cancel_waiting('b')
    with pytest.raises(ExperimentCancelled): await asyncio.wait_for(b, 2)
    release.set()
    await asyncio.wait_for(asyncio.gather(a, c), 2)
    assert entered == ['a', 'c'] and not queue.active


@pytest.mark.asyncio
async def test_independent_experiments_use_available_slots():
    queue = ComputeQueue(capacity=2)
    release = asyncio.Event()
    jobs = [asyncio.create_task(queue.execute(name, release.wait)) for name in ['a', 'b', 'c']]
    await asyncio.sleep(0)
    assert queue.active == {'a', 'b'} and queue.position('c') == 1
    jobs[0].cancel()
    await asyncio.gather(jobs[0], return_exceptions=True)
    assert queue.active == {'b', 'c'}
    release.set()
    await asyncio.gather(*jobs[1:])
    assert not queue.active


@pytest.mark.asyncio
async def test_exception_releases_queue():
    queue = ComputeQueue()
    async def fail(): raise ValueError('failed')
    async def ok(): return 42
    with pytest.raises(ValueError): await queue.execute('a', fail)
    assert await queue.execute('b', ok) == 42


@pytest.mark.skipif(os.name != 'nt', reason='Windows job object')
@pytest.mark.asyncio
async def test_worker_job_kills_process_on_close():
    from app.services.worker_job import WorkerJob
    job = WorkerJob()
    process = await asyncio.create_subprocess_exec(sys.executable, '-c', 'import time; time.sleep(30)')
    try:
        job.assign(process.pid)
        assert job.kernel.CloseHandle(job.handle)
        job.handle = None
        await asyncio.wait_for(process.wait(), 5)
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()
        if job.handle: job.kernel.CloseHandle(job.handle)


def test_password_reset_revokes_sessions(tmp_path):
    first = TrialAuth(tmp_path / 'users.json')
    first.set_password('alice', 'a strong password')
    token = first.login('alice', 'a strong password')
    assert first.identify(token) == 'alice'
    TrialAuth(first.path).set_password('alice', 'another password')
    assert first.identify(token) is None
    assert first.login('alice', 'a strong password') is None


@pytest.mark.skipif(os.environ.get('QUANT_TRIAL_MODE') != '1', reason='run with QUANT_TRIAL_MODE=1')
@pytest.mark.asyncio
async def test_trial_auth_and_user_isolation(tmp_path, monkeypatch):
    import app.main as main
    main.trial_auth = TrialAuth(tmp_path / 'users.json')
    main.trial_root = tmp_path / 'trial'
    main.trial_services.clear()
    main.research_runtimes.clear()
    main.trial_auth.set_password('alice', 'alice password 123')
    main.trial_auth.set_password('bob', 'bob password 12345')
    transport = ASGITransport(app=main.app)
    headers = {'origin': 'https://trial.test'}
    async with AsyncClient(transport=transport, base_url='https://trial.test') as alice, AsyncClient(transport=transport, base_url='https://trial.test') as bob:
        page = await alice.get('/')
        assert page.status_code == 200 and '登录工作台' in page.text and 'id="login"' in page.text
        assert (await alice.get('/api/runs')).status_code == 401
        assert (await alice.get('/api/research/sessions')).status_code == 401
        assert (await alice.get('/assets/missing.js')).status_code == 401
        assert (await alice.post('/api/session', json={'username':'alice','password':'alice password 123'})).status_code == 403
        assert (await alice.post('/api/session', json={'username':'alice','password':'alice password 123'}, headers=headers)).status_code == 200
        assert (await bob.post('/api/session', json={'username':'bob','password':'bob password 12345'}, headers=headers)).status_code == 200
        research = await alice.post('/api/research/sessions',
                                    json={'title': 'Private V2 study', 'deepseek_api_key': 'test-key'},
                                    headers=headers)
        assert research.status_code == 201
        v2_path = '/api/research/sessions/' + research.json()['id']
        assert (await alice.get(v2_path)).status_code == 200
        assert (await bob.get('/api/research/sessions')).json() == []
        assert (await bob.get(v2_path)).status_code == 404
        assert (await bob.get(v2_path + '/stream')).status_code == 404
        payload = {'asset_type':'stock','name':'private','expression':'$close','required_fields':['$close'], 'description':'private','hypothesis':'test','lookback_window':1,'frequency':'day','expected_direction':'unknown'}
        saved = await alice.post('/api/factors', json=payload, headers=headers)
        assert saved.status_code == 201
        factor_id = saved.json()['id']
        assert any(f['id'] == factor_id for f in (await alice.get('/api/factors')).json())
        assert all(f['id'] != factor_id for f in (await bob.get('/api/factors')).json())
        assert (await bob.delete('/api/factors/' + factor_id, headers=headers)).status_code == 404
        run_id = '00000000-0000-0000-0000-000000000001'
        main.trial_services['alice'][0].runs[run_id] = {'run_id':run_id, 'user_request':'private research', 'run_status':'FAILED', 'asset_type':'stock'}
        assert any(item['id'] == run_id for item in (await alice.get('/api/runs')).json())
        assert all(item['id'] != run_id for item in (await bob.get('/api/runs')).json())
        conversation = await alice.post('/api/chat/conversations', headers=headers, json={'run_id': run_id})
        assert conversation.status_code == 201
        conversation_id = conversation.json()['id']
        assert (await bob.get('/api/chat/conversations/' + conversation_id)).status_code == 404
        assert (await bob.post('/api/chat/conversations', headers=headers, json={'run_id': run_id})).status_code == 404
        assert all(item['id'] != conversation_id for item in (await bob.get('/api/chat/conversations')).json())
        for suffix in ('', '/events', '/modules', '/llm-interactions', '/evaluation/series', '/stream'):
            assert (await bob.get('/api/runs/' + run_id + suffix)).status_code == 404
        assert (await bob.post('/api/runs/' + run_id + '/stop', headers=headers)).status_code == 404
        assert (await bob.post('/api/runs/' + run_id + '/approval', headers=headers, json={'decision':'ACCEPT'})).status_code == 404
        assert (await alice.post('/api/factors', json=payload, headers={'origin':'https://evil.test'})).status_code == 403
        assert (await alice.delete('/api/session', headers=headers)).status_code == 200
        assert (await alice.get('/api/runs')).status_code == 401


@pytest.mark.skipif(os.environ.get('QUANT_TRIAL_MODE') != '1', reason='run with QUANT_TRIAL_MODE=1')
@pytest.mark.asyncio
async def test_local_http_origin_is_limited_to_loopback(tmp_path, monkeypatch):
    import app.main as main
    monkeypatch.setattr(main, 'trial_auth', TrialAuth(tmp_path / 'users.json'))
    main.trial_auth.set_password('alice', 'alice password 123')
    payload = {'username': 'alice', 'password': 'alice password 123'}
    async with AsyncClient(transport=ASGITransport(app=main.app, client=('127.0.0.1', 1234)), base_url='http://127.0.0.1:8000') as local:
        assert (await local.post('/api/session', headers={'origin':'http://127.0.0.1:8000'}, json=payload)).status_code == 200
        assert (await local.post('/api/session', headers={'origin':'http://evil.example'}, json=payload)).status_code == 403
    async with AsyncClient(transport=ASGITransport(app=main.app, client=('198.51.100.1', 1234)), base_url='http://127.0.0.1:8000') as remote:
        assert (await remote.post('/api/session', headers={'origin':'http://127.0.0.1:8000'}, json=payload)).status_code == 403
    async with AsyncClient(transport=ASGITransport(app=main.app, client=('127.0.0.1', 1234)), base_url='http://public.example') as tunnel:
        assert (await tunnel.post('/api/session', headers={'origin':'http://public.example'}, json=payload)).status_code == 403
