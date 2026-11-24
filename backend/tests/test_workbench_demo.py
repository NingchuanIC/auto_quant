from concurrent.futures import ThreadPoolExecutor

import pytest

from app.research_v2.contracts import ResearchError
from app.research_v2.runtime import ResearchRuntime
from app.research_v2.store import SessionStore
from app.research_v2.workbench_demo import BRIEF, STAGES, advance_demo, start_demo


def owner(path):
    return ResearchRuntime(SessionStore(path), library=None)


def test_source_is_untouched_during_persistent_demo_and_actual_stage_snapshots(tmp_path):
    runtime = owner(tmp_path / 'owner.db')
    source = runtime.store.create('我的问题', 'future', brief='两个不同的问题？\n第二个问题。')
    baseline = runtime.store.snapshot(source['id'])
    demo = start_demo(runtime, source['id'])
    demo_id = demo['session_id']
    assert demo['source_id'] == source['id'] and demo_id != source['id']
    assert demo['source_brief'] == source['brief']
    state = runtime.store.snapshot(demo_id)
    assert state['session']['brief'] == source['brief']
    assert state['messages'][0]['content'] == source['brief']
    assert demo['example_brief'] == BRIEF and '固定' in state['messages'][1]['content']
    assert not state['nodes'] and not state['proposals']
    for index, (stage, _, _) in enumerate(STAGES):
        if stage == 'report':
            stage = 'diagnostic'  # The seeded data reverses direction in the later window.
        pending = advance_demo(runtime, demo_id, index * 3)
        state = runtime.store.snapshot(demo_id)
        assert pending['phase'] == 'pending' and pending['completed_stages'] == index
        proposal = state['proposals'][-1]
        assert proposal['capability_id'] == 'stage.' + stage and proposal['status'] == 'pending'
        assert len(state['approvals']) == len(state['artifacts']) == index
        running = advance_demo(runtime, demo_id, pending['step'])
        state = runtime.store.snapshot(demo_id)
        node, execution, approval = state['nodes'][-1], state['executions'][-1], state['approvals'][-1]
        assert running['phase'] == 'running' and state['proposals'][-1]['status'] == 'approved'
        assert node['status'] == execution['status'] == 'running'
        assert approval['digest'] == proposal['digest'] and approval['source'] == 'demo'
        assert node['execution_id'] == execution['id'] and not node['output_artifact_ids']
        assert len(state['artifacts']) == index
        done = advance_demo(runtime, demo_id, running['step'])
        state = runtime.store.snapshot(demo_id)
        artifact = state['artifacts'][-1]
        assert state['session']['workflow_demo'] == done
        assert done['completed_stages'] == index + 1 and done['phase'] == 'completed'
        assert state['nodes'][-1]['output_artifact_ids'] == [artifact['id']]
        assert state['executions'][-1]['status'] == 'completed'
        assert artifact['metadata']['demo'] and artifact['provenance']['source'] == 'synthetic'
        assert artifact['content']['summary'] and artifact['content']['facts']
        if index:
            assert node['input_artifact_ids'] == [state['artifacts'][-2]['id']]
        assert start_demo(runtime, source['id']) == done
    assert done['step'] == done['total_steps'] == 21 and done['finished']
    assert runtime.store.snapshot(source['id']) == baseline
    assert not runtime.keys and not runtime.jobs and not runtime.turns
    assert advance_demo(runtime, demo_id, 21) == done
    assert runtime.store.snapshot(demo_id) == state

    artifacts = {item['id']: item['content'] for item in state['artifacts']}
    windows = artifacts['experiment-result']['windows']
    statistics = artifacts['evaluation-result']['statistics']
    assert len(windows) == 48 and windows[0]['signal_day'] == 11 and windows[-1]['exit_day'] == 252
    assert all(w['entry_day'] - w['signal_day'] == 1 and w['exit_day'] - w['entry_day'] == 5 for w in windows)
    assert all(a['exit_day'] == b['entry_day'] for a, b in zip(windows, windows[1:]))
    for name, periods in [('overall', windows), ('early', windows[:32]), ('later', windows[32:])]:
        stats = statistics[name]
        assert stats['window_count'] == len(periods)
        assert stats['positive_windows'] == sum(w['gap'] > 0 for w in periods)
        assert stats['gap'] == pytest.approx(sum(w['gap'] for w in periods) / len(periods))
    assert statistics['overall']['gap'] == pytest.approx(-0.00037943750807565)
    diagnostic = artifacts['diagnostic-result']['rows']['values']
    assert len(diagnostic) == 2 and [row[0] for row in diagnostic] == ['前段', '预留后段']
    assert not any(item['type'] == 'StageReport' for item in state['artifacts'])
    assert artifacts['iteration-result']['next_question'] == artifacts['reflection-result']['next_question']
    assert start_demo(owner(tmp_path / 'owner.db'), source['id']) == done


