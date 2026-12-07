"""Offline replay of frozen native receipts and recovery with fixed responses."""
import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from app.cli.result import Results
from app.cli.runner import HeadlessResearchRunner
from app.integrations.qlib.expressions import InvalidNumericExpression, UnsafeExpression, validate_expression
from app.integrations.qlib.factor_values import InvalidFactorValues, value_relation
from app.integrations.qlib.processors import CandidateNumericValidity
from app.research_v2 import capabilities, runtime as runtime_module
from app.research_v2.agent import AgentReply, finalize_stage_decision
from app.research_v2.capabilities import Action
from app.research_v2.contracts import ResearchError, StageDecision
from app.research_v2.seed_lineage import export_lineage, record_hypothesis_lineage
from app.research_v2.stages import factor_diagnostics as diagnostics, factor_diagnostic_worker
from app.research_v2.stages.experiment_check_worker import analyze_check
from app.research_v2.store import SessionStore
from test_headless_cli import FACTOR, draft, fixture_agent, fixture_config, fixture_registry, manifest


ROOT = Path(__file__).resolve().parents[2]
BATCH = 'formal-discovery-flash-seed42-01'
LABEL_FAILURES = ('F001', 'F002', 'F007', 'F008', 'F013', 'F019', 'F020', 'F022', 'F024')
STOCK = ROOT / '.runtime/rd-agent-final-alignment/research-stock'


def original_run(task):
    batch = BATCH if task < 'F024' else BATCH + '-recovery-01'
    path = ROOT / 'runs/factor_research_v2' / batch / 'methods/autoquant' / task / 'seed-42/research'
    if not (path / 'events.jsonl').is_file():
        pytest.skip('Frozen formal native artifacts are not mounted')
    return path


def load(path):
    return json.loads(path.read_text(encoding='utf-8'))


@pytest.mark.parametrize('task', (*LABEL_FAILURES, 'F009', 'F016'))
def test_native_validation_replay(task, monkeypatch):
    import qlib.workflow

    path = original_run(task)
    if not STOCK.is_dir():
        pytest.skip('Frozen formal market data is not mounted')
    trained, = load(path / 'iterations/001/001/experiment.json')
    config = load(path / 'config.yaml')
    events = [json.loads(line) for line in (path / 'events.jsonl').read_text(encoding='utf-8').splitlines()]
    assert any(e['payload'].get('name') == 'finalize_stage_decision'
               and (e['payload'].get('error') or {}).get('code') == 'DATA_LEAKAGE_RISK' for e in events)
    if task in LABEL_FAILURES:
        assert events[-1]['payload']['error']['reason'] == 'DATA_LEAKAGE_RISK'
    artifacts = path / 'outputs'
    monkeypatch.setattr(capabilities, 'STOCK_DATA_ROOT', STOCK)
    monkeypatch.setattr(capabilities, 'MLRUNS_ROOT', artifacts / 'mlruns')
    monkeypatch.setattr(runtime_module, 'ARTIFACT_ROOT', artifacts)
    monkeypatch.setattr(diagnostics, 'ARTIFACT_ROOT', artifacts)
    monkeypatch.setenv('AUTOQUANT_HEADLESS_PROTOCOL', json.dumps(config['worker']))
    recorder = SimpleNamespace(get_recorder=lambda *, experiment_id, recorder_id: SimpleNamespace(
        load_object=lambda name: pd.read_pickle(artifacts / 'mlruns' / experiment_id / recorder_id / 'artifacts' / name),
    ))
    monkeypatch.setattr(qlib.workflow, 'R', recorder)
    options = diagnostics.DiagnosticOptions()
    action = Action({'market': 'stock', 'id': trained['session_id']}, [trained], [], None)
    scope = diagnostics.diagnostic_preflight(action, options)
    _, dates = capabilities.dataset('stock', 'csi300')
    assert str(scope.recorder_window.end) == '2016-12-31'
    assert str(scope.signal_window.end) == '2016-12-28' and scope.expected_signal_days == 486
    with pytest.raises(ResearchError, match='标签边界') as legacy:
        diagnostics.diagnostic_windows(scope.window, dates, 1, options.min_valid_days,
                                       trained['content']['training_metadata']['segments'], 'valid', native=False)
    assert legacy.value.code == 'DATA_LEAKAGE_RISK'
    runtime_module.verify_files([trained])
    report = analyze_check('marginal_contribution', scope.model_dump(mode='json'))
    assert report['status'] == 'complete'
    assert report['comparison']['coverage']['valid_days'] == 486
    assert report['comparison']['coverage']['observed']['end'] == '2016-12-28'


