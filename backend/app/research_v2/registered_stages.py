"""Expose the original research modules as individually approved actions."""
import os

from pydantic import Field

from app.contracts.base import Contract
from app.core.config import CHARTS_ROOT, FUTURE_DATA_ROOT, STOCK_DATA_ROOT
from app.integrations.qlib.contracts import FactorSpecification
from app.integrations.qlib.evaluation import QlibEvaluationBackend
from app.integrations.qlib.experiment import ExperimentError, QlibExperimentBackend
from app.integrations.qlib.expressions import UnsafeExpression, validate_expression
from app.integrations.qlib.preparation import canonical
from app.llm.gateway import LLMGateway
from app.llm.providers.deepseek import DeepSeekError, DeepSeekProvider
from app.modules.evaluation.contracts import EvaluationInput, EvaluationOutput
from app.modules.experiment.contracts import ExperimentInput, ExperimentOutput
from app.modules.hypothesis.contracts import HypothesisInput, HypothesisOutput
from app.modules.hypothesis.llm import HypothesisBlockedError, LLMHypothesis
from app.modules.preparation.contracts import PreparationInput, PreparationOutput, PreparationSettings
from app.modules.preparation.settings import merge_experiment_settings
from app.modules.reflection.contracts import ReflectionInput, ReflectionOutput
from app.modules.reflection.llm import LLMReflection
from app.services.compute_queue import validate_trial_settings

from .capabilities import Capability, Registry, Result, recorder_files, require_types, run_worker, verify_output
from .contracts import EmptyInput, ResearchError
from .diagnostics import DiagnosticOptions, DiagnosticInput, DiagnosticOutput, diagnostic_preflight, run_diagnostic
from .report import ReportInput, ReportOutput, generate_report


class HypothesisOptions(Contract):
    research_request: str | None = Field(default=None, min_length=1, max_length=4000)
    experiment_settings_request: str = Field(default='', max_length=4000)
    revision_feedback: str = Field(default='', max_length=2000)


class PreparationOptions(Contract):
    settings: PreparationSettings | None = None


class IterationHandoff(Contract):
    reflection_id: str
    completed_iteration: int = Field(ge=1)
    next_hypothesis: str = Field(min_length=1)
    factors: list[FactorSpecification] = Field(min_length=1)
    settings: PreparationSettings | None = None


def record_input(action, inp, lineage=None, iteration=1):
    action.metadata.update(stage_input=inp.model_dump(mode='json'), stage_lineage=lineage or {}, iteration=iteration)


def inherited(artifact):
    meta = artifact['metadata']
    return {**meta['stage_lineage'], artifact['node_stage']: artifact['id']}, meta['iteration']


def checked_hypothesis(hypothesis, market):
    factors = hypothesis.factor_specifications
    ids = {factor.factor_id for factor in factors}
    if not factors or len(ids) != len(factors) or sorted(ids) != sorted(formula.factor_id or '' for formula in hypothesis.formulas):
        raise ResearchError('INVALID_FACTOR', '每个新因子必须有唯一标识和一个对应公式')
    check_factor_expressions(factors, market)
    return hypothesis


def check_factor_expressions(factors, market):
    for factor in factors:
        if factor.implementation_type != 'QLIB_EXPRESSION' or not factor.qlib_expression:
            raise ResearchError('INVALID_FACTOR', f'「{factor.factor_name}」缺少可执行的 Qlib 表达式')
        try:
            validate_expression(factor.qlib_expression, market)
        except UnsafeExpression as exc:
            raise ResearchError('INVALID_FACTOR', f'「{factor.factor_name}」{exc}') from None


def handoff_from_reflection(source):
    output = ReflectionOutput.model_validate(source['content'])
    if not output.proposed_next_hypothesis.strip() or not output.next_factor_specifications:
        raise ResearchError('MISSING_NEXT_HYPOTHESIS', '反思尚未给出新的假设及可执行的 Qlib 表达式')
    settings = (source['metadata'].get('stage_input') or {}).get('experiment_settings')
    return IterationHandoff(reflection_id=source['id'], completed_iteration=source['metadata']['iteration'],
                            next_hypothesis=output.proposed_next_hypothesis, factors=output.next_factor_specifications,
                            settings=settings or None)


