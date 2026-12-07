import asyncio
import json
from dataclasses import replace
from threading import Event
from types import SimpleNamespace
from time import monotonic
from uuid import UUID, uuid5

import pytest

from app.cli.budget_mode import affordable_diagnostics, experiment_key, operation_seconds, original_causality_issue
from app.cli.runner import HeadlessResearchRunner, ResearchBudget
from app.modules.reflection.contracts import ReflectionOutput
from app.modules.hypothesis.seed_arithmetic import check_seed_arithmetic, compile_seed_arithmetic
from app.research_v2.agent import AgentReply, DirectorAction, registered_stages_prompt
from app.research_v2.capabilities import Result
from app.research_v2.contracts import CreateSession, ResearchConclusion
from app.research_v2.mode import ResearchMode

from test_headless_cli import draft, fixture_agent, fixture_config, fixture_registry, manifest
from test_official_qlib import market_fixture


def test_numeric_guards_in_native_qlib(tmp_path):
    import numpy as np
    import qlib
    from qlib.data import D

    from app.integrations.qlib.expressions import compile_expression
    from app.integrations.qlib.guarded_ops import GUARDED_OPERATORS

    (tmp_path / 'calendars').mkdir()
    (tmp_path / 'calendars/day.txt').write_text(
        '2020-01-02\n2020-01-03\n2020-01-06\n2020-01-07\n2020-01-08\n', encoding='utf-8',
    )
    folder = tmp_path / 'features/sh600000'
    folder.mkdir(parents=True)
    np.array([0, 1, 2, np.inf, 4, 8], dtype='<f4').tofile(folder / 'close.day.bin')
    np.array([0, 1, 0, 3, -1, 2], dtype='<f4').tofile(folder / 'volume.day.bin')
    qlib.init(provider_uri=str(tmp_path), region='cn', kernels=1, expression_cache=None, dataset_cache=None,
              custom_ops=list(GUARDED_OPERATORS))
    rules = ['If(IsFinite($close),1,0)', 'FiniteOrZero(PositiveDiv($close,$volume))',
             'FullMean($close,2)', 'FullStd($close,2)', 'FullSum($close,2)']
    nested = 'PositiveDiv($close,$volume)'
    for _ in range(7):
        nested = f'PositiveDiv(FullSum({nested},2),FullStd($close,2))'
    rules.append(f'FiniteOrZero({nested})')
    rules.append('FiniteOrZero(Float64($close)/(Float64($close)+0.00000001)-1)')
    out = D.features(['SH600000'], [compile_expression(rule) for rule in rules],
                     start_time='2020-01-02', end_time='2020-01-08', freq='day')
    np.testing.assert_array_equal(out.iloc[:, 0], [1, 1, 0, 1, 1])
    np.testing.assert_array_equal(out.iloc[:, 1], [1, 0, 0, 0, 4])
    np.testing.assert_allclose(out.iloc[:, 2], [np.nan, 1.5, np.nan, np.nan, 6])
    np.testing.assert_allclose(out.iloc[:, 3], [np.nan, np.sqrt(0.5), np.nan, np.nan, np.sqrt(8)])
    np.testing.assert_allclose(out.iloc[:, 4], [np.nan, 3, np.nan, np.nan, 12])
    np.testing.assert_array_equal(out.iloc[:, 5], [0, 0, 0, 0, 0])
    np.testing.assert_allclose(out.iloc[:, 6], [-1e-8, -5e-9, 0, -2.5e-9, -1.25e-9], atol=1e-14)


