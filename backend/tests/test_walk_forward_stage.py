"""Exercise approval, matching lineage, deterministic closeout and a real Qlib worker."""
import hashlib
import shutil
from copy import deepcopy
from pathlib import Path
from uuid import uuid4

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app.contracts.base import ArtifactReference, ExecutionContext
from app.core.events import InMemoryEventBus
from app.main import app, research_runtimes
from app.integrations.qlib.contracts import FactorSpecification
from app.modules.evaluation.contracts import EvaluationInput, EvaluationOutput
from app.modules.experiment.contracts import ExperimentInput, ExperimentOutput
from app.modules.preparation.contracts import PreparationOutput, PreparationSettings, PreparedFactor
from app.research_v2 import rolling_training
from app.research_v2.agent import AgentReply, STAGE_SKILLS
from app.research_v2.capabilities import Action
from app.research_v2.contracts import ProposalDraft, ResearchError
from app.research_v2.stages.walk_forward import stage as walk
from app.research_v2.walk_forward import decision, score
from app.services.factor_library import builtins
from test_research_v2_qlib import wait_until


def development_calendar(tmp_path, monkeypatch):
    dates = pd.bdate_range('2020-01-01', periods=105).strftime('%Y-%m-%d').tolist()
    calendar = tmp_path / 'qlib_cn/calendars/day.txt'
    calendar.parent.mkdir(parents=True)
    calendar.write_text('\n'.join(dates) + '\n', encoding='utf-8')
    monkeypatch.setattr(rolling_training, 'STOCK_DATA_ROOT', tmp_path)
    monkeypatch.setenv('QUANT_STOCK_DATA_ROOT', str(tmp_path))
    return dates, calendar


def paired_inputs(session_id, dates, *, model='LinearModel', horizon=1):
    baseline = next(factor for factor in builtins() if factor['name'] == 'ROC5')
    settings = PreparationSettings(model=model, label_horizon_days=horizon, baseline_factors=[baseline],
                                   train_start=dates[5], train_end=dates[44], valid_start=dates[45],
                                   valid_end=dates[-1], test_start='2021-01-01', test_end='2021-01-31',
                                   num_boost_round=5, early_stopping_rounds=2)
    factor = FactorSpecification(factor_id='roc3', factor_name='ROC3', description='三日变化',
                                 hypothesis='观察短期价量', required_fields=['$close'],
                                 qlib_expression='$close/Ref($close,3)-1', implementation_type='QLIB_EXPRESSION',
                                 lookback_window=3, expected_direction='positive')
    prepared = PreparationOutput(factor_names=['ROC3'], required_data=['$close'], notes=[], status='READY',
                                 factors=[PreparedFactor(name='ROC3', category='新因子', required_fields=['$close'],
                                                         status='READY', detail='prepared')], settings=settings)
    inp = ExperimentInput(preparation=prepared, factor_specifications=[factor], run_id='source', iteration_id='iteration-2')
    ref = ArtifactReference(uri='qlib://recorder', kind='source', availability='existing')
    experiment = ExperimentOutput(experiment_ref=ref, recorder_ref=ref, model_artifact=ref, dataset_config_artifact=ref,
                                  prediction_artifact=ref, label_artifact=ref, execution_status='COMPLETED',
                                  group_results=[{'group': 'control'}, {'group': 'experiment'}],
                                  training_metadata={'settings': settings.model_dump(mode='json')})
    evaluation = EvaluationOutput(signal_analysis_results={}, portfolio_analysis_results={}, benchmark_comparison={},
                                  evaluation_artifacts=[], warnings=[], evaluation_status='COMPLETED',
                                  metadata={'test_start': '2021-01-01', 'test_end': '2021-01-31'},
                                  groups=[{'group': 'control', 'metrics': {'rank_ic': 0.02}},
                                          {'group': 'experiment', 'metrics': {'rank_ic': 0.12}}])
    common = {'session_id': session_id, 'market': 'stock', 'version': 1, 'quality': 'verified', 'files': []}
    trained = {**common, 'id': 'paired-fit', 'type': 'StageExperiment', 'node_stage': 'experiment', 'node_id': 'node-fit',
               'content': experiment.model_dump(mode='json'), 'metadata': {
                   'iteration': 2, 'stage_lineage': {'hypothesis': 'h2'}, 'stage_input': inp.model_dump(mode='json')}}
    evaluated = {**common, 'id': 'paired-test', 'type': 'StageEvaluation', 'node_stage': 'evaluation', 'node_id': 'node-test',
                 'input_artifact_ids': [trained['id']], 'content': evaluation.model_dump(mode='json'), 'metadata': {
                     'iteration': 2, 'stage_lineage': {'hypothesis': 'h2', 'experiment': trained['id']},
                     'stage_input': EvaluationInput(experiment=experiment).model_dump(mode='json')}}
    return evaluated, trained


