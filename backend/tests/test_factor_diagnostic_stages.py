"""Approval and aggregation with real Qlib Recorder files and a controlled price panel."""

import asyncio
import shutil
from copy import deepcopy
from pathlib import Path
from uuid import uuid4

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app.contracts.base import ExecutionContext
from app.core.events import InMemoryEventBus
from app.integrations.qlib.experiment import QlibExperimentBackend
from app.integrations.qlib.labels import label_expression
from app.main import app, research_runtimes
from app.modules.evaluation.contracts import EvaluationInput
from app.modules.experiment.contracts import ExperimentInput
from app.research_v2 import capabilities
from app.research_v2.agent import AgentReply, STAGE_SKILLS
from app.research_v2.capabilities import Action, recorder_files
from app.research_v2.contracts import ResearchError
from app.research_v2.runtime import file_record
from app.research_v2.stages.factor_diagnostic_worker import measure_pair, measure_residual, neutralization_sample
from app.research_v2.stages.factor_diagnostics import DiagnosticOptions, Factor
from test_research_v2_qlib import wait_until
from test_walk_forward_stage import paired_inputs, propose


def test_factor_measurements_reject_degenerate_samples_and_compare_matched_rows():
    options = DiagnosticOptions(min_valid_days=5, min_instruments=5)
    candidate = Factor(key='new', name='新增', expression='$close')
    baseline = Factor(key='base', name='基准', expression='$open')
    base = np.arange(-5., 6.)
    unique = base**2 - (base**2).mean()
    days = pd.date_range('2020-01-02', periods=6)
    parts = [(day, pd.DataFrame({'new': 4 * base + unique, 'base': base,
                                'label': unique, 'other_baseline': base * 3})) for day in days]
    row = measure_residual(parts, candidate, ['base', 'other_baseline'], options, None)
    assert row['coverage']['valid_rows'] == 66
    assert row['dependent_control_days'] == 6
    assert row['after']['max_abs_exposure'] < 1e-12
    assert row['rank_ic_delta'] > 0
    inverse = [(day, frame.assign(new=-base, label=unique + i * base)) for i, (day, frame) in enumerate(parts)]
    pair = measure_pair(inverse, candidate, baseline, options)
    assert pair['coverage']['valid_days'] == 6
    for metric in ('mean_daily_value_rank_correlation', 'daily_ic_correlation', 'forward_spread_correlation'):
        assert pair[metric] == pytest.approx(-1)
    constant = [(day, pd.DataFrame({'new': base, 'base': base, 'label': base})) for day in days]
    pair = measure_pair(constant, candidate, baseline, options)
    assert pair['mean_daily_value_rank_correlation'] == pytest.approx(1)
    assert pair['daily_ic_correlation'] is pair['forward_spread_correlation'] is None
    row = measure_residual(constant, candidate, ['base'], options, None)
    assert row['before'] is row['after'] is None
    assert row['coverage']['excluded_days'] == {'剩余因子无可评分变异': 6}

    caps = pd.DataFrame({'industry': [1, 2, np.nan, 3.5, 4, 4],
                         'size': [100, 1000, 200, 300, 0, -10]})
    valid = neutralization_sample(caps, 'industry_and_size')
    assert valid.index.tolist() == [0, 1]
    assert valid['size'].tolist() == pytest.approx(np.log([100, 1000]))
    # Distinct, non-singleton industry groups and positive capitalizations support the joint regression.
    industry = np.repeat([1., 2.], 6)
    size = np.arange(12, dtype=float)
    alpha = np.tile([1., -1., 0., 0., -1., 1.], 2)
    risk_panel = pd.DataFrame({'new': 3 * industry + 2 * size + alpha, 'label': alpha,
                               'industry': industry, 'size': size})
    row = measure_residual([(day, risk_panel) for day in days], candidate, ['industry', 'size'], options, 'industry_and_size')
    assert row['after']['ic'] == pytest.approx(1)
    assert row['after']['max_abs_exposure'] < 1e-12