def test_seed_arithmetic_enforces_declared_rules_without_forcing_a_single_formula():
    original = '滚动窗口均含当日且要求完整。所有实际使用的分母须为正。无额外平滑或常数。'
    with pytest.raises(ValueError, match='额外常数'):
        check_seed_arithmetic('PositiveDiv($close,Add($volume,1e-12))', original)
    with pytest.raises(ValueError, match='完整滚动窗口'):
        check_seed_arithmetic('Mean($volume,20)', original)
    with pytest.raises(ValueError, match='每个动态分母严格为正'):
        check_seed_arithmetic('$close/$volume', original)
    check_seed_arithmetic('FiniteOrZero(FullMean(PositiveDiv($close,$volume),20))', original)
    check_seed_arithmetic('If(Eq(Count($volume,20),20),Mean($volume,20),0)', original)
    check_seed_arithmetic('If(Gt($volume,0),Div($close,$volume),0)', original)
    check_seed_arithmetic('PositiveDiv($close,Add($volume,1e-12))', '使用 1e-12，并禁止其他常数。')
    final_zero = original + '结果非有限时最终输出0。'
    with pytest.raises(ValueError, match='无效最终结果输出0'):
        check_seed_arithmetic('PositiveDiv($close,$volume)', final_zero)
    check_seed_arithmetic('FiniteOrZero(PositiveDiv($close,$volume))', final_zero)
    repaired = compile_seed_arithmetic('Sum($close * $volume, 20) / Sum($volume, 20)', final_zero)
    assert repaired == ('FiniteOrZero(PositiveDiv(FullSum(Float64($close) * Float64($volume), 20), '
                        'FullSum(Float64($volume), 20)))')
    assert compile_seed_arithmetic(repaired, final_zero) == repaired
    check_seed_arithmetic(repaired, final_zero)
    with pytest.raises(ValueError, match='额外常数'):
        check_seed_arithmetic(compile_seed_arithmetic('$close/($volume+1e-12)', final_zero), final_zero)


def test_numeric_identity_distinguishes_constants_from_validity_indicators():
    import pandas as pd

    from app.integrations.qlib.factor_values import candidate_relations

    data = pd.DataFrame({'NEW_1': [1.0, 1.0, float('nan')], 'NEW_2': [1.0, 1.0, 0.0]})
    candidates = [SimpleNamespace(factor_id=name) for name in ('constant', 'validity')]
    assert candidate_relations(data, [], candidates) == [
        {'kind': 'constant_values', 'factor_id': 'constant', 'value': 1.0},
    ]


@pytest.mark.parametrize('brief, rejected', [
    ('计算下一交易日的开盘价除以当日开盘价，将它作为因子。', True),
    ('用过去两日动量预测下一交易日收盘价。', False),
    ('不得使用未来1日收盘价作为因子，采用历史动量。', False),
    ('比较计算下一交易日收盘价除以当日收盘价所得的标签。', False),
])
def test_original_request_causality(brief, rejected):
    assert bool(original_causality_issue(brief)) is rejected


def test_signature_reuses_formula_and_configuration_across_artifact_ids():
    def proposal(expression, identifier, seed):
        return {'capability_id': 'stage.experiment', 'input_artifact_ids': [identifier],
                'preflight': {'stage_input': {'preparation': {'settings': {'seed': seed}},
                                             'factor_specifications': [{'qlib_expression': expression}]}}}

    one = experiment_key(proposal('$close / Ref($close, 2)', 'a', 42))
    assert experiment_key(proposal('Div($close,Ref($close,2))', 'b', 42)) == one
    assert experiment_key(proposal('Div($close,Ref($close,2))', 'b', 43)) != one


def test_limited_remaining_budget_can_use_new_validation_diagnostics():
    snapshot = {
        'nodes': [], 'executions': [],
        'artifacts': [
            {'id': 'fit', 'type': 'StageExperiment', 'quality': 'verified'},
            {'id': 'score', 'type': 'StageEvaluation', 'quality': 'verified',
             'metadata': {'stage_lineage': {'experiment': 'fit'}}},
        ],
        'proposals': [{'capability_id': 'stage.marginal_contribution', 'input_artifact_ids': ['fit']}],
    }
    assert operation_seconds(snapshot, 'stage.hypothesis') > 40
    assert operation_seconds(snapshot, 'stage.ablation') > 40
    assert operation_seconds(snapshot, 'stage.walk_forward') > operation_seconds(snapshot, 'stage.ablation')
    alternatives = list(affordable_diagnostics(snapshot, 40))
    assert alternatives[0] == ('stage.robustness', ['fit'], {'split': 'validation'})
    assert {stage for stage, *_ in alternatives}.isdisjoint({'stage.marginal_contribution', 'stage.ablation'})
    assert not list(affordable_diagnostics(snapshot, 10))