def hypothesis_preflight(action, params):
    require_types(action, ('StageReflection', 'StageIteration'), minimum=0)
    source = action.artifacts[0] if action.artifacts else None
    handoff = None
    if source:
        handoff = (IterationHandoff.model_validate(source['content']) if source['type'] == 'StageIteration'
                   else handoff_from_reflection(source))
    iteration = handoff.completed_iteration + 1 if handoff else 1
    request = handoff.next_hypothesis if handoff else (params.research_request or action.session['brief'])
    if not request or not request.strip():
        raise ResearchError('MISSING_HYPOTHESIS', '请先输入研究假设')
    context = {'asset_type': action.session['market'], 'require_executable_factors': iteration > 1}
    if params.revision_feedback:
        context['review_feedback'] = params.revision_feedback
    lineage = {}
    if handoff:
        check_factor_expressions(handoff.factors, action.session['market'])
        context['factor_constraints'] = [factor.model_dump(mode='json') for factor in handoff.factors]
        if handoff.settings:
            context['previous_settings'] = handoff.settings.model_dump(mode='json')
        lineage['previous_reflection'] = handoff.reflection_id
        if source['type'] == 'StageIteration':
            lineage['previous_iteration'] = source['id']
    record_input(action, HypothesisInput(research_request=request, context=context,
                                         experiment_settings_request=params.experiment_settings_request,
                                         iteration_id=f'iteration-{iteration}'), lineage, iteration)


def preparation_preflight(action, params):
    require_types(action, ('StageHypothesis',))
    artifact, = action.artifacts
    market = action.session['market']
    hypothesis = checked_hypothesis(HypothesisOutput.model_validate(artifact['content']), market)
    default = PreparationSettings(asset_type=market, market='main_dev' if market == 'future' else 'test250')
    prior = artifact['metadata']['stage_input'].get('context', {}).get('previous_settings')
    settings = merge_experiment_settings(prior or default.model_dump(mode='json'), hypothesis.experiment_settings)
    overrides = params.settings.model_dump(mode='json', exclude_unset=True) if params.settings else {}
    requested_horizon = hypothesis.experiment_settings.get('label_horizon_days')
    if requested_horizon and overrides.get('label_horizon_days', requested_horizon) != requested_horizon:
        raise ResearchError('INCOMPATIBLE_LABEL', f'已确认的研究假设使用 {requested_horizon} 日收益。请先修改研究假设，再改变标签期限。')
    if overrides.get('baseline_factors') is not None:
        raise ResearchError('INVALID_FACTOR_POOL', '请引用因子库中的因子 ID，基准因子定义由系统加载')
    settings = PreparationSettings.model_validate({**settings, **overrides})
    if settings.asset_type != market:
        raise ResearchError('INCOMPATIBLE_DATASET', '实验设置必须使用当前研究市场')
    if os.environ.get('QUANT_TRIAL_MODE') == '1':
        try:
            validate_trial_settings(settings)
        except ExperimentError as exc:
            raise ResearchError('RESOURCE_LIMIT', str(exc)) from None
    previous = action.frozen['stage_input']['settings']['baseline_factors'] if action.frozen else None
    try:
        # Keep the earlier approved baseline definitions when the selection stays the same.
        if previous is None and prior and settings.baseline_factor_ids == prior.get('baseline_factor_ids'):
            previous = prior.get('baseline_factors')
        baseline = previous if previous is not None else action.library.resolve(market, settings.baseline_factor_ids)
    except ValueError as exc:
        raise ResearchError('INVALID_FACTOR_POOL', str(exc)) from None
    settings = settings.model_copy(update={'baseline_factors': baseline, 'baseline_factor_ids': [item['id'] for item in baseline]})
    root = FUTURE_DATA_ROOT if market == 'future' else STOCK_DATA_ROOT
    if not (root / 'qlib_cn' / 'calendars' / 'day.txt').is_file():
        raise ResearchError('INSUFFICIENT_COVERAGE', '当前市场缺少本地行情与交易日历')
    lineage, iteration = inherited(artifact)
    record_input(action, PreparationInput(hypothesis=hypothesis, settings=settings), lineage, iteration)


def experiment_preflight(action, params):
    require_types(action, ('StagePreparation',))
    artifact, = action.artifacts
    preparation = PreparationOutput.model_validate(artifact['content'])
    approved = PreparationInput.model_validate(artifact['metadata']['stage_input'])
    hypothesis = approved.hypothesis
    if preparation.status != 'READY':
        raise ResearchError('INSUFFICIENT_COVERAGE', '实验准备未就绪')
    checked_hypothesis(hypothesis, action.session['market'])
    if preparation.settings != approved.settings:
        raise ResearchError('INCOMPATIBLE_ARTIFACT', '实验准备结果中的配置与已批准的输入不同')
    lineage, iteration = inherited(artifact)
    record_input(action, ExperimentInput(preparation=preparation, factor_specifications=hypothesis.factor_specifications,
                                         run_id=action.proposal_id, iteration_id=f'iteration-{iteration}'), lineage, iteration)