def propose(stage, inputs, parameters=None):
    return ProposalDraft(capability_id=stage, skill=STAGE_SKILLS[stage], parameters=parameters or {},
                         input_artifact_ids=inputs, title='检查异常增益', research_question='增益能否重现？',
                         rationale='回测实验组排名表现异常突出', success_criteria=['记录三窗覆盖'],
                         failure_criteria=['缺少已冻结实验数据'])


def test_walk_forward_rejects_invalid_type_lineage_window_and_trigger(tmp_path, monkeypatch):
    dates, calendar = development_calendar(tmp_path, monkeypatch)
    evaluated, trained = paired_inputs('study', dates)
    session = {'id': 'study', 'market': 'stock'}
    params = walk.WalkForwardOptions()
    action = Action(session, [trained, evaluated], [], None)
    walk.preflight(action, params)
    frozen = action.metadata['stage_input']
    assert frozen['calendar_sha256'] == hashlib.sha256(calendar.read_bytes()).hexdigest()
    assert len(frozen['windows']) == 3 and frozen['windows'][-1]['score_end'] < frozen['assessment_window']['start']

    cases = [
        ('INCOMPATIBLE_ARTIFACT', lambda a, b: [a]),
        ('INCOMPATIBLE_ARTIFACT', lambda a, b: [a, {**b, 'type': 'StagePreparation'}]),
        ('INCOMPATIBLE_ARTIFACT', lambda a, b: [a, {**b, 'id': 'other-fit'}]),
        ('INCOMPATIBLE_ARTIFACT', lambda a, b: [a, {**b, 'session_id': 'other-study'}]),
        ('INCOMPATIBLE_ARTIFACT', lambda a, b: [a, {**b, 'metadata': {**b['metadata'], 'iteration': 1}}]),
        ('INCOMPATIBLE_ARTIFACT', lambda a, b: [a, {**b, 'metadata': {**b['metadata'], 'stage_lineage': {'hypothesis': 'h3'}}}]),
    ]
    for code, alter in cases:
        with pytest.raises(ResearchError) as exc:
            walk.preflight(Action(session, alter(evaluated, trained), [], None), params)
        assert exc.value.code == code
    other = deepcopy(evaluated)
    other['content']['metadata']['test_start'] = dates[-1]
    with pytest.raises(ResearchError, match='超出批准'):
        walk.preflight(Action(session, [other, trained], [], None), params)

    other['content']['metadata'] = evaluated['content']['metadata']
    other['content']['groups'][1]['metrics']['rank_ic'] = .03
    with pytest.raises(ResearchError, match='未达到'):
        walk.preflight(Action(session, [other, trained], [], None), params)
    other['content']['groups'][1]['metrics'].clear()
    with pytest.raises(ResearchError, match='配对 rank_ic'):
        walk.preflight(Action(session, [other, trained], [], None), params)
    del trained['metadata']['stage_input']['preparation']['settings']['baseline_factors']
    with pytest.raises(ResearchError, match='baseline_factors'):
        walk.preflight(Action(session, [evaluated, trained], [], None), params)