def test_rephrasing_an_iteration_handoff_reuses_the_existing_hypothesis():
    runner = HeadlessResearchRunner.__new__(HeadlessResearchRunner)
    runner.budget_driven = True
    runner.policy = SimpleNamespace(rejection=lambda _: None)
    rejected = []
    runner.runtime = SimpleNamespace(reject=lambda _session, _proposal, decision: rejected.append(decision.feedback))
    previous = {'id': 'approved', 'version': 1, 'digest': 'a' * 64, 'status': 'approved',
                'capability_id': 'stage.hypothesis', 'input_versions': {'handoff': 1},
                'parameters': {'research_request': 'description in the first proposal'}}
    offer = {**previous, 'id': 'repeat', 'digest': 'b' * 64, 'status': 'pending',
             'parameters': {'research_request': 'different words for the same handoff'}}
    snapshot = {'proposals': [previous, offer], 'nodes': [
        {'proposal_id': 'approved', 'status': 'completed', 'output_artifact_ids': ['committed-hypothesis']},
    ]}
    assert runner.signature(offer) == runner.signature(previous)
    assert runner.signature({**offer, 'input_versions': {'handoff': 2}}) != runner.signature(previous)
    runner.review_pending('session', offer, snapshot)
    assert len(rejected) == 1 and 'StageHypothesis committed-hypothesis' in rejected[0]
    runner.budget_driven = False
    assert runner.signature(offer) != runner.signature(previous)


def test_director_infers_registered_skill_and_uses_budget_stage_contracts():
    action = draft('stage.iteration', ['reflected'])
    planner_action = DirectorAction.model_validate(action.model_dump(exclude={'skill'}))
    assert planner_action.to_proposal() == action
    prompt = registered_stages_prompt(SimpleNamespace(research_mode=ResearchMode.BUDGET_DRIVEN))
    assert '无固定顺序' in prompt and 'stage.iteration 直接引用 StageReflection，parameters={}' in prompt
    assert '首先运行' not in prompt and '最长研究' not in prompt
    assert '依次执行 2 项' in registered_stages_prompt(SimpleNamespace(research_mode=ResearchMode.ADAPTIVE))


@pytest.mark.parametrize('related', [True, False])
def test_failed_seed_revision_allows_only_related_followup(related):
    from app.research_v2.capabilities import Action
    from app.research_v2.contracts import ResearchError
    from app.research_v2.stages.hypothesis.stage import HypothesisOptions, approve_input

    previous = {'id': 'original-hypothesis', 'type': 'StageHypothesis', 'quality': 'verified',
                'metadata': {'iteration': 1}}
    proposal = {'preflight': {'stage_lineage': {'revised_hypothesis': previous['id'] if related else 'another'}}}
    records = SimpleNamespace(
        items=lambda kind: [previous] if kind == 'artifact' else [],
        recent=lambda *_: [{'proposal_id': 'failed-revision', 'error': {'code': 'HYPOTHESIS_BLOCKED'}}],
        get=lambda *_: proposal,
    )
    action = Action({'market': 'stock', 'research_mode': 'budget_driven'}, [], [], None)
    action.metadata['stage_lineage'] = {}
    options = HypothesisOptions(revision_feedback='Use the complete-window operators.')
    if related:
        approve_input(action, options, records)
        assert action.metadata['stage_lineage']['revised_hypothesis'] == previous['id']
    else:
        with pytest.raises(ResearchError, match='已有首轮假设'):
            approve_input(action, options, records)


