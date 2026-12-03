import asyncio
import json
import os
import subprocess
import sys
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.cli.config import BACKEND, PROFILE_FILE, read_yaml
from app.cli.metrics import RD_KEYS, normalize, read_rd_metrics
from app.cli.policy import HeadlessApprovalPolicy, RunLibrary
from app.cli.runner import HeadlessResearchRunner
from app.modules.evaluation.contracts import EvaluationOutput
from app.modules.experiment.contracts import ExperimentOutput
from app.modules.hypothesis.contracts import HypothesisOutput
from app.modules.preparation.contracts import PreparationOutput, PreparationSettings
from app.research_v2.agent import AgentReply, STAGE_SKILLS
from app.research_v2.capabilities import Result
from app.research_v2.conclusion_inputs import freeze_conclusion_inputs
from app.research_v2.contracts import ProposalDraft, ResearchConclusion, ResearchError
from app.research_v2.runtime import checksum
from app.research_v2.stages import registered_stage_registry
from app.services.factor_library import builtins

FACTOR = {
    'factor_name': 'Trailing two-day return', 'factor_id': 'factor-fixture', 'description': 'Fixture',
    'hypothesis': 'Fixture', 'lookback_window': 2, 'required_fields': ['$close'],
    'qlib_expression': '$close/Ref($close,2)-1', 'implementation_type': 'QLIB_EXPRESSION',
}


def fixture_config(registry, **changes):
    settings = PreparationSettings(label_horizon_days=1)
    return {
        'command': 'research', 'hypotheses': ['Study the fixture'], 'max_iterations': 2, 'budget_hours': 0.1,
        'settings': settings.model_dump(mode='json'), 'initial_factors': builtins()[:2], 'factor_policy': 'fixed_baseline',
        'allowed_fields': ['open', 'close', 'high', 'low'], 'allowed_stages': list(registry.entries),
        'acceptance': {'metric': 'Rank IC', 'min_delta': 0.001, 'minimum': 0}, 'profile': None,
        'protocol': 'research', 'protocol_version': 'fixture', **changes,
    }


def manifest():
    return {'run_id': str(uuid4()), 'budget_started_at': datetime.now(timezone.utc).isoformat()}


def draft(name, inputs=(), **changes):
    return ProposalDraft(capability_id=name, skill=STAGE_SKILLS[name], title='Fixture stage',
                         research_question='Study the fixture', rationale='Controlled fixture',
                         success_criteria=['Observed metrics'], failure_criteria=['Missing metrics'],
                         parameters={}, input_artifact_ids=list(inputs), **changes)


def fixture_registry(tmp_path, monkeypatch, *, gain):
    import importlib

    root = tmp_path / 'dataset'
    calendar = root / 'qlib_cn/calendars'
    calendar.mkdir(parents=True)
    (calendar / 'day.txt').write_text('2017-09-25\n2019-04-26\n', encoding='utf-8')
    monkeypatch.setattr(importlib.import_module('app.research_v2.stages.preparation.stage'), 'STOCK_DATA_ROOT', root)
    registry = registered_stage_registry()
    ref = {'uri': 'mock://fixture', 'kind': 'fixture'}
    group_ids = [{'group': group, 'recorder_id': 'fixture-' + group, 'experiment_id': 'fixture'}
                 for group in ('control', 'experiment')]

    async def hypothesis(action, params):
        return Result(HypothesisOutput(
            hypothesis_id='mock-hypothesis', hypothesis_description='Testable mock hypothesis',
            required_variables=['$close'], expected_effect='Fixture effect', assumptions=[], rationale='Fixture only', formulas=[{
                'variables': {}, 'expression': FACTOR['qlib_expression'], 'explanation': 'Fixture formula',
                'factor_id': FACTOR['factor_id']}],
            factor_specifications=[FACTOR],
        ))

    async def prepare(action, params):
        return Result(PreparationOutput(factor_names=[FACTOR['factor_name']], required_data=[], notes=[],
                                        status='READY', model_status='READY', data_status='READY',
                                        settings=action.metadata['stage_input']['settings']))

    async def experiment(action, params):
        for group in group_ids:
            action.events.emit(action.context.run_id, 'MODEL_FIT_STARTED', 'Fixture fit', payload={'group': group['group']})
        return Result(ExperimentOutput(
            **{key: ref for key in ['experiment_ref', 'recorder_ref', 'model_artifact', 'dataset_config_artifact',
                                    'prediction_artifact', 'label_artifact']}, execution_status='COMPLETED',
            group_results=group_ids, training_metadata={'settings': action.metadata['stage_input']['preparation']['settings']},
        ))

    async def evaluation(action, params):
        return Result(EvaluationOutput(
            signal_analysis_results={}, portfolio_analysis_results={}, benchmark_comparison={}, evaluation_artifacts=[],
            metadata={}, warnings=[], evaluation_status='COMPLETED',
            groups=[{**group, 'metrics': {'rank_ic': 0.02 + (gain if group['group'] == 'experiment' else 0)}}
                    for group in group_ids],
        ))

    for name, fn in [('hypothesis', hypothesis), ('preparation', prepare), ('experiment', experiment), ('evaluation', evaluation)]:
        key = f'stage.{name}'
        registry.entries[key] = replace(registry.entries[key], executor=fn)
    return registry


