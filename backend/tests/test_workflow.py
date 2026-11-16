import asyncio
import pytest
from httpx import ASGITransport, AsyncClient
from app.services.research import ResearchService
from app.orchestration.graph import STAGES, build_graph
from app.modules.preparation import MockPreparation
from app.main import app

async def settled(service, run_id):
    for _ in range(1000):
        state = await service.state(run_id)
        if state['run_status'] in ('WAITING_FOR_APPROVAL', 'FAILED', 'COMPLETED'): return state
        await asyncio.sleep(.01)
    raise AssertionError('workflow did not settle')

@pytest.mark.asyncio
async def test_workflow_resume_and_iteration_limit():
    service = ResearchService(delay=0)
    initial = await service.start('momentum', 2)
    run_id = initial['run_id']
    state = await settled(service, run_id)
    assert state['thread_id'] == run_id and state['pending_approval']
    assert state['approval_stage'] == 'hypothesis'
    state = await service.approve(run_id, 'REVISE', '请调整假设')
    assert state['iteration_number'] == 2 and state['pending_approval']
    assert state['module_details']['hypothesis']['input']['context']['review_feedback'] == '请调整假设'
    state = await service.approve(run_id, 'REVISE', '再次改进')
    assert state['iteration_number'] == 3 and state['pending_approval']
    assert len(state['iteration_history']) == 2
    assert len([e for e in service.events.replay(run_id) if e.event_type == 'APPROVAL_REQUIRED']) == 3
    assert all(e.run_id == run_id and e.correlation_id for e in service.events.replay(run_id))

@pytest.mark.asyncio
@pytest.mark.parametrize('decision', ['ACCEPT', 'REJECT'])
async def test_terminal_decisions(decision):
    service = ResearchService(delay=0)
    run = await service.start('test', 2)
    await settled(service, run['run_id'])
    state = await service.approve(run['run_id'], decision)
    if decision == 'ACCEPT':
        for stage in STAGES[1:-1]:
            assert state['approval_stage'] == stage and state['pending_approval']
            state = await service.approve(run['run_id'], decision)
        assert state['current_stage'] == 'reflection' and state['pending_approval']
        state = await service.approve(run['run_id'], 'FINISH')
        assert state['outcome'] == 'COMPLETED' and state['run_status'] == 'COMPLETED'
    else: assert state['outcome'] == 'REJECT' and state['run_status'] == 'FAILED'
    with pytest.raises(RuntimeError): await service.approve(run['run_id'], decision)

@pytest.mark.asyncio
async def test_preparation_failure_stops_workflow():
    service = ResearchService(delay=0)
    class FailingPreparation(MockPreparation):
        async def execute(self, input_data, context): raise RuntimeError('failed')
    modules = dict(zip(STAGES, [None, FailingPreparation(), None, None, None]))
    from app.modules.hypothesis import MockHypothesis
    modules['hypothesis'] = MockHypothesis()
    service.graph = build_graph(service.events, modules=modules, delay=0)
    run = await service.start('test', 2, approval_mode='auto')
    state = await settled(service, run['run_id'])
    assert state['run_status'] == 'FAILED'
    assert state['current_stage'] == 'preparation'
    assert not any(e.module_name == 'experiment' for e in service.events.replay(run['run_id']))

@pytest.mark.asyncio
async def test_api(monkeypatch):
    monkeypatch.setattr('app.main.service', ResearchService(delay=0))
    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as client:
        r = await client.post('/api/runs', json={'research_request': 'test'})
        assert r.status_code == 201
        run_id = r.json()['run_id']
        assert (await client.get(f'/api/runs/{run_id}')).status_code == 200
        assert (await client.get(f'/api/runs/{run_id}/events')).json()['events'][0]['event_type'] == 'RUN_STARTED'
        assert (await client.post(f'/api/runs/{run_id}/approval', json={'decision': 'ACCEPT'})).status_code == 409
        assert (await client.get('/api/runs/not-a-uuid')).status_code == 400


@pytest.mark.asyncio
async def test_built_frontend_is_served_without_shadowing_api():
    from app.main import frontend_dist
    if not (frontend_dist / 'index.html').is_file():
        pytest.skip('frontend build is not present')
    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as client:
        page = await client.get('/')
        assert page.status_code == 200 and '<div id="root">' in page.text
        health = await client.get('/api/health')
        assert health.status_code == 200 and health.json()['status'] == 'ok'

