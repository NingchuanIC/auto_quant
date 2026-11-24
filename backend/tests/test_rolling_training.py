from types import SimpleNamespace
from uuid import uuid4
import pytest
from app.research_v2 import rolling_training as rolling
from app.research_v2.walk_forward import RollingRule
from test_registered_development_window import local_prices
from app.modules.hypothesis.module import MockHypothesis, HypothesisInput
from app.modules.preparation.contracts import PreparationSettings, PreparationOutput
from app.modules.experiment.contracts import ExperimentInput
from app.services.factor_library import builtins

@pytest.mark.asyncio
async def test_six_fits_and_holdout(tmp_path, monkeypatch):
    from test_v2_acceptance import change_holdout_only
    local_prices(tmp_path,'stock','test250',end='2020-05-29')
    monkeypatch.setenv('QUANT_STOCK_DATA_ROOT', str(tmp_path))
    monkeypatch.setattr(rolling,'STOCK_DATA_ROOT', tmp_path)
    baseline = next(b for b in builtins() if b['name']=='ROC5')
    settings = PreparationSettings(market='test250', model='LightGBM', num_boost_round=3,
        early_stopping_rounds=2, baseline_factors=[baseline], baseline_factor_ids=[baseline['id']],
        train_start='2020-01-02', train_end='2020-01-31',valid_start='2020-02-03',valid_end='2020-04-30',
        test_start='2020-05-01',test_end='2020-05-29')
    hyp = await MockHypothesis().execute(HypothesisInput(iteration_id='iteration-1',research_request='test'),SimpleNamespace(iteration_id='iteration-1'))
    prep = PreparationOutput(status='READY', settings=settings, factor_names=['Momentum10'], required_data=['$close'], notes=[],
        factors=[dict(name='Momentum10', category='新因子',required_fields=['$close'],status='READY',detail='ready')])
    inp = ExperimentInput(preparation=prep, factor_specifications=hyp.factor_specifications,run_id='test',iteration_id='iteration-1',research_validation_only=True)
    async def run(*, interrupt=False, missing=False):
        state = dict(windows=[],rule=RollingRule(min_valid_days=5,min_shared_instruments=2).model_dump())
        evaluation = dict(id=str(uuid4()),session_id='test',metadata={'stage_lineage':{}})
        experiment = {'metadata':{'stage_input':inp.model_dump(mode='json')}}
        if interrupt:
            def checkpoint(**changes):
                state.update(changes)
                if 'windows' in changes:
                    raise InterruptedError()
            with pytest.raises(InterruptedError):
                await rolling.run_windows(evaluation, experiment, state, checkpoint)
            first = state['windows'][0]['recorders']
        result = await rolling.run_windows(evaluation, experiment, state, state.update)
        if missing:
            return result
        if interrupt:
            assert result['windows'][0]['recorders'] == first
        assert len({r['recorder_id'] for w in result['windows'] for r in w['recorders'].values()}) == 6
        for w in result['windows']:
            seg = w['segments']
            assert seg['train'][1] < seg['valid'][0] <= seg['valid'][1] < seg['test'][0]
            assert seg['test'] == [w['score_start'],w['score_label_end']]
            del w['recorders']
        return result
    before = await run(interrupt=True)
    change_holdout_only(tmp_path, settings.model_dump(mode='json'))
    assert await run() == before

    import numpy as np
    for prices in (tmp_path / 'features/close.day').glob('*.bin'):
        data = np.fromfile(prices, dtype='<f4')
        data[1:] = np.nan
        data.tofile(prices)
    result = await run(missing=True)
    assert result['status'] == 'insufficient' and '第 1 窗口' in result['reason']
    assert '前瞻收益标签' in result['reason']