async def fixture_agent(runtime, session_id, turn, key):
    with runtime.store.transaction(session_id, write=False) as records:
        kinds = {row['type']: row for row in records.items('artifact')}
        for current, previous in [('hypothesis', None), ('preparation', 'StageHypothesis'),
                                  ('experiment', 'StagePreparation'), ('evaluation', 'StageExperiment')]:
            if 'Stage' + current.capitalize() not in kinds:
                return AgentReply('Fixture proposal', draft(f'stage.{current}', [kinds[previous]['id']] if previous else []))
        conclusion = ResearchConclusion(outcome='inconclusive', answer='Offline fixture reached completion.',
                                        stop_reason='No live inference.', evidence_refs=[], limitations=[])
        return AgentReply(conclusion.answer, conclusion=conclusion, conclusion_audit={
            'evidence_sha256': checksum(freeze_conclusion_inputs(records)),
            'submission_sha256': checksum(conclusion.model_dump(mode='json')),
        })


@pytest.mark.asyncio
@pytest.mark.parametrize('gain,factor_decision', [(0.03, 'ACCEPTED'), (0, 'REJECTED')])
async def test_mock_lifecycle_reports_actual_stages_and_keeps_runs_isolated(tmp_path, monkeypatch, capsys, gain, factor_decision):
    registry = fixture_registry(tmp_path, monkeypatch, gain=gain)
    run = tmp_path / 'run'
    run.mkdir()
    frozen = fixture_config(registry, factor_policy='cumulative')
    runner = HeadlessResearchRunner(run, frozen, manifest(), server_key='fixture-token',
                                    agent=fixture_agent, registry=registry)
    result = await runner.execute()
    assert result.status == 'COMPLETED', result
    assert result.factor_decision == factor_decision
    assert bool(result.selected_experiment_id) == (factor_decision == 'ACCEPTED')
    summary = json.loads((run / 'summary.json').read_text(encoding='utf-8'))
    assert summary['budget']['completed_experiments'] == 1
    assert summary['budget']['model_training_attempts'] == 2
    assert summary['budget']['input_tokens']['total'] is None
    assert summary['budget']['factor_candidates'] == 1
    assert 'fixture-token' not in '\n'.join(p.read_text(encoding='utf-8') for p in run.glob('*.json'))
    assert (run / 'iterations/001/001/experiment.json').is_file()
    assert (run / 'research.sqlite3').is_file() and (run / 'report.md').is_file()
    assert len(runner.library.list('stock')) == len(frozen['initial_factors']) + int(factor_decision == 'ACCEPTED')
    other = RunLibrary(tmp_path / 'other/factor_library.sqlite3', frozen['initial_factors'])
    assert other.list('stock') == frozen['initial_factors']
    assert {p['status'] for p in runner.store.snapshot(result.session_id)['proposals']} == {'approved'}
    output = capsys.readouterr().out
    assert all(stage.upper() in output for stage in ('hypothesis', 'preparation', 'experiment', 'evaluation'))
    assert 'REFLECTION' not in output and str(result.session_id) not in output