def evaluation_preflight(action, params):
    require_types(action, ('StageExperiment',))
    artifact, = action.artifacts
    experiment = ExperimentOutput.model_validate(artifact['content'])
    if experiment.execution_status != 'COMPLETED' or not has_both_groups(experiment.group_results):
        raise ResearchError('INCOMPATIBLE_ARTIFACT', '评估需要两组都已完成的实验结果')
    lineage, iteration = inherited(artifact)
    record_input(action, EvaluationInput(experiment=experiment), lineage, iteration)


def report_preflight(action, params):
    require_types(action, ('StageEvaluation',))
    artifact, = action.artifacts
    evaluation = EvaluationOutput.model_validate(artifact['content'])
    if evaluation.evaluation_status != 'COMPLETED' or not has_both_groups(evaluation.groups):
        raise ResearchError('INCOMPATIBLE_ARTIFACT', '报告需要两组都已完成的评估结果')
    groups = {item['group']: item['metrics'] for item in evaluation.groups}
    if not any(value is not None for group in groups.values() for value in group.values()):
        raise ResearchError('INSUFFICIENT_COVERAGE', '回测没有可分析的指标')
    experiment = EvaluationInput.model_validate(artifact['metadata']['stage_input']).experiment
    settings = PreparationSettings.model_validate(experiment.training_metadata['settings'])
    lineage, iteration = inherited(artifact)
    record_input(action, ReportInput(evaluation_id=artifact['id'], market=action.session['market'],
                                    test_window=f'{settings.test_start} 至 {settings.test_end}',
                                    warnings=evaluation.warnings, **groups), lineage, iteration)


def reflection_preflight(action, params):
    require_types(action, ('StageHypothesis', 'StageExperiment', 'StageEvaluation', 'StageReport', 'StageDiagnostic'),
                  minimum=2, maximum=5)
    diagnostics = [item for item in action.artifacts if item['type'] == 'StageDiagnostic']
    artifacts = {item['type']: item for item in action.artifacts if item['type'] != 'StageDiagnostic'}
    source = artifacts.get('StageHypothesis')
    evaluated = artifacts.get('StageEvaluation')
    training = artifacts.get('StageExperiment')
    if len(artifacts) + len(diagnostics) != len(action.artifacts) or source is None:
        raise ResearchError('INCOMPATIBLE_ARTIFACT', '反思需要本轮唯一的假设与可核查证据。')
    evaluation = None
    if evaluated and not training:
        evaluation = EvaluationOutput.model_validate(evaluated['content'])
        if evaluation.evaluation_status != 'COMPLETED' or not has_both_groups(evaluation.groups):
            raise ResearchError('INCOMPATIBLE_ARTIFACT', '反思需要两组都已完成的评估结果。')
        experiment = EvaluationInput.model_validate(evaluated['metadata']['stage_input']).experiment
        lineage, iteration = inherited(evaluated)
    elif training and not evaluated and diagnostics:
        experiment = ExperimentOutput.model_validate(training['content'])
        lineage, iteration = inherited(training)
    else:
        raise ResearchError('INCOMPATIBLE_ARTIFACT', '请引用一份评估，或使用训练产物及至少一份同源验证诊断。')
    if lineage.get('hypothesis') != source['id']:
        raise ResearchError('INCOMPATIBLE_ARTIFACT', '证据与假设来自不同研究分支。')
    observations = []
    methods = set()
    for artifact in diagnostics:
        diagnostic = DiagnosticOutput.model_validate(artifact['content'])
        if diagnostic.experiment_id != lineage.get('experiment') or diagnostic.method in methods:
            raise ResearchError('INCOMPATIBLE_ARTIFACT', '诊断必须来自本次训练，各种诊断方法只可引用一份。')
        methods.add(diagnostic.method)
        observations.append({'artifact_id': artifact['id'], **diagnostic.model_dump(mode='json')})
        lineage['diagnostic_' + diagnostic.method] = artifact['id']
    if report := artifacts.get('StageReport'):
        if not evaluated or ReportOutput.model_validate(report['content']).evaluation_id != evaluated['id']:
            raise ResearchError('INCOMPATIBLE_ARTIFACT', '报告与评估来自不同研究分支')
        lineage['report'] = report['id']
    hypothesis = HypothesisOutput.model_validate(source['content'])
    record_input(action, ReflectionInput(evaluation=evaluation, factors=hypothesis.factor_specifications,
                                        hypothesis=hypothesis, experiment_history=observations,
                                        experiment_settings=experiment.training_metadata['settings']),
                 lineage, iteration)