@pytest.mark.parametrize('strong', [True, False])
def test_agent_approval_and_aggregate_report(tmp_path, monkeypatch, strong):
    dates, _ = development_calendar(tmp_path, monkeypatch)
    called = []
    next_action = {}

    async def agent(runtime, session_id, turn, key):
        if turn['source'] == 'user':
            return AgentReply('请审批', next_action.pop('draft'))
        artifacts = runtime.store.snapshot(session_id)['artifacts']
        report = next((art for art in artifacts if art['node_stage'] == 'walk_forward'), None)
        if report and not any(art['node_stage'] == 'report' for art in artifacts):
            return AgentReply('请审批聚合报告', propose('stage.report', ['paired-test', report['id']]))
        return AgentReply('已读取结果')

    async def run_windows(frozen, context, events, session_id, lineage):
        called.append(frozen)
        assert frozen.rule.min_valid_days == 6
        assert frozen.evaluation_id == 'paired-test' and lineage['hypothesis'] == 'h2'
        results = []
        for window in frozen.windows:
            rows = [dict(split=split, valid_count=5, rank_ic_a=.10, rank_ic_b=rank_ic,
                         delta_b_minus_a=rank_ic - .10, status='ok', reasons=[])
                    for split, rank_ic in [('train', .15), ('validation', .10)]
                    for _ in range(6 if strong or window.number != 2 else 4)]
            results.append(score(window.model_dump(mode='json'), rows, frozen.rule))
        return decision(results, frozen.rule), []

    monkeypatch.setattr(walk, 'run_windows', run_windows)
    with TestClient(app) as client:
        runtime = research_runtimes[None]
        runtime.agent = agent
        session_id = client.post('/api/research/sessions', json={'title': '滚动验证'}).raise_for_status().json()['id']
        base = f'/api/research/sessions/{session_id}'
        catalog = client.get('/api/research/sessions/stage-catalog').raise_for_status().json()
        definition = next(row for row in catalog if row['id'] == 'stage.walk_forward')
        assert definition['artifact_type'] == 'StageReport' and not definition['requires_model']
        with runtime.store.transaction(session_id) as records:
            for source in paired_inputs(session_id, dates):
                records.put('artifact', source)
                records.put('node', {'id': source['node_id'], 'status': 'completed',
                                     'capability_id': 'stage.' + source['node_stage'],
                                     'output_artifact_ids': [source['id']]})

        state = lambda: client.get(base).raise_for_status().json()
        pending = lambda: [row for row in state()['proposals'] if row['status'] == 'pending']
        next_action['draft'] = propose('stage.walk_forward', ['paired-fit', 'paired-test'])
        client.post(base + '/messages', json={'message': '检查异常表现', 'request_id': str(uuid4())}).raise_for_status()
        original, = wait_until(pending, bool, seconds=20)
        assert called == []
        path = f"{base}/proposals/{original['id']}"
        signature = lambda row: {field: row[field] for field in ('version', 'digest')}
        edited = client.put(path, json={**signature(original), 'parameters': {'min_valid_days': 6}}).raise_for_status().json()
        assert client.post(path + '/approve', json=signature(original)).status_code == 409
        run = client.post(path + '/approve', json=signature(edited)).raise_for_status().json()
        terminal = wait_until(state, lambda s: any(r['id'] == run['id'] and r['status'] not in ('queued', 'running')
                                                  for r in s['executions']), seconds=20)
        assert len(called) == 1
        check, = (art for art in terminal['artifacts'] if art['node_stage'] == 'walk_forward')
        assert check['content']['status'] == ('stopped' if strong else 'insufficient')
        assert check['content']['source_artifact_ids'] == ['paired-test', 'paired-fit']
        if strong:
            assert terminal['session']['status'] == 'stopped'
            assert terminal['approvals'][-1]['source'] == 'walk_forward_closeout'
            assert client.post(path + '/approve', json=signature(edited)).json()['id'] == run['id']
            assert client.post(base + '/messages', json={'message': '继续', 'request_id': str(uuid4())}).status_code == 409
        else:
            assert terminal['session']['status'] == 'active' and check['content']['valid_windows'] == 2
            report, = wait_until(pending, bool, seconds=20)
            client.post(f"{base}/proposals/{report['id']}/approve", json=signature(report)).raise_for_status()
        bundle = wait_until(lambda: [a for a in state()['artifacts'] if a['node_stage'] == 'report'], bool, seconds=20)[0]
        assert [section['artifact_id'] for section in bundle['content']['sections']] == ['paired-test', check['id']]
        if strong:
            assert terminal['session']['stop_report_id'] == bundle['id']


@pytest.mark.asyncio
@pytest.mark.parametrize('model,horizon', [('LinearModel', 1), ('LightGBM', 5)])
async def test_real_rolling_worker_never_reads_test_prices(tmp_path, monkeypatch, model, horizon):
    dates, _ = development_calendar(tmp_path, monkeypatch)
    symbols = [f'SH60000{i}' for i in range(8)]
    instruments = tmp_path / 'qlib_cn/instruments'
    instruments.mkdir()
    (instruments / 'test250.txt').write_text(
        ''.join(f'{symbol}\t{dates[0]}\t{dates[-1]}\n' for symbol in symbols), encoding='utf-8')
    features = tmp_path / 'features'
    close_dir = features / 'close.day'
    close_dir.mkdir(parents=True)
    shutil.copy(Path(__file__).parent / 'fixtures/stock/features/catalog.json', features)
    t = np.arange(len(dates))
    for index, symbol in enumerate(symbols):
        close = 20 + t * .04 + 2 * np.sin(index + t * .23) + .5 * np.cos(index * 1.3 + t * .47)
        np.r_[0, close].astype('<f4').tofile(close_dir / f'{symbol.lower()}.bin')
    evaluated, trained = paired_inputs('study', dates, model=model, horizon=horizon)
    ctx = ExecutionContext(run_id='walk', iteration_id='iteration-2', correlation_id='walk')
    action = Action({'id': 'study', 'market': 'stock'}, [evaluated, trained], [], None,
                    context=ctx, events=InMemoryEventBus())
    params = walk.WalkForwardOptions(min_valid_days=5, min_shared_instruments=3)
    walk.preflight(action, params)
    action.frozen = deepcopy(action.metadata)
    result = await walk.execute(action, params)
    assert len(result.files) == 3 and all(path.is_file() for path in result.files)
    assert len(result.content.windows) == 3
    assert all(window.validation.valid_days > 0 for window in result.content.windows)
    for window in result.content.windows:
        assert window.segments['test'] == (window.score_start, window.score_label_end)
        assert window.segments['train'][1] < window.segments['test'][0]
        if model == 'LightGBM':
            assert window.segments['train'][1] < window.segments['valid'][0]
            assert window.segments['valid'][1] < window.segments['test'][0]