@pytest.mark.asyncio
async def test_guided_research_delivers_public_task_to_the_real_director_runtime(tmp_path, monkeypatch):
    guided = {'task_id': 'D001', 'input': '用成交量加权计算过去20日收益率。',
              'allowed_fields': ['close', 'volume']}
    scopes = []
    registry = fixture_registry(tmp_path, monkeypatch, gain=0.03)

    async def agent(runtime, session_id, turn, key):
        snapshot = runtime.store.snapshot(session_id)
        scopes.append(snapshot['session']['brief'])
        return await fixture_agent(runtime, session_id, turn, key)

    run = tmp_path / 'run'
    run.mkdir()
    config = fixture_config(registry, guided_task=guided, hypotheses=[guided['input']], factor_policy='cumulative',
                            allowed_fields=guided['allowed_fields'], research_preferences='完成此固定任务。')
    runner = HeadlessResearchRunner(run, config, manifest(), server_key='fixture-token', agent=agent, registry=registry)
    result = await runner.execute()
    assert result.status == 'COMPLETED' and result.factor_decision == 'ACCEPTED'
    assert scopes and set(scopes) == {guided['input']}
    assert (run / 'rejected_factors.json').is_file()
    assert set(registry.entries) >= {'stage.report', 'stage.walk_forward', 'stage.reflection'}


@pytest.mark.asyncio
@pytest.mark.parametrize('mode,expected', [('clarification', 'BLOCKED'), ('duplicate', 'BLOCKED'),
                                           ('technical', 'ERROR'), ('budget', 'BUDGET_EXHAUSTED')])
async def test_runner_bounded_interruptions(tmp_path, monkeypatch, mode, expected):
    registry = fixture_registry(tmp_path, monkeypatch, gain=0)
    run = tmp_path / 'run'
    run.mkdir()

    async def agent(runtime, session_id, turn, key):
        if mode == 'technical':
            raise ResearchError('FIXTURE_ERROR', 'Mock technical issue')
        if mode == 'budget':
            await asyncio.sleep(10)
        offer = draft('stage.hypothesis', **({'confirmation_reason': 'Ask for additional access'} if mode == 'clarification' else {}))
        return AgentReply('Fixture', offer)

    # The default initial-hypothesis Stage forbids a second hypothesis anyway.
    # Disable that safeguard in the fixture to exercise the headless duplicate check directly.
    if mode == 'duplicate':
        item = registry.get('stage.hypothesis')
        registry.entries[item.capability_id] = replace(item, approval_check=None)
    frozen = fixture_config(registry, budget_hours=0.0002 if mode == 'budget' else 0.1)
    runner = HeadlessResearchRunner(run, frozen, manifest(), server_key='fixture-token', agent=agent, registry=registry)
    result = await runner.execute()
    assert result.status == expected, result
    assert result.factor_decision == 'UNDETERMINED'
    assert not runner.runtime.turns and not runner.runtime.jobs
    with runner.store.transaction(result.session_id, write=False) as records:
        approvals = records.items('approval')
    if mode == 'clarification':
        assert approvals and all(item['decision'] == 'rejected' for item in approvals)
    if mode == 'duplicate':
        assert [item['decision'] for item in approvals] == ['approved', 'rejected', 'rejected']
    if mode == 'budget':
        assert result.session_id is not None
        assert runner.store.snapshot(result.session_id)['agent_error']['code'] == 'CANCELED'


@pytest.mark.asyncio
async def test_cancelled_run_writes_summary(tmp_path):
    registry = registered_stage_registry()
    started = asyncio.Event()

    async def agent(*args):
        started.set()
        await asyncio.sleep(30)

    runner = HeadlessResearchRunner(tmp_path, fixture_config(registry), manifest(), agent=agent, registry=registry)
    task = asyncio.create_task(runner.execute())
    await asyncio.wait_for(started.wait(), timeout=5)
    task.cancel()
    result = await task
    assert result.status == 'CANCELLED' and result.factor_decision == 'UNDETERMINED'
    assert json.loads((tmp_path / 'summary.json').read_text(encoding='utf-8'))['status'] == 'CANCELLED'
    assert not runner.runtime.turns and not runner.runtime.jobs