def test_ablation_error_lists_only_valid_candidate_ids(monkeypatch):
    from app.research_v2.contracts import ResearchError
    from app.research_v2.stages import experiment_checks

    training = SimpleNamespace(factor_specifications=[
        SimpleNamespace(factor_id='verified-candidate'),
        SimpleNamespace(factor_id='ambiguous'),
        SimpleNamespace(factor_id='ambiguous'),
    ])
    monkeypatch.setattr(experiment_checks, 'prediction_preflight', lambda *_: None)
    monkeypatch.setattr(experiment_checks.ExperimentInput, 'model_validate', lambda *_: training)
    action = SimpleNamespace(artifacts=[{'metadata': {'stage_input': {}}}])
    params = experiment_checks.AblationOptions(factor_id='baseline-factor')
    with pytest.raises(ResearchError, match='可用 ID：verified-candidate。'):
        experiment_checks.ablation_preflight(action, params)


def test_restart_uses_original_deadline():
    start = manifest()['budget_started_at']
    initial = ResearchBudget(start, 0.5)
    resumed = ResearchBudget(start, 0.5)
    assert initial.deadline == resumed.deadline
    assert 0 < resumed.remaining() <= initial.remaining() + 0.01


@pytest.mark.asyncio
async def test_progress_keeps_reporting_while_scheduler_is_blocked(tmp_path, monkeypatch, capsys):
    from app.cli import runner as runner_module

    registry = fixture_registry(tmp_path, monkeypatch, gain=0.05)
    runner = HeadlessResearchRunner(tmp_path, fixture_config(registry, research_mode='budget_driven'),
                                    manifest(), registry=registry)
    monkeypatch.setattr(runner.store, 'snapshot', lambda _: {
        'nodes': [], 'executions': [], 'artifacts': [], 'session': {'active_turn': 'planning'},
        'latest_turn_started_at': '2026-01-01T00:00:00+00:00',
    })
    monkeypatch.setattr(runner_module, 'PROGRESS_INTERVAL', 0.1)
    emitted = Event()
    snapshots = []
    saved = runner_module.write_json

    def write(path, status):
        saved(path, status)
        snapshots.append(status)
        if len(snapshots) >= 3:
            emitted.set()

    async def blocked_scheduler(session_id, *, resume):
        assert emitted.wait(3)
        return 'INSUFFICIENT_REMAINING_BUDGET', 'heartbeat regression'

    monkeypatch.setattr(runner_module, 'write_json', write)
    monkeypatch.setattr(runner, 'drive_budget', blocked_scheduler)
    assert (await runner.drive('blocked'))[0] == 'INSUFFICIENT_REMAINING_BUDGET'
    assert len(capsys.readouterr().out.splitlines()) == len(snapshots)
    assert snapshots[-1]['Current Operation'] == 'Director API planning'
    assert snapshots[-1]['Elapsed Time'] > snapshots[0]['Elapsed Time']
    assert snapshots[-1]['Snapshot Age'] > 0
    assert json.loads((tmp_path / 'progress_status.json').read_text(encoding='utf-8')) == snapshots[-1]