def test_division_validation_and_frozen_lookahead_guard():
    f006, = load(original_run('F006') / 'iterations/001/001/candidates.json')
    with pytest.raises(InvalidNumericExpression, match='常量分母为零'):
        validate_expression(f006['qlib_expression'])
    for expression in ('Div($close, 1-1)', '$close / (2 - 2)', '$close + Log(-1)', '$close + 10000**10000'):
        with pytest.raises(InvalidNumericExpression):
            validate_expression(expression)
    validate_expression('If(Gt($volume,0), $close/$volume, 0)')
    events = (original_run('F029') / 'events.jsonl').read_text(encoding='utf-8')
    assert '不允许引用未来数据' in events
    with pytest.raises(UnsafeExpression, match='不允许引用未来数据'):
        validate_expression('(Ref($close,-1)/$close-1)*Mean($volume,5)/Mean($volume,60)')


def test_data_dependent_nonfinite_values_remain_missing():
    index = pd.MultiIndex.from_product([pd.to_datetime(['2020-01-02', '2020-01-03']), ['SH1']],
                                       names=['datetime', 'instrument'])
    frame = pd.DataFrame({('feature', 'NEW_1'): [2.0, np.inf], ('label', 'LABEL0'): [0.1, 0.2]}, index=index)
    processor = CandidateNumericValidity(['NEW_1'], '2020-01-02', '2020-01-03')
    out = processor(frame)
    assert out[('feature', 'NEW_1')].iloc[0] == 2
    assert pd.isna(out[('feature', 'NEW_1')].iloc[1]) and np.isinf(frame[('feature', 'NEW_1')].iloc[1])
    frame[('feature', 'NEW_1')] = [np.nan, -np.inf]
    with pytest.raises(InvalidFactorValues, match='NEW_1'):
        processor(frame)


def test_scope_distinguishes_short_data_from_wrong_segments_and_alien_rows(monkeypatch):
    dates = list(pd.bdate_range('2020-01-01', periods=20).date)
    window = diagnostics.DateRange(start=dates[2], end=dates[13])
    segment = {'valid': [str(window.start), str(window.end)]}
    signal, count = diagnostics.diagnostic_windows(window, dates, 5, 5, segment, 'valid', native=True)
    assert count == 6 and signal.end == dates[7]
    for days, segments, error in ((dates[:12], segment, 'INSUFFICIENT_COVERAGE'),
                                   (dates, {'valid': [str(window.start), str(dates[14])]}, 'DATA_LEAKAGE_RISK')):
        with pytest.raises(ResearchError) as failure:
            diagnostics.diagnostic_windows(window, days, 5, 5, segments, 'valid', native=True)
        assert failure.value.code == error
    inp = SimpleNamespace(recorders=[], validation_records=True, recorder_window=window,
                          signal_window=signal, label_fingerprint=None)
    index = pd.MultiIndex.from_product([pd.to_datetime([dates[7], dates[13]]), ['SH1']], names=['datetime', 'instrument'])
    predictions = pd.DataFrame({'label': [0.1, 0.2]}, index=index)
    monkeypatch.setattr(factor_diagnostic_worker, 'load_predictions', lambda *args, **kwargs: predictions)
    assert len(factor_diagnostic_worker.read_scores(inp, dates)) == 1
    predictions.index = pd.MultiIndex.from_product([pd.to_datetime([dates[7], dates[14]]), ['SH1']], names=index.names)
    with pytest.raises(ResearchError, match='冻结窗口以外'):
        factor_diagnostic_worker.read_scores(inp, dates)