@pytest.mark.asyncio
async def test_autonomous_benchmark_continues_after_accepted_and_rejected_sessions(tmp_path, monkeypatch):
    from time import monotonic

    registry = fixture_registry(tmp_path, monkeypatch, gain=.03)
    output = tmp_path / 'autonomous'
    output.mkdir()
    seen = []
    frozen = fixture_config(registry, autonomous=True, autonomous_goal='Find a factor from the open research brief.',
                            hypotheses=[], command='benchmark', factor_policy='cumulative', candidate_limit=5)

    async def director(runtime, session_id, turn, key):
        if session_id not in seen:
            seen.append(session_id)
            if len(seen) == 3:
                runner.budget.stop_clock = monotonic()
                await asyncio.sleep(5)
        return await fixture_agent(runtime, session_id, turn, key)

    runner = HeadlessResearchRunner(output, frozen, manifest(), server_key='fixture-token', agent=director, registry=registry)
    result = await runner.execute()
    assert result.status == 'BUDGET_EXHAUSTED'
    assert len(seen) == 3
    assert [batch['decision'] for batch in runner.results.batches.values()] == ['ACCEPTED', 'REJECTED']
    history = json.loads((output / 'benchmark_history.json').read_text(encoding='utf-8'))
    assert [task['decisions'][0]['decision'] for task in history] == ['ACCEPTED', 'REJECTED']
    assert runner.store.snapshot(seen[0])['session']['brief'] == frozen['autonomous_goal']
    assert 'Testable mock hypothesis' in runner.store.snapshot(seen[2])['session']['brief']
    assert len(runner.library.list('stock')) == 3
    assert RunLibrary(tmp_path / 'isolated.sqlite3', frozen['initial_factors']).list('stock') == frozen['initial_factors']
    assert not runner.runtime.turns and not runner.runtime.jobs


def test_rd_metrics_match_pinned_feedback_keys_and_native_q_values(tmp_path, monkeypatch):
    import pandas as pd
    from qlib.contrib.evaluate import risk_analysis
    from mlflow.tracking import MlflowClient

    portfolio = risk_analysis(pd.Series([0.01, -0.003, 0.006, -0.002]), freq='day')['risk']
    signals = {'IC': 0.025, 'ICIR': 0.1, 'Rank IC': 0.032, 'Rank ICIR': 0.12}
    native = {**signals, **{'1day.excess_return_with_cost.' + key: value for key, value in portfolio.items()}}
    monkeypatch.setenv('MLFLOW_ALLOW_FILE_STORE', 'true')
    client = MlflowClient(tracking_uri=(tmp_path / 'mlruns').as_uri())
    experiment_id = client.create_experiment('metric-fixture')
    recorder_id = client.create_run(experiment_id).info.run_id
    for key, value in native.items():
        client.log_metric(recorder_id, key, value)
    receipt = read_rd_metrics(tmp_path, {'experiment_id': experiment_id, 'recorder_id': recorder_id},
                              qlib_version='0.9.7', evaluation_window=['2020-01-01', '2020-01-04'])
    important_metrics = ('IC', '1day.excess_return_with_cost.annualized_return',
                         '1day.excess_return_with_cost.max_drawdown')
    pinned_source = pd.Series(client.get_run(recorder_id).data.metrics).loc[list(important_metrics)]
    assert [receipt['raw_metrics'][key] for key in important_metrics] == list(pinned_source)
    assert receipt['values']['ARR'] == pytest.approx(portfolio['annualized_return'])
    assert receipt['values']['CR'] == pytest.approx(portfolio['annualized_return'] / abs(portfolio['max_drawdown']))
    assert receipt['metadata']['annualization_factor'] == 238
    assert normalize({RD_KEYS['ARR']: 0.3, RD_KEYS['MDD']: 0.0}, RD_KEYS)['CR'] is None