@pytest.mark.asyncio
async def test_automatic_runs_all_stages_without_interrupt():
    service = ResearchService(delay=0)
    run = await service.start('test', 2, approval_mode='auto')
    state = await settled(service, run['run_id'])
    assert state['run_status'] == 'COMPLETED' and state['outcome'] == 'COMPLETED'
    assert [e.module_name for e in service.events.replay(run['run_id']) if e.event_type == 'MODULE_COMPLETED'] == STAGES * 2
    assert len(state['iteration_history']) == 1
    assert state['module_details']['hypothesis']['input']['research_request'] == state['iteration_history'][0]['module_details']['reflection']['output']['proposed_next_hypothesis']
    assert not any(e.event_type == 'APPROVAL_REQUIRED' for e in service.events.replay(run['run_id']))

@pytest.mark.asyncio
async def test_automatic_mode_never_waits_for_experiment_settings():
    service = ResearchService(delay=0)
    run = await service.start('test', 3, approval_mode='auto', require_preparation_confirmation=True)
    state = await settled(service, run['run_id'])
    assert state['run_status'] == 'COMPLETED' and state['iteration_number'] == 3
    assert state['require_preparation_confirmation'] is False
    assert not any(e.event_type in ('PREPARATION_SETTINGS_REQUIRED', 'APPROVAL_REQUIRED') for e in service.events.replay(run['run_id']))

@pytest.mark.asyncio
async def test_explicit_auto_policy_uses_existing_manual_approval_and_settings_interfaces():
    service = ResearchService(delay=0)
    run = await service.start('test', 3, approval_mode='manual', require_preparation_confirmation=True)
    state = await settled(service, run['run_id'])
    assert state['run_status'] == 'WAITING_FOR_APPROVAL'
    policy = await service.enable_auto_iterations(run['run_id'])
    assert policy['target_iteration'] == 3 and policy['status'] == 'STARTED'
    assert (await service.enable_auto_iterations(run['run_id']))['status'] == 'ALREADY_RUNNING'
    for _ in range(150):
        state = await service.state(run['run_id'])
        if state['run_status'] in ('COMPLETED', 'FAILED', 'CANCELLED'): break
        await asyncio.sleep(.05)
    assert state['run_status'] == 'COMPLETED' and state['iteration_number'] == 3
    assert len(state['iteration_history']) == 2
    assert sum(e.event_type == 'PREPARATION_SETTINGS_REQUIRED' for e in service.events.replay(run['run_id'])) == 3
    assert sum(e.event_type == 'APPROVAL_RECEIVED' for e in service.events.replay(run['run_id'])) == 15
    await asyncio.gather(*list(service.tasks))
    assert run['run_id'] not in service.auto_targets


@pytest.mark.asyncio
async def test_manual_research_can_explicitly_auto_iterate_past_original_plan():
    service = ResearchService(delay=0)
    run = await service.start('test', 3, approval_mode='manual', require_preparation_confirmation=True)
    await settled(service, run['run_id'])
    assert (await service.enable_auto_iterations(run['run_id'], 5))['target_iteration'] == 5
    for _ in range(250):
        state = await service.state(run['run_id'])
        if state['run_status'] in ('COMPLETED', 'FAILED', 'CANCELLED'): break
        await asyncio.sleep(.05)
    assert state['run_status'] == 'COMPLETED'
    assert state['iteration_number'] == 5
    assert len(state['iteration_history']) == 4

@pytest.mark.asyncio
async def test_auto_policy_can_be_stopped_before_any_approval():
    service = ResearchService(delay=0)
    run = await service.start('test', 3, approval_mode='manual')
    state = await settled(service, run['run_id'])
    assert state['run_status'] == 'WAITING_FOR_APPROVAL'
    await service.enable_auto_iterations(run['run_id'], 3)
    assert service.disable_auto_iterations(run['run_id']) == 3
    await asyncio.sleep(.05)
    state = await service.state(run['run_id'])
    assert state['run_status'] == 'WAITING_FOR_APPROVAL'
    assert not any(e.event_type == 'APPROVAL_RECEIVED' for e in service.events.replay(run['run_id']))