@pytest.mark.parametrize('task,reference', [('F023', 'CORD10'), ('F024', 'CORD5'), ('F025', None), ('F026', None)])
def test_acceptance_identifies_exact_expression_duplicates(task, reference):
    path = original_run(task)
    candidates = load(path / 'iterations/001/001/candidates.json')
    baseline = load(path / 'initial_factors.json')
    config = fixture_config(SimpleNamespace(entries={}))
    groups = [{'group': group, 'metrics': {'rank_ic': score}}
              for group, score in [('control', 0.01), ('experiment', 0.03)]]
    evaluation = {'id': 'evaluation', 'evidence_ids': [], 'session_id': 'study', 'metadata': {},
                  'content': {'metadata': {}, 'groups': groups}}
    result = Results(config, None).score(evaluation, {'id': 'experiment', 'content': {}}, baseline, candidates, '', True)
    assert result['decision'] == ('REJECTED' if reference else 'ACCEPTED')
    if reference:
        assert result['candidate_relations'][0]['reference_id'].endswith(':' + reference)


def test_exact_values_scale_and_high_correlation_are_distinct():
    baseline = pd.Series([1., 3., np.nan, 40., 60.])
    assert value_relation(baseline.copy(), baseline) == {'kind': 'exact_values'}
    assert value_relation(baseline * -2, baseline) == {'kind': 'linear_scale', 'scale': -2.0}
    assert value_relation(baseline + pd.Series([0., 1e-5, 0., 0., 0.]), baseline) is None
    assert value_relation(baseline.fillna(0), baseline) is None


def test_headless_original_request_is_bound_in_the_approved_payload(tmp_path, monkeypatch):
    registry = fixture_registry(tmp_path, monkeypatch, gain=0)
    run = tmp_path / 'run'
    run.mkdir()
    runner = HeadlessResearchRunner(run, fixture_config(registry), manifest(), agent=fixture_agent, registry=registry)
    session = runner.store.create('Fixed', 'stock', brief='Frozen original source')
    proposal = draft('stage.hypothesis')
    proposal.parameters = {'research_request': 'Model interpretation and proposed formula'}
    approved = runner.runtime.preview(session['id'], proposal)['preflight']['stage_input']
    assert approved['research_request'] == 'Frozen original source'
    assert approved['context']['proposed_interpretation'] == 'Model interpretation and proposed formula'


