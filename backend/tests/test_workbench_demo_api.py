from fastapi.testclient import TestClient

from app.main import app, research_runtimes


def test_demo_api_uses_source_and_ordinary_workbench_snapshots():
    with TestClient(app) as client:
        runtime = research_runtimes[None]
        original = runtime.store.create('来源研究', 'stock')['id']
        sessions = '/api/research/sessions'
        demo = '/api/research/workflow-demo'
        before = client.get(f'{sessions}/{original}').json()
        started = client.post(demo, json={'source_id': original})
        assert started.status_code == 200
        key = started.json()['session_id']
        view = f'{sessions}/{key}'
        advance = f'{demo}/{key}/advance'
        assert client.post(demo, json={'source_id': original}).json() == started.json()
        assert key not in [item['id'] for item in client.get(sessions).json()]
        assert client.post(advance, json={'expected_step': 1}).status_code == 409
        assert client.post(advance, json={'expected_step': 0}).json()['phase'] == 'pending'
        assert client.post(advance, json={'expected_step': 0}).json()['step'] == 1
        pending = client.get(view + '/proposals').json()[0]
        assert client.post(view + '/proposals/' + pending['id'] + '/approve', json={
            'version': pending['version'], 'digest': pending['digest']
        }).status_code == 409
        assert client.post(view + '/messages', json={'request_id': 'demo-msg', 'message': 'test'}).status_code == 409
        assert client.post(view + '/status/archived').status_code == 409
        assert client.post(advance, json={'expected_step': 1}).json()['phase'] == 'running'
        assert client.post(advance, json={'expected_step': 2}).json()['phase'] == 'completed'
        state = client.get(view).json()
        assert state['approvals'][0]['source'] == 'demo'
        assert state['artifacts'][0]['content']['formula'].startswith('$close')
        assert client.get(view + '/events').json()
        assert client.post(f'{demo}/{original}/advance', json={'expected_step': 0}).status_code == 409
        assert client.post(demo, json={'source_id': key}).status_code == 409
        assert client.post(demo, json={'source_id': 'unknown-source'}).status_code == 404
        assert client.get(f'{sessions}/{original}').json() == before