@pytest.mark.asyncio
async def test_interrupted_planning_resumes_without_retraining(tmp_path, monkeypatch):
    registry = fixture_registry(tmp_path, monkeypatch, gain=0.05)
    frozen = fixture_config(registry, research_mode='budget_driven')
    state = manifest()
    folder = tmp_path / 'interruption'
    folder.mkdir()
    trained = asyncio.Event()
    blocked = asyncio.Event()
    session = uuid5(UUID(state['run_id']), '0')

    async def before_interruption(runtime, session_id, turn, key):
        if any(row['type'] == 'StageExperiment' for row in runtime.store.snapshot(session_id)['artifacts']):
            trained.set()
            await blocked.wait()
        return await fixture_agent(runtime, session_id, turn, key)

    first = HeadlessResearchRunner(folder, frozen, state, agent=before_interruption,
                                   server_key='offline-fixture', registry=registry)
    first.runtime.create_session(CreateSession(
        market='stock', hypothesis=frozen['hypotheses'][0], approval_mode='manual',
        request_id=session, research_preferences=first.policy.preferences(),
    ))
    driver = asyncio.create_task(first.drive_budget(str(session)))
    try:
        await asyncio.wait_for(trained.wait(), timeout=10)
    finally:
        driver.cancel()
        await asyncio.gather(driver, return_exceptions=True)
        await first.runtime.close()
    checkpoint = first.store.snapshot(str(session))
    assert checkpoint['session']['active_turn']
    first_experiment = next(row for row in checkpoint['artifacts'] if row['type'] == 'StageExperiment')

    async def after_resume(runtime, session_id, turn, key):
        if any(row['type'] == 'StageEvaluation' for row in runtime.store.snapshot(session_id)['artifacts']):
            resumed.budget.stop_clock = monotonic()
            return AgentReply('The recovered evaluation was committed.')
        return await fixture_agent(runtime, session_id, turn, key)

    resumed = HeadlessResearchRunner(folder, frozen, state, agent=after_resume,
                                     server_key='offline-fixture', registry=registry)
    assert resumed.budget.deadline == first.budget.deadline
    result = await resumed.execute(resume=True)
    assert result.status == 'BUDGET_EXHAUSTED'
    final = resumed.store.snapshot(str(session))
    assert [row['id'] for row in final['artifacts'] if row['type'] == 'StageExperiment'] == [first_experiment['id']]
    assert len([row for row in final['artifacts'] if row['type'] == 'StageEvaluation']) == 1
    summary = json.loads((folder / 'summary.json').read_text(encoding='utf-8'))
    assert summary['budget']['model_training_attempts'] == 2


@pytest.mark.asyncio
async def test_three_rounds_keep_best_and_block_early_conclusion(tmp_path, monkeypatch):
    registry = fixture_registry(tmp_path, monkeypatch, gain=0.05)
    implementation = registry.entries['stage.hypothesis']
    evaluation = registry.entries['stage.evaluation']

    async def hypothesis(action, params):
        if action.artifacts:
            from app.research_v2.stages.hypothesis.stage import run_hypothesis

            return await run_hypothesis(action, params)
        return await implementation.executor(action, params)

    async def evaluate(action, params):
        result = await evaluation.executor(action, params)
        for group in result.content.groups:
            if group['group'] == 'experiment':
                group['metrics']['rank_ic'] = {1: 0.01, 2: 0.08, 3: 0.05}[action.metadata['iteration']]
        return result

    async def reflect(action, params):
        assert params.mode == 'propose_followup'
        source = next(item for item in action.artifacts if item['type'] == 'StageHypothesis')
        window = action.metadata['iteration'] + 2
        candidate = {**source['content']['factor_specifications'][0], 'factor_name': f'Return {window}',
                     'lookback_window': window, 'qlib_expression': f'$close / Ref($close, {window}) - 1'}
        return Result(ReflectionOutput(
            evidence_summary='Paired experiment was evaluated.', hypothesis_assessment='Assess the new window.',
            limitations=[], proposed_improvements=[], proposed_next_hypothesis=f'Compare a {window}-day return.',
            next_factor_specifications=[candidate], decision='PROPOSE_FOLLOWUP', rationale='Test a distinct window.',
        ))

    for name, executor in [('hypothesis', hypothesis), ('evaluation', evaluate), ('reflection', reflect)]:
        key = f'stage.{name}'
        registry.entries[key] = replace(registry.entries[key], executor=executor)

    attempted_conclusions = []

    async def director(runtime, session_id, turn, key):
        snapshot = runtime.store.snapshot(session_id)
        verified = [a for a in snapshot['artifacts'] if a['quality'] == 'verified']
        if not verified:
            return AgentReply('Begin the seed experiment.', draft('stage.hypothesis'))
        artifact = verified[-1]
        artifact_id = artifact['id']
        stage = {'StageHypothesis': 'preparation', 'StagePreparation': 'experiment',
                 'StageExperiment': 'evaluation', 'StageReflection': 'iteration',
                 'StageIteration': 'hypothesis'}.get(artifact['type'])
        if stage:
            return AgentReply('Continue from the committed stage.', draft(f'stage.{stage}', [artifact_id]))
        iteration = artifact['metadata']['iteration']
        if not attempted_conclusions:
            attempted_conclusions.append(True)
            return AgentReply('Attempt to stop.', conclusion=ResearchConclusion(
                outcome='inconclusive', answer='Early stop', stop_reason='The first candidate was rejected.',
                evidence_refs=[], limitations=[],
            ))
        if iteration == 3:
            runner.budget.stop_clock = monotonic()
            return AgentReply('Budget reached.')
        hypothesis_id = artifact['metadata']['stage_lineage']['hypothesis']
        return AgentReply('Continue from the paired evaluation.', draft('stage.reflection', [hypothesis_id, artifact_id]))

    folder = tmp_path / 'budget'
    folder.mkdir()
    frozen = fixture_config(registry, research_mode='budget_driven', max_iterations=1,
                            factor_policy='cumulative')
    runner = HeadlessResearchRunner(folder, frozen, manifest(), agent=director, server_key='test', registry=registry)
    result = await runner.execute()
    assert result.status == 'BUDGET_EXHAUSTED'
    assert result.factor_decision == 'ACCEPTED' and result.accepted_factors[0]['factor_name'] == 'Return 3'
    summary = json.loads((folder / 'summary.json').read_text(encoding='utf-8'))
    assert summary['budget']['completed_experiments'] == 3
    batches = list(runner.results.batches.values())
    assert [(batch['iteration'], batch['decision']) for batch in batches] == [(1, 'REJECTED'), (2, 'ACCEPTED'), (3, 'ACCEPTED')]
    assert batches[2]['baseline'][-1]['name'] == 'Return 3'
    assert not result.original_conclusions
    assert len(list((folder / 'iterations').glob('**/experiment.json'))) == 3


