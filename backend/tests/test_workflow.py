import asyncio
import pytest
from httpx import ASGITransport, AsyncClient
from app.services.research import ResearchService
from app.orchestration.graph import STAGES, build_graph
from app.modules.preparation import MockPreparation
from app.main import app

async def settled(service, run_id):
    for _ in range(200):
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
    assert state['outcome'] == 'ITERATION_LIMIT' and state['run_status'] == 'FAILED'
    assert len([e for e in service.events.replay(run_id) if e.event_type == 'APPROVAL_REQUIRED']) == 2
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
        assert state['outcome'] == 'COMPLETED' and state['run_status'] == 'COMPLETED'
        assert state['current_stage'] == 'reflection' and not state['pending_approval']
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
async def test_automatic_runs_all_stages_without_interrupt():
    service = ResearchService(delay=0)
    run = await service.start('test', 2, approval_mode='auto')
    state = await settled(service, run['run_id'])
    assert state['run_status'] == 'COMPLETED' and state['outcome'] == 'COMPLETED'
    assert [e.module_name for e in service.events.replay(run['run_id']) if e.event_type == 'MODULE_COMPLETED'] == STAGES
    assert not any(e.event_type == 'APPROVAL_REQUIRED' for e in service.events.replay(run['run_id']))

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
@pytest.mark.parametrize('mode', ['auto', 'manual'])
async def test_preparation_settings_are_confirmed_before_preparation(mode):
    from app.contracts.research import PreparationSettings
    service = ResearchService(delay=0)
    run = await service.start('test', 2, approval_mode=mode, require_preparation_confirmation=True)
    run_id = run['run_id']
    for _ in range(200):
        state = await service.state(run_id)
        if state['run_status'] in ('WAITING_FOR_APPROVAL', 'WAITING_FOR_SETTINGS'): break
        await asyncio.sleep(.01)
    if mode == 'manual':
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