def iteration_preflight(action, params):
    require_types(action, ('StageReflection',))
    source, = action.artifacts
    handoff = handoff_from_reflection(source)
    check_factor_expressions(handoff.factors, action.session['market'])
    lineage, iteration = inherited(source)
    record_input(action, handoff, lineage, iteration)


def gateway(action):
    if not action.model_key:
        raise ResearchError('MISSING_MODEL_KEY', '此阶段需要 DeepSeek API Key', retryable=True)
    return LLMGateway(DeepSeekProvider(action.model_key), action.events)


def has_both_groups(groups):
    return len(groups) == 2 and {group.get('group') for group in groups} == {'control', 'experiment'}


async def run_hypothesis(action, params):
    inp = HypothesisInput.model_validate(action.metadata['stage_input'])
    try:
        output = await LLMHypothesis(gateway(action)).execute(inp, action.context)
    except HypothesisBlockedError as exc:
        raise ResearchError('HYPOTHESIS_BLOCKED', str(exc), reason=exc.reason) from None
    except DeepSeekError as exc:
        raise ResearchError('MODEL_STAGE_FAILED', str(exc), retryable=True) from None
    checked_hypothesis(output, action.session['market'])
    return Result(output, evidence={'hypothesis': output.hypothesis_description, 'factors': len(output.factor_specifications),
                                    'required_fields': sorted(set(output.required_variables)),
                                    'assumptions': output.assumptions,
                                    'expressions': [f.qlib_expression for f in output.factor_specifications]})


async def run_preparation(action, params):
    output = PreparationOutput.model_validate(await run_worker('prepare', action, {
        'input': action.metadata['stage_input'], 'context': action.context.model_dump(mode='json'),
    }))
    evidence = {'status': output.status, 'data_status': output.data_status, 'model_status': output.model_status,
                'checks_passed': sum(item.status == 'READY' for item in [*output.requirements, *output.factors]),
                'checks_total': len(output.requirements) + len(output.factors)}
    if output.status != 'READY':
        reasons = [f'{item.name}：{item.detail}' for item in output.requirements if item.status != 'READY']
        reasons += [f'{item.name}：{item.detail}' for item in output.factors if item.status != 'READY']
        detail = '；'.join(dict.fromkeys(reasons))[:600] or output.data_detail or output.model_detail
        return Result(output, evidence=evidence, error=ResearchError('PREPARATION_BLOCKED', detail or '实验准备未就绪'))
    return Result(output, evidence=evidence)


async def run_experiment(action, params):
    inp = ExperimentInput.model_validate(action.metadata['stage_input'])
    output = await QlibExperimentBackend(action.events, capture_validation=True).execute(inp, action.context)
    if (output.execution_status != 'COMPLETED' or not has_both_groups(output.group_results)
            or output.training_metadata.get('settings') != inp.preparation.settings.model_dump(mode='json')):
        raise ResearchError('OUTPUT_VALIDATION_FAILED', '实验结果须包含使用已批准设置完成的对照组和实验组')
    return Result(output, recorder_files(output.group_results, ('model.pkl', 'dataset_config.pkl', 'pred.pkl', 'label.pkl',
                                                                'validation_pred.pkl', 'validation_label.pkl')),
                  {'groups': output.group_results})


async def run_evaluation(action, params):
    inp = EvaluationInput.model_validate(action.metadata['stage_input'])
    output = await QlibEvaluationBackend(action.events, isolate_recorder=True).execute(inp, action.context)
    if output.evaluation_status != 'COMPLETED' or not has_both_groups(output.groups):
        raise ResearchError('OUTPUT_VALIDATION_FAILED', '评估结果须包含对照组与实验组')
    path = CHARTS_ROOT / action.context.run_id / f'{action.context.iteration_id}.json'
    return Result(output, [path], {group['group']: group['metrics'] for group in output.groups})


async def run_reflection(action, params):
    inp = ReflectionInput.model_validate(action.metadata['stage_input'])
    try:
        output = await LLMReflection(gateway(action), isolate_holdout=True).execute(inp, action.context)
    except DeepSeekError as exc:
        raise ResearchError('MODEL_STAGE_FAILED', str(exc), retryable=True) from None
    return Result(output, evidence={'assessment': output.hypothesis_assessment, 'decision': output.decision})


