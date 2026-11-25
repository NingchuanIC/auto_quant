"""Approval, real Qlib scoring and aggregation for the registered experiment checks."""
import asyncio
import pickle
from copy import deepcopy
from uuid import uuid4

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.contracts.base import ExecutionContext
from app.core.events import InMemoryEventBus
from app.integrations.qlib.experiment import QlibExperimentBackend
from app.main import app, research_runtimes
from app.modules.experiment.contracts import ExperimentInput
from app.research_v2.agent import AgentReply, STAGE_SKILLS
from app.research_v2.capabilities import Action, recorder_files
from app.research_v2.contracts import ResearchError
from app.research_v2.runtime import file_record
from app.research_v2.stages.experiment_check_worker import hac_test
from test_factor_diagnostic_stages import trained_sources
from test_research_v2_qlib import wait_until
from test_walk_forward_stage import propose


METHODS = ['parameter_sensitivity', 'marginal_contribution', 'ablation', 'robustness',
           'statistical_significance', 'risk_exposure']


def test_hac_preserves_calendar_gaps_and_rejects_degenerate_pairs():
    dates = pd.bdate_range('2020-01-02', periods=48)
    usable = dates.delete([8, 9, 31])
    differences = .08 + .035 * np.sin(np.arange(len(usable)) / 3)
    daily = [(day, 24, {'control': (0, 0), 'experiment': (0, diff)}) for day, diff in zip(usable, differences)]
    result = hac_test(daily, dates, 10, 5)
    assert result['verdict'] == 'positive'
    assert result['bandwidth'] >= 4
    assert result['ci95'][0] > 0 and result['p_value'] < .05
    assert result['standard_error'] != pytest.approx(hac_test(daily, usable, 10, 5)['standard_error'])
    assert hac_test(daily[:35], dates, 10, 5)['verdict'] == 'insufficient'
    constant = [(day, 24, {'control': (0, .1), 'experiment': (0, .2)}) for day in dates]
    assert hac_test(constant, dates, 10, 1)['p_value'] is None


def parameter_variant(reference, alpha):
    variant = deepcopy(reference)
    variant.update(id=f'fit-{alpha}', node_id=f'fit-node-{alpha}')
    payload = variant['metadata']['stage_input']
    payload['preparation']['settings']['linear_alpha'] = alpha
    context = ExecutionContext(run_id=str(uuid4()), iteration_id='iteration-2', correlation_id='checks')
    payload['run_id'] = context.run_id
    original = ExperimentInput.model_validate(payload)

    async def train():
        backend = QlibExperimentBackend(InMemoryEventBus(), capture_validation=True)
        return await asyncio.wait_for(backend.execute(original, context), timeout=60)

    output = asyncio.run(train())
    variant['content'] = output.model_dump(mode='json')
    variant['files'] = [file_record(path) for path in recorder_files(
        output.group_results, ('validation_pred.pkl', 'validation_label.pkl'),
    )]
    return variant