@pytest.mark.asyncio
async def test_incomplete_preparation_keeps_details_and_stops():
    from app.contracts.research import PreparationOutput
    class MissingPreparation:
        async def execute(self, input_data, context):
            return PreparationOutput(factor_names=['new'], required_data=['unknown'], notes=['未找到数据'], status='FAILED', data_status='MISSING')
    service = ResearchService(delay=0)
    service.graph = build_graph(service.events, delay=0, preparation_module=MissingPreparation())
    run = await service.start('test', 2, approval_mode='auto')
    state = await settled(service, run['run_id'])
    assert state['run_status'] == 'FAILED'
    assert state['module_details']['preparation']['output']['data_status'] == 'MISSING'
    assert not any(e.module_name == 'experiment' for e in service.events.replay(run['run_id']))

@pytest.mark.asyncio
async def test_manual_preparation_settings_are_confirmed_before_preparation():
    from app.contracts.research import PreparationSettings
    service = ResearchService(delay=0)
    run = await service.start('test', 2, approval_mode='manual', require_preparation_confirmation=True)
    run_id = run['run_id']
    for _ in range(200):
        state = await service.state(run_id)
        if state['run_status'] in ('WAITING_FOR_APPROVAL', 'WAITING_FOR_SETTINGS'): break
        await asyncio.sleep(.01)
    state = await service.approve(run_id, 'ACCEPT')
    assert state['run_status'] == 'WAITING_FOR_SETTINGS'
    assert 'preparation' not in state['module_details']
    settings = PreparationSettings(model='XGBoost', market='csi500', max_depth=5)
    await service.configure_preparation(run_id, settings)
    for _ in range(200):
        state = await service.state(run_id)
        if 'preparation' in state.get('module_details', {}): break
        await asyncio.sleep(.01)
    assert state['module_details']['preparation']['input']['settings']['model'] == 'XGBoost'
    assert state['module_details']['preparation']['input']['settings']['market'] == 'csi500'
    assert state['module_details']['preparation']['input']['settings']['max_depth'] == 5
    with pytest.raises(RuntimeError):
        await service.configure_preparation(run_id, settings)

@pytest.mark.asyncio
async def test_saved_history_survives_restart(tmp_path):
    service = ResearchService(delay=0, history_dir=tmp_path)
    run = await service.start('durable test', 2, approval_mode='auto')
    run_id = run['run_id']
    await settled(service, run_id)
    await asyncio.gather(*list(service.tasks))
    saved = (tmp_path / f'{run_id}.json').read_text(encoding='utf-8')
    assert 'secret-test-key' not in saved
    restored = ResearchService(delay=0, history_dir=tmp_path)
    state = await restored.state(run_id)
    assert state['run_status'] == 'COMPLETED'
    assert state['module_details']['hypothesis']
    assert restored.history()[0]['id'] == run_id
    assert restored.events.replay(run_id)


@pytest.mark.asyncio
async def test_hypothesis_settings_apply_and_invalid_values_fall_back():
    class ConfiguredHypothesis:
        async def execute(self, inp, ctx):
            result = await MockHypothesis().execute(inp, ctx)
            return result.model_copy(update={'experiment_settings': {'model':'MLP', 'market':'csi500', 'mlp_batch_size':64, 'max_depth':999, 'train_start':'2009-01-01'}})
    from app.modules.hypothesis import MockHypothesis
    service = ResearchService(delay=0)
    service.graph = build_graph(service.events, delay=0, hypothesis_module=ConfiguredHypothesis())
    run = await service.start('test', 2)
    state = await settled(service, run['run_id'])
    settings = state['preparation_settings']
    assert settings['model'] == 'MLP' and settings['market'] == 'csi500'
    assert settings['mlp_batch_size'] == 64 and settings['max_depth'] == 8
    assert settings['train_start'] == '2009-01-01'