@pytest.mark.asyncio
async def test_three_rounds_with_native_qlib_workers(tmp_path, monkeypatch, market_fixture):
    from importlib import import_module
    from pathlib import Path
    from shutil import copyfile, copytree

    from app.integrations.qlib.run_protocol import PortfolioSettings, RunProtocol
    from app.modules.preparation.contracts import PreparationSettings
    from app.research_v2.stages import registered_stage_registry

    native, dates, _ = market_fixture
    stock = tmp_path / 'stock'
    copytree(native, stock / 'qlib_cn')
    catalog = Path(__file__).parent / 'fixtures/stock/features/catalog.json'
    copyfile(catalog, stock / 'qlib_cn/features/catalog.json')
    run = tmp_path / 'run'
    run.mkdir()
    output = run / 'outputs'
    protocol = RunProtocol(num_threads=2, portfolio=PortfolioSettings(topk=8, n_drop=2))
    for name, value in {'QUANT_STOCK_DATA_ROOT': stock, 'QUANT_ARTIFACT_ROOT': output,
                        'AUTOQUANT_HEADLESS_PROTOCOL': protocol.model_dump_json(),
                        'MLFLOW_ALLOW_FILE_STORE': 'true'}.items():
        monkeypatch.setenv(name, str(value))
    for name, attributes in {
        'capabilities': {'STOCK_DATA_ROOT': stock, 'MLRUNS_ROOT': output / 'mlruns'},
        'runtime': {'ARTIFACT_ROOT': output},
        'stages.preparation.stage': {'STOCK_DATA_ROOT': stock},
        'stages.evaluation.stage': {'CHARTS_ROOT': output / 'charts'},
        'stages.factor_diagnostics': {'ARTIFACT_ROOT': output, 'MLRUNS_ROOT': output / 'mlruns'},
    }.items():
        module = import_module(f'app.research_v2.{name}')
        for field, value in attributes.items():
            if hasattr(module, field):
                monkeypatch.setattr(module, field, value)

    module = import_module('app.research_v2.stages.hypothesis.stage')
    fixed = fixture_registry(tmp_path, monkeypatch, gain=0).entries['stage.hypothesis']
    monkeypatch.setattr(import_module('app.research_v2.stages.preparation.stage'), 'STOCK_DATA_ROOT', stock)
    registry = registered_stage_registry()

    async def seed_or_handoff(action, params):
        implementation = module.run_hypothesis if action.artifacts else fixed.executor
        return await implementation(action, params)

    async def reflect(action, _):
        source = action.artifacts[0]['content']['factor_specifications'][0]
        window = action.metadata['iteration'] + 2
        next_factor = {**source, 'factor_name': f'Trailing return {window}', 'lookback_window': window,
                       'qlib_expression': f'$close / Ref($close,{window}) - 1'}
        return Result(ReflectionOutput(
            evidence_summary='The registered validation diagnostic completed.',
            hypothesis_assessment='Evaluate another historical interval.', limitations=[], proposed_improvements=[],
            proposed_next_hypothesis=f'Paired {window}-day return experiment.',
            next_factor_specifications=[next_factor], decision='PROPOSE_FOLLOWUP',
            rationale='Change the formation period in the next experiment.',
        ))

    for stage, executor in [('stage.hypothesis', seed_or_handoff), ('stage.reflection', reflect)]:
        registry.entries[stage] = replace(registry.entries[stage], executor=executor)
    settings = PreparationSettings(market='csi300', label_horizon_days=1,
                                   train_start=dates[0].date(), train_end=dates[119].date(),
                                   valid_start=dates[120].date(), valid_end=dates[177].date(),
                                   test_start=dates[178].date(), test_end=dates[-3].date(),
                                   num_boost_round=24, early_stopping_rounds=5, max_depth=3, num_leaves=7)

    async def director(runtime, session_id, *_):
        snapshot = runtime.store.snapshot(session_id)
        artifacts = [item for item in snapshot['artifacts'] if item['quality'] == 'verified']
        if not artifacts:
            return AgentReply('Generate the seed.', draft('stage.hypothesis'))
        latest = artifacts[-1]
        current = latest['type']
        refs, params = [latest['id']], {}
        chain = {'StageHypothesis': 'preparation', 'StagePreparation': 'experiment',
                 'StageExperiment': 'evaluation', 'StageReflection': 'iteration',
                 'StageIteration': 'hypothesis', 'StageEvaluation': 'marginal_contribution',
                 'StageReport': 'reflection'}
        if current == 'StageEvaluation':
            refs = latest['input_artifact_ids']
            params = {'min_instruments': 10, 'split': 'validation'}
        if current == 'StageReport':
            if latest['metadata']['iteration'] == 3:
                runner.budget.stop_clock = monotonic()
                return AgentReply('The third validation diagnostic completed.')
            lineage = latest['metadata']['stage_lineage']
            evaluated = next(item['id'] for item in reversed(artifacts) if item['type'] == 'StageEvaluation')
            refs = [lineage['hypothesis'], evaluated, latest['id']]
        proposal = draft(f'stage.{chain[current]}', refs).model_copy(update={'parameters': params})
        return AgentReply('Proceed using the committed artifacts.', proposal)

    runner = HeadlessResearchRunner(run, fixture_config(
        registry, settings=settings.model_dump(mode='json'), budget_hours=0.2, research_mode='budget_driven',
    ), manifest(), server_key='offline-fixture', registry=registry, agent=director)
    result = await runner.execute()
    assert result.status == 'BUDGET_EXHAUSTED'
    summary = json.loads((run / 'summary.json').read_text(encoding='utf-8'))
    assert summary['budget']['effective_research_iterations'] == 3
    assert summary['budget']['model_training_attempts'] == 6
    assert summary['budget']['successful_diagnostics'] == 3
    assert (run / 'best_factor_library.json').is_file()