def test_frozen_settings_and_alpha20(tmp_path):
    from app.integrations.qlib.expressions import compile_expression
    from app.research_v2.stages.preparation.stage import PreparationOptions

    config = fixture_config(registered_stage_registry())
    lib = RunLibrary(tmp_path / 'factors.sqlite3', config['initial_factors'])
    policy = HeadlessApprovalPolicy(config, lib)
    ctx = SimpleNamespace(artifacts=[], frozen=None)
    approved = policy.preparation_parameters(ctx, PreparationOptions())
    assert approved.settings.baseline_factor_ids == [f['id'] for f in config['initial_factors']]
    with pytest.raises(ResearchError, match='已'):
        policy.preparation_parameters(ctx, PreparationOptions(settings=PreparationSettings(model='MLP')))
    with pytest.raises(ResearchError, match='未授权'):
        policy.check_expression({'qlib_expression': '$volume/$close'})
    profile = read_yaml(PROFILE_FILE)
    assert profile['reference_release'] == 'v0.7.0'
    expressions = profile['alpha20']
    assert len(expressions) == 20 and expressions['RSQR60'] and expressions['CORD5']
    assert set(expressions) != {f['name'] for f in builtins()}
    assert all(compile_expression(value) for value in expressions.values())


def test_cli_launch_requires_no_fastapi_or_frontend(tmp_path):
    code = """import sys
from app.cli.__main__ import main
assert main(['fingerprint','--dataset-root',sys.argv[1],'--market','test250']) == 1
assert 'fastapi' not in sys.modules and 'app.main' not in sys.modules
"""
    run = subprocess.run([sys.executable, '-B', '-c', code, str(tmp_path)], cwd=BACKEND, capture_output=True,
                         env={**os.environ, 'PYTHONUTF8': '1'}, text=True, encoding='utf-8', timeout=45)
    assert run.returncode == 0, run.stderr
    assert 'Execution: ERROR' in run.stderr


def test_sigint_reaps_worker_even_during_spawn():
    code = """
import asyncio, signal, sys
from app.services.worker_job import launch_worker
original = asyncio.create_subprocess_exec
observed = []
async def delayed(*args, **kwargs):
    process = await original(*args, **kwargs)
    observed.append(process)
    asyncio.get_running_loop().call_soon(signal.raise_signal, signal.SIGINT)
    await asyncio.sleep(.05)
    return process
async def main():
    asyncio.create_subprocess_exec = delayed
    await launch_worker(sys.executable, '-c', 'import time; time.sleep(30)')
try:
    asyncio.run(main())
except KeyboardInterrupt:
    assert len(observed) == 1 and observed[0].returncode is not None
else:
    raise AssertionError('Expected SIGINT')
"""
    process = subprocess.run([sys.executable, '-B', '-c', code], cwd=BACKEND, capture_output=True,
                             env={**os.environ, 'AUTOQUANT_HEADLESS': '1', 'QUANT_TRIAL_MODE': '0'},
                             text=True, encoding='utf-8', timeout=15)
    assert process.returncode == 0, process.stderr


def test_holdout_receipt_is_outside_director_tools(tmp_path):
    from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
    from app.research_v2.agent import build_agent
    from app.research_v2.store import SessionStore

    run = tmp_path / 'run'
    run.mkdir()
    secret = 'offline-holdout-result-sentinel'
    (run / 'holdout_summary.json').write_text(json.dumps({'holdout-score': secret}), encoding='utf-8')
    store = SessionStore(run / 'research.sqlite3')
    session = store.create('Development only', 'stock')
    registry = registered_stage_registry()
    graph, _ = build_agent(SimpleNamespace(store=store, registry=registry), session['id'], {'id': 'turn'},
                           FakeMessagesListChatModel(responses=[]))
    tools = graph.nodes['tools'].bound.tools_by_name
    assert secret not in str(tools['get_session_state'].invoke({}))
    denied = tools['read_file'].func('/holdout_summary.json', SimpleNamespace(tool_call_id='fixture'))
    assert denied.status == 'error' and secret not in str(denied.content)
    with pytest.raises(ResearchError):
        tools['get_artifact'].invoke({'artifact_id': 'holdout_summary.json'})
    with pytest.raises(ResearchError):
        tools['get_evidence'].invoke({'evidence_id': 'holdout_summary.json'})