@pytest.mark.asyncio
@pytest.mark.parametrize('mode', ['preflight', 'unavailable', 'normal_stop', 'core_integrity'])
async def test_headless_recovery_retains_committed_experiment(tmp_path, monkeypatch, mode):
    from dataclasses import replace
    from app.research_v2.capabilities import Result
    from app.research_v2.contracts import EmptyInput

    registry = fixture_registry(tmp_path, monkeypatch, gain=0.03)
    stage = 'stage.marginal_contribution'
    capability = registry.entries[stage]
    hypothesis = registry.entries['stage.hypothesis']

    async def seed_hypothesis(action, params):
        out = await hypothesis.executor(action, params)
        out.content.factor_specifications[0].submission_role = 'original_seed'
        return out

    def preflight(action, params):
        action.metadata.update(iteration=1, stage_input={}, stage_lineage={'experiment': action.artifacts[0]['id']})

    async def execute(action, params):
        code = 'INCOMPATIBLE_DATASET' if mode == 'core_integrity' else 'INSUFFICIENT_COVERAGE'
        return Result(EmptyInput(), evidence={}, error=ResearchError(code, 'fixed test failure'))

    registry.entries[stage] = replace(capability, preconditions=preflight, executor=execute, output_schema=EmptyInput)
    registry.entries['stage.hypothesis'] = replace(hypothesis, executor=seed_hypothesis)

    async def agent(runtime, session_id, turn, key):
        state = runtime.store.snapshot(session_id)
        trained = [a for a in state['artifacts'] if a['type'] == 'StageExperiment']
        if trained and any(a['type'] == 'StageEvaluation' for a in state['artifacts']):
            if mode == 'preflight' and stage not in turn['message']:
                raise ResearchError('DIAGNOSTIC_PREFLIGHT_FAILED', 'bad diagnostic parameters', retryable=True,
                                    reason='INVALID_PARAMETERS', capability_id=stage)
            if mode in ('unavailable', 'core_integrity') and not any(a['capability_id'] == stage for a in state['nodes']):
                return AgentReply('Try the approved diagnostic', draft(stage, [trained[0]['id']]))
        return await fixture_agent(runtime, session_id, turn, key)

    run = tmp_path / 'run'
    run.mkdir()
    frozen = fixture_config(registry, guided_task={'task_id': 'F001', 'reference': 'fixed-fixture'})
    runner = HeadlessResearchRunner(run, frozen, manifest(), server_key='offline-fixture', agent=agent, registry=registry)
    result = await runner.execute()
    assert result.status == ('ERROR' if mode == 'core_integrity' else 'COMPLETED')
    assert result.factor_decision == 'ACCEPTED' and result.selected_experiment_id
    events = [json.loads(line) for line in (run / 'events.jsonl').read_text(encoding='utf-8').splitlines()]
    assert sum(e['type'] == 'research.recovery_requested' for e in events) == (mode in ('preflight', 'unavailable'))
    ledger = load(run / 'factor_lineage.json')
    assert ledger['studies'][0]['first_seed_implementation']['factor_id'] == FACTOR['factor_id']
    assert ledger['final_selected_library']['candidate_lineage'][FACTOR['factor_id']]['seed_version'] == 1
    if mode in ('unavailable', 'core_integrity'):
        snapshot = runner.store.snapshot(result.session_id)
        assert any(a['type'] == 'StageReport' and a['quality'] == 'failed' for a in snapshot['artifacts'])


@pytest.mark.asyncio
async def test_director_keeps_optional_failure_when_fallback_misroutes(tmp_path, monkeypatch):
    registry = fixture_registry(tmp_path, monkeypatch, gain=0)
    run = tmp_path / 'run'
    run.mkdir()
    runner = HeadlessResearchRunner(run, fixture_config(registry), manifest(), agent=fixture_agent, registry=registry)
    session = runner.store.create('Fixed', 'stock')
    actions = iter((
        (draft('stage.marginal_contribution'), ResearchError('INSUFFICIENT_COVERAGE', 'no validation data')),
        (draft('stage.experiment'), ResearchError('INVALID_PARAMETERS', 'diagnostic parameters on experiment')),
    ))

    async def ainvoke(_):
        action, error = next(actions)
        monkeypatch.setattr(runner.runtime, 'preview', lambda *_: (_ for _ in ()).throw(error))
        return StageDecision(message='fixed response', action=action.model_dump(exclude={'skill'}))

    model = SimpleNamespace(with_structured_output=lambda *args, **kwargs: SimpleNamespace(ainvoke=ainvoke))
    with pytest.raises(ResearchError) as failure:
        await finalize_stage_decision(runner.runtime, session['id'], {'id': 'turn', 'message': 'fixed'}, model, AgentReply(''))
    assert failure.value.code == 'DIAGNOSTIC_PREFLIGHT_FAILED'
    assert failure.value.capability_id == 'stage.marginal_contribution'