@pytest.mark.asyncio
@pytest.mark.parametrize('count', [3, 5])
async def test_automatic_iterations_preserve_each_complete_round(count, tmp_path):
    service = ResearchService(delay=0, history_dir=tmp_path)
    run = await service.start('original', count, approval_mode='auto')
    state = await settled(service, run['run_id'])
    await asyncio.gather(*list(service.tasks))
    assert state['run_status'] == 'COMPLETED' and state['iteration_number'] == count
    assert len(state['iteration_history']) == count - 1
    for entry in state['iteration_history']:
        assert set(entry['module_details']) == set(STAGES)
    restored = ResearchService(delay=0, history_dir=tmp_path)
    assert len((await restored.state(run['run_id']))['iteration_history']) == count - 1

@pytest.mark.asyncio
async def test_manual_can_continue_beyond_automatic_limit_and_finish():
    service = ResearchService(delay=0)
    run = await service.start('original', 1, approval_mode='manual')
    state = await settled(service, run['run_id'])
    for iteration in range(1, 5):
        for stage in STAGES[:-1]:
            assert state['approval_stage'] == stage
            state = await service.approve(run['run_id'], 'ACCEPT')
        assert state['approval_stage'] == 'reflection'
        if iteration < 4:
            expected = state['reflection_result']['proposed_next_hypothesis']
            state = await service.approve(run['run_id'], 'ACCEPT')
            assert state['iteration_number'] == iteration + 1
            assert state['module_details']['hypothesis']['input']['research_request'] == expected
    state = await service.approve(run['run_id'], 'FINISH')
    assert state['run_status'] == 'COMPLETED' and len(state['iteration_history']) == 3

@pytest.mark.asyncio
async def test_prior_iteration_curve_uses_its_own_chart(tmp_path, monkeypatch):
    from types import SimpleNamespace
    import json
    run_id = '11111111-1111-4111-8111-111111111111'
    state = {'run_id':run_id,'iteration_number':2,'evaluation_result':{'metadata':{'chart_iteration':'iteration-2'}},'iteration_history':[{'iteration_number':1,'module_details':{'evaluation':{'output':{'metadata':{'chart_iteration':'iteration-1'}}}}}]}
    async def get_state(value): return state
    monkeypatch.setattr('app.main.service', SimpleNamespace(state=get_state))
    monkeypatch.setattr('app.main.CHARTS_ROOT', tmp_path / 'charts')
    folder = tmp_path/'charts'/run_id
    folder.mkdir(parents=True)
    (folder/'iteration-1.json').write_text(json.dumps({'control':[{'date':'first'}]}))
    (folder/'iteration-2.json').write_text(json.dumps({'control':[{'date':'second'}]}))
    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as client:
        assert (await client.get(f'/api/runs/{run_id}/evaluation/series?iteration=1')).json()['control'][0]['date'] == 'first'
        assert (await client.get(f'/api/runs/{run_id}/evaluation/series?iteration=2')).json()['control'][0]['date'] == 'second'

@pytest.mark.asyncio
async def test_empty_hypothesis_uses_example_and_settings_are_preserved():
    service = ResearchService(delay=0)
    run = await service.start('', 1, approval_mode='auto', experiment_settings_request='使用中证500')
    state = await settled(service, run['run_id'])
    inp = state['module_details']['hypothesis']['input']
    assert inp['research_request'] == '研究10日价格动量作为预测因子的效果'
    assert inp['experiment_settings_request'] == '使用中证500'

@pytest.mark.asyncio
async def test_next_iteration_ignores_reflection_experiment_settings():
    from app.modules.reflection import MockReflection
    class SeparateReflection(MockReflection):
        async def execute(self, input_data, context):
            result = await super().execute(input_data, context)
            return result.model_copy(update={'proposed_next_hypothesis': '新因子要求', 'proposed_next_experiment_settings': '模型 XGBoost'})
    service = ResearchService(delay=0)
    service.graph = build_graph(service.events, delay=0, reflection_module=SeparateReflection())
    run = await service.start('原始假设', 2, approval_mode='auto', experiment_settings_request='模型 LightGBM')
    state = await settled(service, run['run_id'])
    assert state['run_status'] == 'COMPLETED'
    first = state['iteration_history'][0]['module_details']['hypothesis']['input']
    second = state['module_details']['hypothesis']['input']
    assert first['research_request'] == '原始假设' and first['experiment_settings_request'] == '模型 LightGBM'
    assert second['research_request'] == '新因子要求' and second['experiment_settings_request'] == ''
