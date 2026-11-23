from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from app.main import app, research_runtimes
from app.research_v2.contracts import ResearchError
from app.research_v2.example_studies import EXAMPLES
from app.research_v2.runtime import ResearchRuntime
from app.research_v2.store import SessionStore
from app.research_v2.workbench_demo import TOTAL, advance_demo, start_example
from app.services.factor_library import FactorLibrary


SESSIONS = '/api/research/sessions'
DEMOS = '/api/research/workflow-demo'


def owner(path):
    return ResearchRuntime(SessionStore(path / 'sessions.db'), FactorLibrary(path / 'factors.db'))


@pytest.mark.parametrize('example_id', ('momentum', 'volume', 'stability'))
def test_home_example_has_a_visible_record_and_completes_every_registered_stage(tmp_path, monkeypatch, example_id):
    runtime = owner(tmp_path)
    real_id = runtime.store.create('用户自己的研究', 'stock')['id']
    before = runtime.store.snapshot(real_id)
    spec = EXAMPLES[example_id]
    with TestClient(app) as client:
        monkeypatch.setitem(research_runtimes, None, runtime)
        create = f'{SESSIONS}/examples/{example_id}'
        started = client.post(create)
        assert started.status_code == 201
        session = started.json()
        key = session['id']
        assert session['brief'] == spec['brief']
        assert session['workflow_demo']['example_id'] == example_id
        assert session['workflow_demo']['data_source'] == 'synthetic'
        assert session['approval_mode'] == 'auto' and session['maximum_iterations'] == 1
        assert '模拟' in session['title'] and spec['title'] in session['title']
        assert key in [item['id'] for item in client.get(SESSIONS).raise_for_status().json()]
        assert client.post(create, json={}).json()['id'] == key
        assert client.post(create, json={'restart_of': key}).status_code == 409
        base = f'{SESSIONS}/{key}'
        step_api = f'{DEMOS}/{key}/advance'
        for index, (stage, title, _) in enumerate(spec['stages']):
            step = 3 * index
            for offset, expected_phase in enumerate(('pending', 'running', 'completed')):
                move = client.post(step_api, json={'expected_step': step + offset}).raise_for_status().json()
                assert (move['stage'], move['phase'], move['step']) == (stage, expected_phase, step + offset + 1)
                if move['phase'] == 'pending':
                    duplicate = client.post(step_api, json={'expected_step': step}).raise_for_status().json()
                    assert duplicate == move
            state = client.get(base).raise_for_status().json()
            proposal, artifact = state['proposals'][-1], state['artifacts'][-1]
            assert proposal['research_question'] == spec['brief'] and proposal['title'] == title
            assert state['approvals'][-1]['source'] == 'demo'
            assert artifact['quality'] == artifact['provenance']['source'] == 'synthetic'
            assert artifact['metadata']['stage_input']['study'] == spec['brief']
            assert artifact['content']['summary'] and artifact['content']['facts']
        assert state['session']['workflow_demo']['finished'] and state['session']['workflow_demo']['step'] == TOTAL
        assert [item['capability_id'] for item in state['nodes']] == ['stage.' + st[0] for st in spec['stages']]
        assert state['artifacts'][0]['content']['formula'] == spec['formula']
        assert state['artifacts'][-1]['type'] == 'StageIteration'
        assert client.post(base + '/messages', json={'request_id': 'do-not-execute', 'message': 'hello'}).status_code == 409
        assert client.post(DEMOS, json={'source_id': key}).status_code == 409
        assert client.post(DEMOS, json={'source_id': None, 'restart_of': key}).status_code == 409
        assert client.post(create).json()['id'] == key
        assert client.get(base).json() == state
        replay = client.post(create, json={'restart_of': key}).raise_for_status().json()
        assert replay['id'] != key and replay['workflow_demo']['step'] == 0
        assert client.post(create, json={'restart_of': key}).json()['id'] == replay['id']
        assert client.post(create).json()['id'] == replay['id']
        assert client.get(base).json() == state
        assert client.get(SESSIONS + '/' + real_id).json() == before
        assert not runtime.keys and not runtime.jobs and not runtime.turns


def test_examples_isolate_owners_deduplicate_simultaneous_starts_and_allow_deletion_during_playback(tmp_path, monkeypatch):
    first = owner(tmp_path / 'a')
    second = owner(tmp_path / 'b')
    with ThreadPoolExecutor(max_workers=4) as workers:
        records = list(workers.map(lambda _: start_example(first, 'volume'), range(4)))
    key = records[0]['id']
    assert all(record['id'] == key for record in records)
    assert start_example(second, 'volume')['id'] != key
    with pytest.raises(ResearchError) as foreign:
        advance_demo(second, key, 0)
    assert foreign.value.http_status == 404
    advance_demo(first, key, 0)
    advance_demo(first, key, 1)
    assert owner(tmp_path / 'a').store.snapshot(key)['executions'][0]['status'] == 'running'
    with TestClient(app) as client:
        monkeypatch.setitem(research_runtimes, None, first)
        assert client.post(SESSIONS + '/examples/unknown').status_code == 404
        assert client.delete(SESSIONS + '/' + key).status_code == 204
        assert client.delete(SESSIONS + '/' + key).status_code == 204
        assert client.get(SESSIONS + '/' + key).status_code == 404
        fresh = client.post(SESSIONS + '/examples/volume').raise_for_status().json()
        assert fresh['id'] != key and fresh['workflow_demo']['step'] == 0
        assert client.post(f'{DEMOS}/{key}/advance', json={'expected_step': 2}).status_code == 404