async def run_report(action, params):
    inp = ReportInput.model_validate(action.metadata['stage_input'])
    try:
        output = await generate_report(gateway(action), inp, action.context)
    except DeepSeekError as exc:
        raise ResearchError('MODEL_STAGE_FAILED', str(exc), retryable=True) from None
    return Result(output, evidence={'evaluation_id': inp.evaluation_id, 'metrics': [item.metric for item in output.findings]})


async def run_iteration(action, params):
    return Result(IterationHandoff.model_validate(action.metadata['stage_input']))


def registered_stage_registry():
    registry = Registry()
    specs = (
        ('hypothesis', '研究假设：首轮使用首条假设；开启下一轮时引用 StageIteration，或直接引用 StageReflection。沿用原 Qlib 表达式。',
         HypothesisOptions, HypothesisInput, HypothesisOutput, hypothesis_preflight, run_hypothesis, False, True),
        ('preparation', '实验准备：引用一份 StageHypothesis。通过原准备模块校验行情、因子和实验设置；parameters 可省略，以采用假设建议及市场默认值。',
         PreparationOptions, PreparationInput, PreparationOutput, preparation_preflight, run_preparation, True, False),
        ('experiment', '实验执行：引用一份已就绪的 StagePreparation。按获批设置训练对照组及实验组；parameters 为 {}。',
         EmptyInput, ExperimentInput, ExperimentOutput, experiment_preflight, run_experiment, True, False),
        ('evaluation', '结果评估：引用一份 StageExperiment。使用原指标和测试区间进行评估；parameters 为 {}。',
         EmptyInput, EvaluationInput, EvaluationOutput, evaluation_preflight, run_evaluation, True, False),
        ('diagnostic', '可选验证集诊断：引用 StageExperiment，可附同源 StageEvaluation。fit_gap 比较训练与验证损失；validation_stability 检查验证前后半段的增量 Rank IC。按问题选择方法。',
         DiagnosticOptions, DiagnosticInput, DiagnosticOutput, diagnostic_preflight, run_diagnostic, True, False),
        ('report', '分析报告：引用一份 StageEvaluation，分析对照、实验两组指标；parameters 为 {}。',
         EmptyInput, ReportInput, ReportOutput, report_preflight, run_report, False, True),
        ('reflection', '研究反思：引用 StageHypothesis 和同源 StageEvaluation，可附对应报告和诊断；在保留测试集前，也可引用假设、StageExperiment 和至少一份同源 StageDiagnostic。parameters 为 {}。',
         EmptyInput, ReflectionInput, ReflectionOutput, reflection_preflight, run_reflection, False, True),
        ('iteration', '迭代交接：引用一份 StageReflection，标记本轮收尾并记录已有的下一轮 Qlib 表达式；parameters 为 {}。仅记录交接。',
         EmptyInput, IterationHandoff, IterationHandoff, iteration_preflight, run_iteration, False, False),
    )
    for stage, description, options, inp, out, preflight, run, worker, llm in specs:
        registry.register(Capability(f'stage.{stage}', description, options, out, f'Stage{stage.title()}',
                                     preflight, run, verify_output, worker=worker, module_input=inp,
                                     requires_model=llm, timeout_seconds=2400 if stage == 'experiment' else 600))
    return registry


def save_stage_factor(runtime, session_id, artifact_id, factor_id):
    with runtime.store.transaction(session_id, write=False) as records:
        session = records.session()
        reflection = records.get('artifact', artifact_id)
        if reflection['type'] != 'StageReflection' or reflection['quality'] != 'verified':
            raise ResearchError('INCOMPATIBLE_ARTIFACT', '本轮尚未完成评估与反思')
        hypothesis = records.get('artifact', reflection['metadata']['stage_lineage']['hypothesis'])
    factors = HypothesisOutput.model_validate(hypothesis['content']).factor_specifications
    factor = next((item for item in factors if item.factor_id == factor_id), None)
    if not factor or factor.implementation_type != 'QLIB_EXPRESSION' or not factor.qlib_expression:
        raise ResearchError('INVALID_FACTOR', '未找到本轮可执行因子')
    market = session['market']
    return runtime.library.add(
        asset_type=market, category='research', name=factor.factor_name, expression=factor.qlib_expression,
        required_fields=[canonical(field, market) for field in factor.required_fields], description=factor.description,
        source=f'研究 {session_id} · 因子 {factor_id}', research_key=f'{session_id}:{hypothesis["id"]}:{factor_id}',
        specification=factor.model_dump(mode='json'),
    )