def test_six_registered_checks_produce_aggregateable_reports(tmp_path, monkeypatch):
    extra = dict(factor_id='roc8', factor_name='ROC8', description='八日变化', hypothesis='验证量价关系',
                 required_fields=['$close'], qlib_expression='$close/Ref($close,8)-1',
                 implementation_type='QLIB_EXPRESSION', lookback_window=8)
    trained, evaluated = trained_sources(tmp_path, monkeypatch, settings={'linear_estimator': 'ridge', 'linear_alpha': .2},
                                         extra_factor=extra)
    first, last = [parameter_variant(trained, value) for value in (.02, 2.)]
    drafts = {}

    async def agent(runtime, session_id, turn, key):
        return AgentReply('请审批', drafts.pop(turn['message']) if turn['source'] == 'user' else None)

    with TestClient(app) as client:
        runtime = research_runtimes[None]
        runtime.agent = agent
        session_id = client.post('/api/research/sessions', json={'title': '独立实验检验'}).raise_for_status().json()['id']
        base = f'/api/research/sessions/{session_id}'
        state = lambda: client.get(base).raise_for_status().json()
        catalog = {row['id']: row for row in client.get('/api/research/sessions/stage-catalog').raise_for_status().json()}
        for method in METHODS:
            key = f'stage.{method}'
            assert catalog[key]['artifact_type'] == 'StageReport' and not catalog[key]['requires_model']
            assert catalog[key]['skill'] == STAGE_SKILLS[key]
        sources = [first, trained, last]
        with runtime.store.transaction(session_id) as records:
            for source in [*sources, evaluated]:
                source['session_id'] = session_id
                records.put('artifact', source)
                records.put('node', {'id': source['node_id'], 'status': 'completed',
                                     'capability_id': 'stage.' + source['node_stage'],
                                     'output_artifact_ids': [source['id']]})
        session = state()['session']
        sensitivity = runtime.registry.get('stage.parameter_sensitivity')
        options = {'parameter': 'linear_alpha', 'reference_experiment_id': trained['id']}
        wrong = deepcopy(last)
        for target in (wrong['content']['training_metadata']['settings'],
                       wrong['metadata']['stage_input']['preparation']['settings']):
            target['linear_fit_intercept'] = True
        with pytest.raises(ResearchError, match='仅改变所选参数'):
            sensitivity.preconditions(Action(session, [first, trained, wrong], [], None), sensitivity.input_schema(**options))
        with pytest.raises(ResearchError, match='3–6'):
            sensitivity.preconditions(Action(session, [first, trained], [], None), sensitivity.input_schema(**options))
        with pytest.raises(ValidationError):
            sensitivity.input_schema(split='test', **options)
        ablation = runtime.registry.get('stage.ablation')
        with pytest.raises(ResearchError, match='唯一的新增因子'):
            ablation.preconditions(Action(session, [trained], [], None), ablation.input_schema(factor_id='unknown'))
        risk = runtime.registry.get('stage.risk_exposure')
        with pytest.raises(ResearchError, match=r'\$industry_code.*\$total_mv'):
            risk.preconditions(Action(session, [trained], [], None), risk.input_schema(risk='industry_and_size'))

        def execute(method, inputs, params=None):
            marker = str(uuid4())
            drafts[marker] = propose(f'stage.{method}', inputs, params)
            wait_until(state, lambda snapshot: not snapshot['session']['active_turn'], seconds=25)
            client.post(base + '/messages', json={'message': marker, 'request_id': marker}).raise_for_status()
            pending = lambda: [item for item in state()['proposals'] if item['status'] == 'pending']
            proposal, = wait_until(pending, bool, seconds=25)
            assert not any(run['proposal_id'] == proposal['id'] for run in state()['executions'])
            signature = {key: proposal[key] for key in ('version', 'digest')}
            run = client.post(f"{base}/proposals/{proposal['id']}/approve", json=signature).raise_for_status().json()
            terminal = wait_until(lambda: client.get(f"{base}/executions/{run['id']}").raise_for_status().json(),
                                  lambda row: row['status'] not in ('queued', 'running'), seconds=90)
            assert terminal['status'] == 'completed', terminal
            artifact, = [item for item in state()['artifacts'] if item.get('execution_id') == run['id']]
            assert artifact['metadata']['stage_input'] == proposal['preflight']['stage_input']
            return artifact

        result = [
            execute('parameter_sensitivity', [source['id'] for source in sources], options),
            execute('marginal_contribution', [trained['id'], evaluated['id']], {'split': 'test'}),
            execute('ablation', [trained['id']], {'factor_id': extra['factor_id']}),
            execute('robustness', [trained['id']], {'min_valid_days': 5}),
            execute('statistical_significance', [trained['id']]),
            execute('risk_exposure', [trained['id']]),
        ]
        reports = [item['content'] for item in result]
        assert [report['method_id'] for report in reports] == METHODS
        assert all(item['status'] == 'complete' for item in reports)
        assert reports[1]['sample_purpose'] == 'assessment_only'
        assert reports[0]['comparisons'][1]['gap_vs_reference'] == 0
        assert reports[2]['sample_purpose'] == 'iteration'
        paths = recorder_files(reports[2]['recorders'], ('dataset_config.pkl',))
        configs = []
        for path in paths:
            with path.open('rb') as stream:
                configs.append(pickle.load(stream))
        assert configs[0]['feature_names'] == ['BASE_1', 'NEW_1']
        assert configs[1]['feature_names'] == ['BASE_1', 'NEW_1', 'NEW_2']
        assert configs[0]['segments'] == configs[1]['segments']
        assert reports[2]['signal_window']['end'] == configs[0]['segments']['test'][1]
        for window in reports[3]['windows']:
            assert window['signal_window']['end'] < window['window']['end']
        assert reports[4]['p_value'] is not None and len(reports[4]['daily_rank_ic']) >= 30
        assert reports[5]['exposures'][0]['control_mean_abs'] is not None
        refs = [evaluated['id'], *(item['id'] for item in result)]
        aggregated = execute('report', refs)
        assert [section['artifact_id'] for section in aggregated['content']['sections']] == refs
        assert [section['observations'] for section in aggregated['content']['sections'][1:]] == reports
