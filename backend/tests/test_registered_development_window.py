"""Exercise the workbench registry with real Qlib recorders and no holdout prices."""
import json
import shutil
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import numpy as np
import pandas as pd
import pytest

from app.contracts.base import ExecutionContext
from app.core.events import InMemoryEventBus
from app.modules.hypothesis.contracts import HypothesisInput
from app.modules.hypothesis.module import MockHypothesis
from app.research_v2 import registered_stages as stages
from app.research_v2.capabilities import Action, recorder_files
from app.research_v2.contracts import ResearchError
from app.research_v2.report import ReportOutput
from app.research_v2.runtime import file_record
from app.services.factor_library import FactorLibrary


def local_prices(root, market, pool, end='2020-02-28'):
    dates = pd.bdate_range('2020-01-01', end).strftime('%Y-%m-%d')
    qlib = root / 'qlib_cn'
    (qlib / 'calendars').mkdir(parents=True)
    (qlib / 'calendars/day.txt').write_text('\n'.join(dates) + '\n')
    (qlib / 'instruments').mkdir()
    symbols = ['SH600000', 'SH600001', 'SH600002']
    for name in ('all', pool):
        (qlib / 'instruments' / f'{name}.txt').write_text(
            ''.join(f'{symbol}\t{dates[0]}\t{dates[-1]}\n' for symbol in symbols))
    features = root / 'features'
    features.mkdir()
    fixture = 'stock' if market == 'stock' else 'futures'
    shutil.copy(Path(__file__).parent / 'fixtures' / fixture / 'features/catalog.json', features)
    t = np.arange(len(dates))
    for i, symbol in enumerate([*symbols, 'SH000300']):
        close = 20 + t * .04 + np.sin(i + t * .2)
        fields = dict(close=close, open=close, high=close + 1, low=close - 1,
                      change=np.zeros(len(t)), factor=np.ones(len(t)), volume=100000 + t)
        for field, values in fields.items():
            directory = features / f'{field}.day'
            directory.mkdir(exist_ok=True)
            np.r_[0, values].astype('<f4').tofile(directory / f'{symbol.lower()}.bin')


def legacy_evaluation_registry(registry, monkeypatch):
    """Replay pre-upgrade evaluation approvals, which had no frozen rolling rule."""
    from dataclasses import replace
    spec = registry.get('stage.evaluation')
    def historical(action, options):
        spec.preconditions(action, options)
        action.metadata.pop('rolling_rule', None)
    monkeypatch.setitem(registry.entries, 'stage.evaluation', replace(spec, preconditions=historical))


def artifact(stage, content, metadata):
    return dict(type=f'Stage{stage.title()}', node_stage=stage, id=str(uuid4()),
                content=content.model_dump(mode='json'), metadata=metadata)