@pytest.mark.parametrize('suffix', ['csv', 'parquet'])
def test_external_features_are_aligned_on_index(tmp_path, suffix):
    import pandas as pd
    from app.integrations.qlib.external_features import joined_loader, load_matrix

    idx = pd.MultiIndex.from_product([pd.date_range('2020-01-01', periods=3), ['SH600001', 'SH600002']],
                                     names=['datetime', 'instrument'])
    features = pd.DataFrame({'external': [6.0, 5.0, 4.0, 3.0, 2.0, 1.0]}, index=idx[::-1])
    path, meta = tmp_path / f'external.{suffix}', tmp_path / 'metadata.json'
    if suffix == 'parquet':
        pytest.importorskip('pyarrow', exc_type=ImportError)
        features.to_parquet(path)
    else:
        features.to_csv(path)
    meta.write_text(json.dumps({'source': 'offline fixture', 'factors': {'external': {}}}), encoding='utf-8')
    frame, _, hashes = load_matrix(path, meta)
    original = pd.DataFrame({('feature', 'BASE_1'): 2.0, ('label', 'LABEL0'): 0.1}, index=idx)
    loader = joined_loader(SimpleNamespace(load=lambda *args: original), frame, ['NEW_1'])
    assert list(loader.load()[('feature', 'NEW_1')]) == [1, 2, 3, 4, 5, 6]
    meta.write_text('{"source":"changed"}', encoding='utf-8')
    with pytest.raises(ValueError, match='发生变化'):
        load_matrix(path, meta, hashes)


def test_rd_alpha20_values_match_qlib_on_offline_market(tmp_path):
    import numpy as np
    import pandas as pd

    dates = pd.bdate_range('2019-01-01', periods=90).strftime('%Y-%m-%d')
    calendar = tmp_path / 'qlib_cn/calendars'
    calendar.mkdir(parents=True)
    (calendar / 'day.txt').write_text('\n'.join(dates) + '\n', encoding='utf-8')
    t = np.arange(len(dates))
    close = 20 + .1 * t + np.sin(t / 4)
    fields = dict(open=close + .2, close=close, high=close + .6, low=close - .4, volume=1e4 + 400*t + 300*np.cos(t))
    for name, values in fields.items():
        target = tmp_path / 'features' / f'{name}.day'
        target.mkdir(parents=True)
        np.r_[0, values].astype('<f4').tofile(target / 'sh600001.bin')
    code = """
from pathlib import Path
import sys
import numpy as np
import qlib
from qlib.contrib.data.loader import Alpha158DL
from qlib.data import D
from app.cli.config import PROFILE_FILE, read_yaml
from app.integrations.qlib.feature_store import feature_provider_config
root = Path(sys.argv[1])
qlib.init(provider_uri=str(root/'qlib_cn'), kernels=1, region='cn',
          feature_provider=feature_provider_config(root/'features'))
expressions = read_yaml(PROFILE_FILE)['alpha20']
native_expressions, names = Alpha158DL.get_feature_config()
native = dict(zip(names, native_expressions))
date_range = ('2019-04-01', '2019-05-01')
reference = D.features(['SH600001'], [native[k] for k in expressions], *date_range)
actual = D.features(['SH600001'], list(expressions.values()), *date_range)
assert np.isfinite(actual.to_numpy()).all()
np.testing.assert_allclose(actual.to_numpy(), reference.to_numpy(), rtol=1e-6, atol=1e-8)
"""
    process = subprocess.run([sys.executable, '-B', '-c', code, str(tmp_path)], cwd=BACKEND,
                             capture_output=True, encoding='utf-8', errors='replace', timeout=60)
    assert process.returncode == 0, process.stderr