def trained_sources(tmp_path, monkeypatch, *, settings=None, extra_factor=None):
    dates = pd.bdate_range('2020-01-01', periods=115).strftime('%Y-%m-%d').tolist()
    calendar = tmp_path / 'qlib_cn/calendars'
    calendar.mkdir(parents=True)
    (calendar / 'day.txt').write_text('\n'.join(dates) + '\n', encoding='utf-8')
    instruments = tmp_path / 'qlib_cn/instruments'
    instruments.mkdir()
    symbols = [f'SH600{index:03}' for index in range(24)]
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
    monkeypatch.setattr(capabilities, 'STOCK_DATA_ROOT', tmp_path)
    monkeypatch.setenv('QUANT_STOCK_DATA_ROOT', str(tmp_path))
    evaluated, trained = paired_inputs('study', dates[:79])
    payload = trained['metadata']['stage_input']
    payload['preparation']['settings'].update(test_start=dates[80], test_end=dates[-1])
    if settings:
        payload['preparation']['settings'].update(settings)
    if extra_factor:
        payload['factor_specifications'].append(extra_factor)
        payload['preparation']['factors'].append(dict(name=extra_factor['factor_name'], category='新因子',
                                                      required_fields=extra_factor['required_fields'],
                                                      status='READY', detail='prepared'))
    original = ExperimentInput.model_validate(payload)
    context = ExecutionContext(run_id=str(uuid4()), iteration_id='iteration-2', correlation_id='factor-test')
    async def train():
        backend = QlibExperimentBackend(InMemoryEventBus(), capture_validation=True)
        return await asyncio.wait_for(backend.execute(original, context), timeout=60)

    output = asyncio.run(train())
    trained['content'] = output.model_dump(mode='json')
    trained['files'] = [file_record(path) for path in recorder_files(
        output.group_results, ('pred.pkl', 'label.pkl', 'validation_pred.pkl', 'validation_label.pkl'),
    )]
    evaluated['metadata']['stage_input'] = EvaluationInput(experiment=output).model_dump(mode='json')
    evaluated['content']['metadata'].update(test_start=dates[80], test_end=dates[-1], market='test250',
                                            label_expression=label_expression(1),
                                            sample_fingerprint=output.training_metadata['sample_fingerprint'])
    return trained, evaluated