@pytest.mark.asyncio
async def test_numeric_failure_can_prepare_a_new_revision(tmp_path, monkeypatch):
    from dataclasses import replace

    registry = fixture_registry(tmp_path, monkeypatch, gain=0.03)
    hypothesis, experiment = (registry.entries[f'stage.{key}'] for key in ('hypothesis', 'experiment'))
    attempts = 0

    async def generate(action, params):
        result = await hypothesis.executor(action, params)
        revised = bool(action.metadata['stage_lineage'].get('revised_hypothesis'))
        factor = result.content.factor_specifications[0]
        factor.submission_role = 'seed_revision' if revised else 'original_seed'
        if revised:
            factor.qlib_expression = 'Mean($close,3)'
            result.content.formulas[0].expression = factor.qlib_expression
        return result

    async def fit(action, params):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise ResearchError('INVALID_FACTOR_VALUES', '训练窗内候选因子无有限值：NEW_1')
        return await experiment.executor(action, params)

    registry.entries['stage.hypothesis'] = replace(hypothesis, executor=generate)
    registry.entries['stage.experiment'] = replace(experiment, executor=fit)

    async def agent(runtime, session_id, turn, key):
        if '候选数值无效' in turn['message']:
            proposal = draft('stage.hypothesis')
            proposal.parameters = {'revision_feedback': 'Use an executable numeric definition'}
            return AgentReply('Submit the correction', proposal)
        state = runtime.store.snapshot(session_id)
        revised = next((a for a in state['artifacts'] if a['type'] == 'StageHypothesis'
                        and a['metadata']['stage_lineage'].get('revised_hypothesis')), None)
        if revised and not any(a['type'] == 'StagePreparation' and revised['id'] in a['input_artifact_ids']
                               for a in state['artifacts']):
            return AgentReply('Prepare the revised candidate', draft('stage.preparation', [revised['id']]))
        return await fixture_agent(runtime, session_id, turn, key)

    run = tmp_path / 'run'
    run.mkdir()
    frozen = fixture_config(registry, guided_task={'task_id': 'F001', 'reference': 'fixed-fixture'})
    runner = HeadlessResearchRunner(run, frozen, manifest(), server_key='offline-fixture', agent=agent, registry=registry)
    result = await runner.execute()
    assert result.status == 'COMPLETED' and attempts == 2
    study, = load(run / 'factor_lineage.json')['studies']
    assert study['first_seed_implementation']['seed_version'] == 1
    assert study['seed_revisions'][0]['seed_version'] == 2
    assert result.accepted_factors[0]['qlib_expression'] == 'Mean($close,3)'


def test_seed_ledger_keeps_first_explicit_implementation_and_versions(tmp_path):
    store = SessionStore(tmp_path / 'sessions.db')
    session = store.create('Fixed', 'stock')
    with store.transaction(session['id']) as records:
        records.put('seed_specification', {'id': session['id'], 'task_id': 'F001', 'original_request': 'Frozen source'})
        for iteration, factors in enumerate((
            [dict(FACTOR, factor_name='Original Seed'), dict(FACTOR, factor_id='source', submission_role='original_seed')],
            [dict(FACTOR, factor_id='revision', qlib_expression='$close', submission_role='seed_revision'),
             dict(FACTOR, factor_id='new', submission_role='derived_candidate')],
        ), 1):
            artifact = {'id': f'hypothesis-{iteration}', 'content': {'factor_specifications': factors},
                        'metadata': {'iteration': iteration}}
            record_hypothesis_lineage(records, artifact)
    best = {'session_id': session['id'], 'experiment_id': 'experiment', 'evaluation_id': 'evaluation',
            'factor_lineage': artifact['metadata']['factor_lineage']}
    ledger = export_lineage(store, [session], best, [FACTOR])
    study, = ledger['studies']
    assert study['first_seed_implementation']['factor_id'] == 'source'
    assert study['seed_revisions'][0]['seed_version'] == 2
    assert study['derived_candidates'][0]['factor_id'] == 'new'
    assert study['unclassified_candidates'][0]['specification']['factor_name'] == 'Original Seed'
    assert study['unclassified_candidates'][0]['role'] == 'unclassified'
    assert ledger['final_selected_library']['candidate_lineage']['revision']['seed_version'] == 2