@pytest.mark.asyncio
@pytest.mark.parametrize('market,pool,model', [
    ('stock', 'test250', 'LinearModel'), ('future', 'main_dev', 'LinearModel'), ('stock', 'test250', 'LightGBM'),
])
async def test_registered_development_windows(tmp_path, monkeypatch, market, pool, model):
    local_prices(tmp_path, market, pool)
    root_name = 'STOCK_DATA_ROOT' if market == 'stock' else 'FUTURE_DATA_ROOT'
    monkeypatch.setenv('QUANT_' + root_name, str(tmp_path))
    monkeypatch.setattr(stages, root_name, tmp_path)
    registry = stages.registered_stage_registry()
    legacy_evaluation_registry(registry, monkeypatch)
    ctx = ExecutionContext(run_id=str(uuid4()), iteration_id='iteration-2', correlation_id='window-test')
    hypothesis = await MockHypothesis().execute(HypothesisInput(research_request='momentum', iteration_id=ctx.iteration_id), ctx)
    source = artifact('hypothesis', hypothesis, dict(stage_lineage={}, iteration=2, stage_input={}))
    session = dict(id=str(uuid4()), market=market)
    library = FactorLibrary(tmp_path / 'library.db')

    def preflight(stage, inputs, **parameters):
        capability = registry.get('stage.' + stage)
        options = capability.input_schema.model_validate(parameters)
        action = Action(session, inputs, [], library, context=ctx, events=InMemoryEventBus(), proposal_id=ctx.run_id)
        capability.preconditions(action, options)
        return action, options

    async def execute(stage, inputs, **parameters):
        action, options = preflight(stage, inputs, **parameters)
        result = await registry.get('stage.' + stage).executor(action, options)
        assert result.error is None, result.content
        return {**artifact(stage, result.content, action.metadata), 'files': [file_record(path) for path in result.files]}

    settings = dict(asset_type=market, market=pool, model=model, baseline_factor_ids=['base:ROC5'], num_boost_round=5, early_stopping_rounds=2,
                    train_start='2020-01-02', train_end='2020-01-31',
                    valid_start='2020-02-01', valid_end='2020-02-28',
                    test_start='2022-05-02', test_end='2022-09-30')
    prepared = await execute('preparation', [source], settings=settings)
    assert prepared['metadata']['stage_input']['research_validation_only']
    session['holdout'] = prepared['metadata']['holdout']
    assert session['holdout'] == {'start': '2022-05-02', 'end': '2022-09-30'}
    with pytest.raises(ResearchError, match='冻结'):
        preflight('preparation', [source], settings={**settings, 'test_start': '2022-05-03'})

    experiment = await execute('experiment', [prepared])
    assert experiment['metadata']['stage_input']['research_validation_only']
    training = experiment['content']['training_metadata']
    segments = training['segments']
    assert segments['train'] == ['2020-01-02', '2020-01-29']
    assert segments['test'] == segments['valid'] == ['2020-02-01', '2020-02-26']
    assert training['settings']['test_start'] == '2022-05-02'
    expected_dates = set(pd.bdate_range('2020-02-03', '2020-02-26').strftime('%Y-%m-%d'))
    for group in experiment['content']['group_results']:
        config, pred, label = [pd.read_pickle(path) for path in recorder_files(
            [group], ['dataset_config.pkl', 'pred.pkl', 'label.pkl'])]
        assert list(config['segments']['test']) == segments['valid']
        assert pred.index.equals(label.index)
        assert set(pred.index.get_level_values('datetime').strftime('%Y-%m-%d')) == expected_dates
        # The last label uses Feb 27 and 28, the two reserved trading days.
        prices = np.fromfile(tmp_path / 'features/close.day/sh600000.bin', dtype='<f4')
        assert label.loc[(pd.Timestamp('2020-02-26'), 'SH600000')].iloc[0] == pytest.approx(prices[-1] / prices[-2] - 1)

    evaluated = await execute('evaluation', [experiment])
    meta = evaluated['content']['metadata']
    window = {'split': 'validation', 'start': '2020-02-03', 'end': '2020-02-26'}
    assert meta['evaluation_window'] == window
    reference = meta['daily_rank_ic']
    assert reference['experiment_artifact_id'] == experiment['id']
    owner = next(g for g in experiment['content']['group_results'] if g['group'] == 'experiment')
    assert reference['recorder_id'] == owner['recorder_id']
    detail, = recorder_files([owner], [reference['filename']])
    check = meta['basic_check']
    assert check['status'] == 'insufficient_evidence'  # fixture has only three instruments
    assert check['experiment_artifact_id'] == experiment['id']
    assert check['daily_rank_ic_sha256'] == file_record(detail)['sha256']
    assert check['evaluation_window'] == window
    assert check['periods']['validation']['low_breadth_days'] == len(expected_dates)
    assert check['periods']['validation']['valid_days'] == 0
    document = json.loads(detail.read_text())
    assert document['source'] == {
        'session_id': session['id'], 'stage_lineage': {'hypothesis': source['id'], 'preparation': prepared['id']},
        'iteration_id': 'iteration-2', 'experiment_run_id': ctx.run_id,
        'recorders': {g['group']: {k: g[k] for k in ('experiment_id', 'recorder_id')}
                      for g in experiment['content']['group_results']},
    }
    rows = document['rows']
    assert [r['date'] for r in rows] == list(pd.bdate_range('2020-01-02', '2020-02-28').strftime('%Y-%m-%d'))
    for split, end in [('train', '2020-01-29'), ('validation', '2020-02-26')]:
        sample = [r for r in rows if r['split'] == split]
        assert max(r['date'] for r in sample if r['valid_count']) == end
        assert all(r['reasons'] == ['label_boundary_purged'] for r in sample[-2:])
    # Recompute validation from the two persisted recorders, independently of the diagnostic implementation.
    scores = {}
    for group in experiment['content']['group_results']:
        pred_file, label_file = recorder_files([group], ['pred.pkl', 'label.pkl'])
        scores[group['group']] = pd.read_pickle(pred_file).iloc[:, 0]
        if group['group'] == 'control':
            scores['label'] = pd.read_pickle(label_file).iloc[:, 0]
    frame = pd.DataFrame(scores).dropna()
    for row in (r for r in rows if r['split'] == 'validation' and r['date'] in expected_dates):
        daily = frame.xs(pd.Timestamp(row['date']), level='datetime')
        assert row['valid_count'] == len(daily)
        for group, key in [('control', 'rank_ic_a'), ('experiment', 'rank_ic_b')]:
            if daily[group].nunique() < 2 or daily.label.nunique() < 2:
                assert row[key] is None
            else:
                assert row[key] == pytest.approx(daily[group].corr(daily.label, method='spearman'))
    if market == 'stock':
        config = meta['strategy']['backtest']
        assert [config['start_time'], config['end_time']] == segments['valid']
    curves = json.loads((stages.CHARTS_ROOT / ctx.run_id / 'iteration-2.json').read_text())
    for group in ('control', 'experiment'):
        assert {point['date'] for point in curves[group]} == expected_dates

    class LocalReport:
        async def generate(self, request):
            evidence = json.loads(request.user_prompt)
            assert evidence['window_role'] == 'validation'
            assert evidence['evaluation_window'] == '2020-02-03 至 2020-02-26'
            return SimpleNamespace(response=dict(summary='本轮验证结果', limitations=['合成数据'],
                                                 findings=[dict(metric='days', interpretation='覆盖天数')]))

    monkeypatch.setattr(stages, 'gateway', lambda action: LocalReport())
    report = await execute('report', [evaluated])
    assert report['content']['window_role'] == 'validation'
    assert report['content']['test_window'] == '2020-02-03 至 2020-02-26'
    reflection, _ = preflight('reflection', [source, evaluated, report])
    assert reflection.metadata['stage_input']['evaluation']['metadata']['evaluation_window'] == window

    # Legacy evaluations remain reportable with their own dates, independent of experiment settings.
    del meta['evaluation_window']
    meta.update(test_start='2019-04-01', test_end='2019-06-28')
    historical, _ = preflight('report', [evaluated])
    assert historical.metadata['stage_input']['window_role'] == 'test'
    assert historical.metadata['stage_input']['test_window'] == '2019-04-01 至 2019-06-28'
    stored = {**report['content'], 'test_window': '2019-04-01 至 2019-06-28'}
    del stored['window_role']
    assert ReportOutput.model_validate(stored).window_role == 'test'
    with pytest.raises(ResearchError, match='验证期'):
        preflight('reflection', [source, evaluated])
    del training['prediction_split']
    with pytest.raises(ResearchError, match='验证期'):
        preflight('evaluation', [experiment])