def test_registered_diagnostics_run_after_approval_and_feed_one_report(tmp_path, monkeypatch):
    trained, evaluated = trained_sources(tmp_path, monkeypatch)
    next_action = {}

    async def agent(runtime, session_id, turn, key):
        draft = next_action.pop('draft') if turn['source'] == 'user' else None
        return AgentReply('研究提案', draft)

    with TestClient(app) as client:
        runtime = research_runtimes[None]
        runtime.agent = agent
        session_id = client.post('/api/research/sessions', json={'title': '独立因子诊断'}).raise_for_status().json()['id']
        base = f'/api/research/sessions/{session_id}'
        state = lambda: client.get(base).raise_for_status().json()
        catalog = {row['id']: row for row in client.get('/api/research/sessions/stage-catalog').raise_for_status().json()}
        stages = ('factor_correlation', 'orthogonalization', 'neutralization')
        for slug in stages:
            key = 'stage.' + slug
            assert catalog[key]['artifact_type'] == 'StageReport' and not catalog[key]['requires_model']
            assert STAGE_SKILLS[key] == catalog[key]['skill']
        with runtime.store.transaction(session_id) as records:
            for source in (trained, evaluated):
                source['session_id'] = session_id
                records.put('artifact', source)
                records.put('node', {'id': source['node_id'], 'status': 'completed',
                                     'capability_id': 'stage.' + source['node_stage'],
                                     'output_artifact_ids': [source['id']]})

        session = state()['session']
        corr = runtime.registry.get('stage.factor_correlation')
        opts = corr.input_schema(split='test')
        for field, value in [('iteration', 9), ('stage_lineage', {'hypothesis': 'other', 'experiment': trained['id']})]:
            other = deepcopy(evaluated)
            other['metadata'][field] = value
            with pytest.raises(ResearchError, match='同轮、同假设'):
                corr.preconditions(Action(session, [trained, other], [], None), opts)
        other = deepcopy(evaluated)
        other['input_artifact_ids'] = ['different-experiment']
        with pytest.raises(ResearchError, match='直接引用'):
            corr.preconditions(Action(session, [trained, other], [], None), opts)
        other = deepcopy(evaluated)
        other['content']['metadata']['test_end'] = '2022-12-30'
        with pytest.raises(ResearchError, match='测试窗口'):
            corr.preconditions(Action(session, [trained, other], [], None), opts)
        with pytest.raises(ResearchError, match='StageExperiment'):
            corr.preconditions(Action(session, [evaluated], [], None), corr.input_schema())
        with pytest.raises(ResearchError, match='validation_pred.pkl'):
            corr.preconditions(Action(session, [{**trained, 'files': []}], [], None), corr.input_schema())
        neutral = runtime.registry.get('stage.neutralization')
        with pytest.raises(ResearchError, match=r'\$industry_code.*\$total_mv'):
            neutral.preconditions(Action(session, [trained], [], None), neutral.input_schema(risk='industry_and_size'))

        def execute(draft, edit=None):
            next_action['draft'] = draft
            wait_until(state, lambda snapshot: not snapshot['session']['active_turn'], seconds=25)
            client.post(base + '/messages', json={'message': draft.title, 'request_id': str(uuid4())}).raise_for_status()
            pending = lambda: [row for row in state()['proposals'] if row['status'] == 'pending']
            proposal, = wait_until(pending, bool, seconds=25)
            path = f"{base}/proposals/{proposal['id']}"
            signature = lambda row: {key: row[key] for key in ('version', 'digest')}
            if edit:
                edited = client.put(path, json={**signature(proposal), 'parameters': edit}).raise_for_status().json()
                assert client.post(path + '/approve', json=signature(proposal)).status_code == 409
                proposal = edited
            assert not any(run['proposal_id'] == proposal['id'] for run in state()['executions'])
            run = client.post(path + '/approve', json=signature(proposal)).raise_for_status().json()
            terminal = wait_until(lambda: client.get(f"{base}/executions/{run['id']}").raise_for_status().json(),
                                  lambda row: row['status'] not in ('queued', 'running'), seconds=60)
            assert terminal['status'] == 'completed', terminal
            artifact, = [art for art in state()['artifacts'] if art.get('execution_id') == run['id']]
            assert artifact['metadata']['stage_input'] == proposal['preflight']['stage_input']
            return artifact

        results = [
            execute(propose('stage.factor_correlation', [trained['id'], evaluated['id']], {'split': 'test'})),
            execute(propose('stage.orthogonalization', [trained['id']]), edit={'min_valid_days': 6}),
            execute(propose('stage.neutralization', [trained['id']])),
        ]
        assert [item['content']['method_id'] for item in results] == list(stages)
        assert [item['content']['sample_purpose'] for item in results] == ['assessment_only', 'iteration', 'iteration']
        assert all(item['content']['status'] == 'complete' for item in results)
        assert results[1]['content']['min_valid_days'] == 6
        for result in results[1:]:
            assert result['content']['comparisons'][0]['after']['max_abs_exposure'] < 1e-7
        refs = [evaluated['id'], *[item['id'] for item in results]]
        report = execute(propose('stage.report', refs))
        assert [section['artifact_id'] for section in report['content']['sections']] == refs
        assert all(section['observations'] == result['content']
                   for section, result in zip(report['content']['sections'][1:], results))