@pytest.mark.asyncio
async def test_external_matrix_reaches_real_training_and_portfolio_workers(tmp_path, monkeypatch):
    import numpy as np
    import pandas as pd
    from app.contracts.base import ExecutionContext
    from app.core.events import InMemoryEventBus
    from app.integrations.qlib.evaluation import QlibEvaluationBackend
    from app.integrations.qlib.experiment import QlibExperimentBackend
    from app.integrations.qlib.external_features import load_matrix
    from app.integrations.qlib.run_protocol import PortfolioSettings, RunProtocol
    from app.modules.evaluation.contracts import EvaluationInput
    from app.modules.experiment.contracts import ExperimentInput

    stock, output = tmp_path / 'market', tmp_path / 'outputs'
    calendar = stock / 'qlib_cn/calendars'
    calendar.mkdir(parents=True)
    dates = pd.bdate_range('2020-01-01', periods=72)
    day_strings = [str(day.date()) for day in dates]
    (calendar / 'day.txt').write_text('\n'.join(day_strings) + '\n', encoding='utf-8')
    pool = stock / 'qlib_cn/instruments'
    pool.mkdir()
    symbols = [f'SH60000{i}' for i in range(6)]
    membership = ''.join(f'{code}\t{day_strings[0]}\t{day_strings[-1]}\n' for code in symbols)
    for name in ('all', 'test250'):
        (pool / f'{name}.txt').write_text(membership, encoding='utf-8')
    columns = ['close', 'open', 'high', 'low', 'volume', 'factor', 'change']
    for name in columns:
        (stock / 'features' / f'{name}.day').mkdir(parents=True, exist_ok=True)
    (stock / 'features/catalog.json').write_text(json.dumps([{'name': name} for name in columns]), encoding='utf-8')
    t = np.arange(len(dates))
    for index, code in enumerate([*symbols, 'SH000300']):
        close = 10 + t*.05 + np.sin(t*.17 + index)
        change = np.r_[0, close[1:] / close[:-1] - 1]
        arrays = [close, close*.999, close*1.01, close*.99, np.ones(len(t))*1e7, np.ones(len(t)), change]
        for name, array in zip(columns, arrays):
            np.r_[0, array].astype('<f4').tofile(stock / 'features' / f'{name}.day' / f'{code.lower()}.bin')
    source, info = tmp_path / 'factors.csv', tmp_path / 'factors.json'
    idx = pd.MultiIndex.from_product([dates, symbols], names=['datetime', 'instrument'])
    pd.DataFrame({'external': np.cos(np.arange(len(idx))*.2)}, index=idx).to_csv(source)
    info.write_text('{"source":"offline","factors":{"external":{}}}', encoding='utf-8')
    _, _, checksums = load_matrix(source, info)
    external = {'path': str(source), 'metadata': str(info), 'sha256': checksums}
    monkeypatch.setenv('QUANT_STOCK_DATA_ROOT', str(stock))
    monkeypatch.setenv('QUANT_ARTIFACT_ROOT', str(output))
    worker = RunProtocol(seed=88, portfolio=PortfolioSettings(topk=3, n_drop=1, account=50000,
                                                              open_cost=.002, close_cost=.003))
    monkeypatch.setenv('AUTOQUANT_HEADLESS_PROTOCOL', worker.model_dump_json())
    settings = PreparationSettings(
        model='LinearModel', label_horizon_days=1, baseline_factors=builtins()[:2],
        train_start=day_strings[4], train_end=day_strings[32], valid_start=day_strings[33], valid_end=day_strings[46],
        test_start=day_strings[47], test_end=day_strings[68],
    )
    identifier = str(uuid4())
    context = ExecutionContext(run_id=identifier, iteration_id='iteration-1', correlation_id=identifier)
    preparation = PreparationOutput(status='READY', factor_names=[], required_data=[], notes=[], settings=settings)
    experiment = ExperimentInput(preparation=preparation, factor_specifications=[],
                                 run_id=context.run_id, iteration_id=context.iteration_id)
    events = InMemoryEventBus()
    trained = await asyncio.wait_for(QlibExperimentBackend(events, external_features=external).execute(experiment, context), 70)
    evaluation = await asyncio.wait_for(QlibEvaluationBackend(events, isolate_recorder=True).execute(
        EvaluationInput(experiment=trained), context), 70)
    assert {row['group'] for row in evaluation.groups} == {'control', 'experiment'}
    assert all(row['metrics']['days'] > 10 for row in evaluation.groups)
    strategy = evaluation.metadata['strategy']
    assert strategy['strategy']['kwargs']['topk'] == 3
    assert strategy['backtest']['exchange_kwargs']['close_cost'] == .003
    assert sum(event.event_type == 'MODEL_FIT_STARTED' for event in events.replay(context.run_id)) == 2
    assert read_rd_metrics(output, evaluation.groups[0], qlib_version='0.9.7',
                           evaluation_window=evaluation.groups[0]['evaluation_window'])['values']['ARR'] is not None