def test_account_scoping_duplicates_and_out_of_order_requests(tmp_path):
    runtime = owner(tmp_path / 'a.db')
    other = owner(tmp_path / 'b.db')
    source = runtime.store.create('原研究', 'stock')
    with pytest.raises(ResearchError) as missing:
        start_demo(other, source['id'])
    assert missing.value.http_status == 404
    with ThreadPoolExecutor(max_workers=6) as pool:
        starts = list(pool.map(lambda _: start_demo(runtime, None), range(6)))
    assert all(s == starts[0] for s in starts)
    demo_id = starts[0]['session_id']
    with pytest.raises(ResearchError):
        advance_demo(other, demo_id, 0)
    with pytest.raises(ResearchError):
        advance_demo(runtime, source['id'], 0)
    with pytest.raises(ResearchError):
        start_demo(runtime, demo_id)
    with pytest.raises(ResearchError) as future:
        advance_demo(runtime, demo_id, 1)
    assert future.value.http_status == 409
    with ThreadPoolExecutor(max_workers=6) as pool:
        responses = list(pool.map(lambda _: advance_demo(runtime, demo_id, 0), range(6)))
    assert {s['step'] for s in responses} == {1}
    snap = runtime.store.snapshot(demo_id)
    assert len(snap['proposals']) == 1 and len(snap['messages']) == 3
    assert advance_demo(runtime, demo_id, 0) == responses[0]
    assert runtime.store.snapshot(demo_id) == snap
    assert start_demo(runtime, source['id'])['session_id'] != demo_id
    assert other.store.sessions() == []


def test_failed_advance_rolls_back_records_and_can_be_retried(tmp_path, monkeypatch):
    runtime = owner(tmp_path / 'owner.db')
    key = start_demo(runtime, None)['session_id']
    advance_demo(runtime, key, 0)
    baseline = runtime.store.snapshot(key)
    original = runtime._record_approval

    def fail_after_write(*args, **kwargs):
        original(*args, **kwargs)
        raise RuntimeError('simulated interruption')

    with monkeypatch.context() as patch:
        patch.setattr(runtime, '_record_approval', fail_after_write)
        with pytest.raises(RuntimeError):
            advance_demo(runtime, key, 1)
    assert runtime.store.snapshot(key) == baseline
    assert advance_demo(runtime, key, 1)['phase'] == 'running'
    assert len(runtime.store.snapshot(key)['approvals']) == 1


def test_explicit_replay_is_idempotent_and_resumes_latest_without_overwriting_history(tmp_path):
    runtime = owner(tmp_path / 'owner.db')
    source = runtime.store.create('用户的研究', 'stock', brief='真实问题')
    source_snapshot = runtime.store.snapshot(source['id'])
    first = start_demo(runtime, source['id'])
    first_id = first['session_id']
    with pytest.raises(ResearchError):
        start_demo(runtime, source['id'], first_id)
    for step in range(21):
        advance_demo(runtime, first_id, step)
    original = runtime.store.snapshot(first_id)
    with pytest.raises(ResearchError):
        start_demo(runtime, None, first_id)
    with ThreadPoolExecutor(max_workers=4) as pool:
        copies = list(pool.map(lambda _: start_demo(runtime, source['id'], first_id), range(4)))
    assert all(s == copies[0] for s in copies)
    second = copies[0]
    assert second['session_id'] != first_id and second['step'] == 0 and second['restart_of'] == first_id
    assert start_demo(runtime, source['id']) == second
    for step in range(21):
        advance_demo(runtime, second['session_id'], step)
    third = start_demo(runtime, source['id'], second['session_id'])
    assert third['session_id'] not in (first_id, second['session_id'])
    assert start_demo(runtime, source['id']) == third
    assert start_demo(runtime, source['id'], first_id)['session_id'] == second['session_id']
    assert runtime.store.snapshot(first_id) == original
    assert runtime.store.snapshot(source['id']) == source_snapshot


def test_running_demo_remains_resumable_after_the_backend_restarts(tmp_path):
    path = tmp_path / 'reopen.db'
    runtime = owner(path)
    key = start_demo(runtime, None)['session_id']
    advance_demo(runtime, key, 0)
    running = advance_demo(runtime, key, 1)
    state = runtime.store.snapshot(key)
    reopened = owner(path)
    reopened.resume()
    assert start_demo(reopened, None) == running
    assert reopened.store.snapshot(key) == state
    assert not reopened.jobs and not reopened.turns
    assert advance_demo(reopened, key, running['step'])['completed_stages'] == 1
