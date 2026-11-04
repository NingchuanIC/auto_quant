import asyncio
import pytest
from app.services.factor_library import FactorLibrary, builtins
from app.services.research import ResearchService
from app.modules.preparation.contracts import PreparationSettings


def test_builtins_match_original_qlib_factors():
    from qlib.contrib.data.loader import Alpha158DL
    expressions, names = Alpha158DL.get_feature_config({'kbar':{}, 'price':{'windows':[0],'feature':['OPEN','HIGH','LOW']}, 'rolling':{'windows':[5,10,20,60],'include':['ROC','MA']}})
    assert [(f['name'],f['expression']) for f in builtins()] == list(zip(names, expressions))


def test_library_isolated_validated_persistent_and_snapshot(tmp_path):
    library = FactorLibrary(tmp_path/'library.sqlite3')
    assert len(library.list('stock')) == len(library.list('future')) == 20
    custom = library.add(asset_type='future', category='manual', name='持仓变化', expression='$oi / Ref($oi, 5)', required_fields=['$oi'], description='持仓变化', source='手动添加')
    assert custom in [f['id'] for f in FactorLibrary(library.path).list('future')]
    assert custom not in [f['id'] for f in library.list('stock')]
    with pytest.raises(ValueError): library.resolve('stock', [custom])
    with pytest.raises(ValueError): library.add(asset_type='stock', category='manual', name='错误', expression='$oi', required_fields=['$oi'])
    with pytest.raises(ValueError): library.add(asset_type='future', category='manual', name='错误', expression='$close', required_fields=['$oi'])
    with pytest.raises(ValueError): library.add(asset_type='future', category='manual', name='错误', expression='Ref($close,-1)', required_fields=['$close'])
    with pytest.raises(ValueError): library.resolve('future', [])
    snapshot = library.resolve('future', [custom])
    library.delete(custom)
    assert snapshot[0]['expression'] == '$oi / Ref($oi, 5)'
    assert library.resolve('future', [custom], previous=snapshot) == snapshot
    with pytest.raises(ValueError): library.resolve('stock', [custom], previous=snapshot)
    with pytest.raises(ValueError): library.delete('base:KMID')


@pytest.mark.asyncio
async def test_save_iteration_does_not_advance_or_change_snapshot(tmp_path):
    library = FactorLibrary(tmp_path/'library.sqlite3')
    service = ResearchService(delay=0, factor_library=library)
    settings = PreparationSettings(baseline_factor_ids=['base:KMID', 'base:MA5'])
    run = await service.start('test', 2, approval_mode='manual', preparation_settings=settings)
    for _ in range(1000):
        state = await service.state(run['run_id'])
        if state.get('pending_approval'): break
        await asyncio.sleep(.01)
    for _ in range(4): state = await service.approve(run['run_id'], 'ACCEPT')
    assert state['approval_stage'] == 'reflection'
    assert [x['name'] for x in state['preparation_settings']['baseline_factors']] == ['KMID','MA5']
    factor_id = state['hypothesis_result']['factor_specifications'][0]['factor_id']
    before = state['run_status'], state['iteration_number'], len(service.events.replay(run['run_id']))
    saved = await service.save_iteration_factor(run['run_id'], 1, factor_id)
    assert saved == await service.save_iteration_factor(run['run_id'], 1, factor_id)
    state = await service.state(run['run_id'])
    assert (state['run_status'], state['iteration_number'], len(service.events.replay(run['run_id']))) == before
    assert len([x for x in library.list('stock') if x['category']=='research']) == 1
    state = await service.approve(run['run_id'], 'ACCEPT')
    assert state['iteration_number'] == 2
    assert saved == await service.save_iteration_factor(run['run_id'], 1, factor_id)
    assert [x['name'] for x in state['preparation_settings']['baseline_factors']] == ['KMID','MA5']

@pytest.mark.asyncio
async def test_api_creates_safe_factors_and_rejects_wrong_market(tmp_path, monkeypatch):
    from httpx import ASGITransport, AsyncClient
    from app.main import app
    library = FactorLibrary(tmp_path/'api.sqlite3')
    monkeypatch.setattr('app.main.factor_library', library)
    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as client:
        payload = {'asset_type':'future','name':'持仓变化','expression':'$oi / Ref($oi, 5)', 'required_fields':['$oi'],
                   'description':'持仓变化','hypothesis':'持仓与收益相关','lookback_window':5,'frequency':'day','expected_direction':'待验证'}
        response = await client.post('/api/factors', json=payload)
        assert response.status_code == 201
        factor_id = response.json()['id']
        future = (await client.get('/api/factors?asset_type=future')).json()
        assert next(x for x in future if x['id'] == factor_id)['specification']['lookback_window'] == 5
        assert all(x['id'] != factor_id for x in (await client.get('/api/factors?asset_type=stock')).json())
        response = await client.post('/api/factors', json={**payload,'asset_type':'stock'})
        assert response.status_code == 400
        response = await client.post('/api/factors', json={**payload,'expression':'$close','required_fields':['$oi']})
        assert response.status_code == 400
        assert (await client.delete('/api/factors/'+factor_id)).status_code == 200
