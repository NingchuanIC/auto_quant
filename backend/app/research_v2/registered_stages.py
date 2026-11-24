"""Expose the original research modules as individually approved actions."""
import asyncio
import os

from pydantic import Field

from app.contracts.base import Contract
from app.core.config import CHARTS_ROOT, FUTURE_DATA_ROOT, STOCK_DATA_ROOT
from app.integrations.qlib.contracts import FactorSpecification
from app.integrations.qlib.daily_rank_ic import FILENAME as RANK_IC_FILE
from app.integrations.qlib.evaluation import QlibEvaluationBackend
from app.integrations.qlib.experiment import ExperimentError, QlibExperimentBackend
from app.integrations.qlib.expressions import UnsafeExpression, validate_expression
from app.integrations.qlib.preparation import canonical
from app.llm.gateway import LLMGateway
from app.llm.providers.deepseek import DeepSeekError, DeepSeekProvider
from app.modules.evaluation.contracts import EvaluationInput, EvaluationOutput
from app.modules.experiment.contracts import ExperimentInput, ExperimentOutput, RankICSource
from app.modules.hypothesis.contracts import HypothesisInput, HypothesisOutput
from app.modules.hypothesis.llm import HypothesisBlockedError, LLMHypothesis
from app.modules.preparation.contracts import PreparationInput, PreparationOutput, PreparationSettings
from app.modules.preparation.settings import merge_experiment_settings
from app.modules.reflection.contracts import ReflectionInput, ReflectionOutput
from app.modules.reflection.llm import LLMReflection
from app.services.compute_queue import validate_trial_settings

from .basic_check import basic_check
from .walk_forward import DEFAULT_RULE
from .block_bootstrap import BootstrapConfig
from .diagnosis import DiagnosisInput, DiagnosisOutput, diagnose
from .rank_ic_artifact import read_daily_rank_ic
from .capabilities import Capability, Registry, Result, recorder_files, require_types, run_worker, verify_output
from .contracts import EmptyInput, ResearchError
from .report_evidence import risk_evidence
from .report import ReportInput, ReportOutput, generate_report


class HypothesisOptions(Contract):
    research_request: str | None = Field(default=None, min_length=1, max_length=4000)
    experiment_settings_request: str = Field(default='', max_length=4000)
    revision_feedback: str = Field(default='', max_length=2000)


class PreparationOptions(Contract):
    settings: PreparationSettings | None = None


class IterationHandoff(Contract):
    reflection_id: str
    recheck_window: bool = Field(default=False, exclude_if=lambda value: not value)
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
    if output.decision == 'END':
        raise ResearchError('RESEARCH_ENDED', '本轮反思已决定结束研究')
    if not output.proposed_next_hypothesis.strip() or not output.next_factor_specifications:
        raise ResearchError('MISSING_NEXT_HYPOTHESIS', '反思尚未给出新的假设及可执行的 Qlib 表达式')
    settings = (source['metadata'].get('stage_input') or {}).get('experiment_settings')
    return IterationHandoff(recheck_window=output.decision == 'RECHECK_WINDOW', reflection_id=source['id'], completed_iteration=source['metadata']['iteration'],
                            next_hypothesis=(output.proposed_next_hypothesis + '\n待验证：' + output.validation_target
                                             if output.decision == 'NEW_FACTOR' else output.proposed_next_hypothesis), factors=output.next_factor_specifications,
                            settings=settings or None)


def require_ancestor(ancestor, child):
    expected, iteration = inherited(ancestor)
    meta = child['metadata']
    if (ancestor.get('session_id') != child.get('session_id') or meta.get('iteration') != iteration
            or any(meta['stage_lineage'].get(k) != v for k, v in expected.items())):
        raise ResearchError('INCOMPATIBLE_ARTIFACT', '产物与本轮研究分支、轮次或来源不匹配')


def committed_parent(action, child, stage):
    key = child['metadata']['stage_lineage'].get(stage)
    if not key or key not in child.get('input_artifact_ids', []):
        raise ResearchError('INCOMPATIBLE_ARTIFACT', '缺少本轮已完成阶段的直接引用：' + stage)
    artifact = action.lookup_artifact(key)
    if artifact['type'] != 'Stage' + stage.title() or artifact['quality'] != 'verified':
        raise ResearchError('INCOMPATIBLE_ARTIFACT', '所引用的阶段未成功完成')
    require_ancestor(artifact, child)
    return artifact


def completed_reflection(action, source):
    # Older reflections and handoffs could be committed without a report.
    reflection = committed_parent(action, source, 'reflection') if source['type'] == 'StageIteration' else source
    report = committed_parent(action, reflection, 'report')
    evaluation = committed_parent(action, report, 'evaluation')
    validate_analysis_report(action, evaluation, report)
    handoff = handoff_from_reflection(reflection)
    if source['type'] == 'StageIteration' and IterationHandoff.model_validate(source['content']) != handoff:
        raise ResearchError('INCOMPATIBLE_ARTIFACT', '交接内容与来源反思不匹配')
    return handoff


def hypothesis_preflight(action, params):
    require_types(action, ('StageReflection', 'StageIteration'), minimum=0)
    source = action.artifacts[0] if action.artifacts else None
    handoff = None
    if source:
        handoff = completed_reflection(action, source)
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
        if handoff.recheck_window:
            context['recheck_window'] = True
        if handoff.settings:
            context['previous_settings'] = handoff.settings.model_dump(mode='json')
        lineage['previous_reflection'] = handoff.reflection_id
        if source['type'] == 'StageIteration':
            lineage['previous_iteration'] = source['id']
    record_input(action, HypothesisInput(research_request=request, context=context,
                                         experiment_settings_request=params.experiment_settings_request,
                                         iteration_id=f'iteration-{iteration}'), lineage, iteration)


def reserve_test_window(action, settings):
    holdout = {'start': str(settings.test_start), 'end': str(settings.test_end)}
    if action.session.get('holdout') and action.session['holdout'] != holdout:
        raise ResearchError('DATA_LEAKAGE_RISK', '当前会话的最终测试期已冻结')
    action.metadata.update(holdout=holdout, window={'start': str(settings.valid_start), 'end': str(settings.valid_end)})


def preparation_preflight(action, params):
    require_types(action, ('StageHypothesis',))
    artifact, = action.artifacts
    market = action.session['market']
    hypothesis = checked_hypothesis(HypothesisOutput.model_validate(artifact['content']), market)
    default = PreparationSettings(asset_type=market, market='main_dev' if market == 'future' else 'test250')
    prior = artifact['metadata']['stage_input'].get('context', {}).get('previous_settings')
    settings = merge_experiment_settings(prior or default.model_dump(mode='json'), hypothesis.experiment_settings)
    overrides = params.settings.model_dump(mode='json', exclude_unset=True) if params.settings else {}
    if overrides.get('baseline_factors') is not None:
        raise ResearchError('INVALID_FACTOR_POOL', '请引用因子库中的因子 ID，基准因子定义由系统加载')
    settings = PreparationSettings.model_validate({**settings, **overrides})
    if artifact['metadata']['stage_input'].get('context', {}).get('recheck_window'):
        if not prior or (str(settings.valid_start), str(settings.valid_end)) == (prior['valid_start'], prior['valid_end']):
            raise ResearchError('NEW_WINDOW_REQUIRED', '复核原公式需要选择不同的开发验证窗口')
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
    reserve_test_window(action, settings)
    record_input(action, PreparationInput(hypothesis=hypothesis, settings=settings, research_validation_only=True), lineage, iteration)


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
    reserve_test_window(action, preparation.settings)
    record_input(action, ExperimentInput(research_validation_only=True, preparation=preparation,
                                         rank_ic_source=RankICSource(session_id=action.session['id'], stage_lineage=lineage), factor_specifications=hypothesis.factor_specifications,
                                         run_id=action.proposal_id, iteration_id=f'iteration-{iteration}'), lineage, iteration)


def evaluation_preflight(action, params):
    require_types(action, ('StageExperiment',))
    artifact, = action.artifacts
    experiment = ExperimentOutput.model_validate(artifact['content'])
    if experiment.execution_status != 'COMPLETED' or not has_both_groups(experiment.group_results):
        raise ResearchError('INCOMPATIBLE_ARTIFACT', '评估需要两组都已完成的实验结果')
    if experiment.training_metadata.get('prediction_split') != 'validation':
        raise ResearchError('DATA_LEAKAGE_RISK', '开发评估需要验证期预测，请用本轮准备结果重新执行实验')
    lineage, iteration = inherited(artifact)
    record_input(action, EvaluationInput(experiment=experiment), lineage, iteration)
    # Preserve existing approval snapshots. Every newly proposed evaluation freezes
    # the current rule, including new rounds in studies created before this release.
    rule = DEFAULT_RULE.model_dump() if action.frozen is None else action.frozen.get('rolling_rule')
    if rule is not None:
        action.metadata['rolling_rule'] = rule


def diagnosis_preflight(action, params):
    require_types(action, ('StageEvaluation', 'StageExperiment'), minimum=2, maximum=2)
    artifacts = {a['type']: a for a in action.artifacts}
    if set(artifacts) != {'StageEvaluation', 'StageExperiment'}:
        raise ResearchError('INCOMPATIBLE_ARTIFACT', '诊断需要本轮评估及其来源实验各一份')
    evaluated, experiment = artifacts['StageEvaluation'], artifacts['StageExperiment']
    lineage, iteration = inherited(evaluated)
    evaluation = EvaluationOutput.model_validate(evaluated['content'])
    check = evaluation.metadata.get('basic_check') or {}
    if (evaluation.evaluation_status != 'COMPLETED' or check.get('status') != 'needs_diagnosis'
            or not check.get('triggers') or check.get('evaluation_window', {}).get('split') != 'validation'):
        raise ResearchError('INCOMPATIBLE_ARTIFACT', '此评估没有触发开发期异常诊断')
    if lineage.get('experiment') != experiment['id'] or check.get('experiment_artifact_id') != experiment['id']:
        raise ResearchError('INCOMPATIBLE_ARTIFACT', '诊断的逐日明细与评估来自不同实验')
    require_ancestor(experiment, evaluated)
    factors = experiment['metadata']['stage_input']['factor_specifications']
    record_input(action, DiagnosisInput(evaluation_id=evaluated['id'], experiment_id=experiment['id'],
                                        basic_check=check, config=params,
                                        factor_ids=[f['factor_id'] for f in factors]), lineage, iteration)


async def run_diagnosis(action, params):
    inp = DiagnosisInput.model_validate(action.metadata['stage_input'])
    experiment = next(a for a in action.artifacts if a['type'] == 'StageExperiment')
    daily = await asyncio.to_thread(read_daily_rank_ic, experiment)
    try:
        output = await diagnose(inp, daily, gateway(action), action.context)
    except DeepSeekError as exc:
        raise ResearchError('MODEL_STAGE_FAILED', str(exc), retryable=True) from None
    return Result(output, evidence={'evaluation_id': inp.evaluation_id, 'reading': output.reading,
                                    'interval': output.interval.model_dump()})


def check_diagnosis(evaluated, source):
    require_ancestor(evaluated, source)
    diagnosis = DiagnosisOutput.model_validate(source['content'])
    if (diagnosis.evaluation_id != evaluated['id']
            or diagnosis.experiment_id != evaluated['metadata']['stage_lineage'].get('experiment')):
        raise ResearchError('INCOMPATIBLE_ARTIFACT', '诊断与本轮评估不匹配')
    return {'artifact_id': source['id'], **diagnosis.model_dump(mode='json')}


def require_check(metadata, diagnosis):
    if rolling := metadata.get('walk_forward'):
        if rolling['status'] != 'passed' or diagnosis:
            raise ResearchError('ROLLING_VALIDATION_REQUIRED', '本轮滚动验证尚未放行，无法继续。')
        return
    if (metadata.get('evaluation_window') or {}).get('split') != 'validation':
        return
    status = (metadata.get('basic_check') or {}).get('status')
    if status not in ('routine', 'needs_diagnosis', 'insufficient_evidence'):
        raise ResearchError('MISSING_BASIC_CHECK', '开发评估缺少基础检查，请重新评估本轮实验')
    if status == 'needs_diagnosis' and not diagnosis:
        raise ResearchError('DIAGNOSIS_REQUIRED', '基础检查触发异常，请先完成并引用本轮评估的诊断')


def validate_analysis_report(action, evaluated, report):
    require_ancestor(evaluated, report)
    stored = ReportOutput.model_validate(report['content'])
    metadata = evaluated['content']['metadata']
    if (stored.evaluation_id != evaluated['id'] or stored.window_role != 'validation'
            or (metadata.get('evaluation_window') or {}).get('split') != 'validation'):
        raise ResearchError('INCOMPATIBLE_ARTIFACT', '开发反思需要本轮验证期分析报告')
    require_check(metadata, stored.diagnosis)
    if stored.diagnosis:
        source = committed_parent(action, report, 'diagnosis')
        if stored.diagnosis != check_diagnosis(evaluated, source):
            raise ResearchError('INCOMPATIBLE_ARTIFACT', '报告与诊断来源不匹配')
    return stored


def report_preflight(action, params):
    require_types(action, ('StageEvaluation', 'StageDiagnosis'), maximum=2)
    artifacts = {a['type']: a for a in action.artifacts}
    if 'StageEvaluation' not in artifacts or len(artifacts) != len(action.artifacts):
        raise ResearchError('INCOMPATIBLE_ARTIFACT', '报告需要一份评估，可附该评估的诊断')
    artifact = artifacts['StageEvaluation']
    evaluation = EvaluationOutput.model_validate(artifact['content'])
    if evaluation.evaluation_status != 'COMPLETED' or not has_both_groups(evaluation.groups):
        raise ResearchError('INCOMPATIBLE_ARTIFACT', '报告需要两组都已完成的评估结果')
    groups = {item['group']: item['metrics'] for item in evaluation.groups}
    window = evaluation.metadata.get('evaluation_window')
    if window is None:
        # Older evaluation workers recorded the test interval in evaluation metadata.
        start, end = evaluation.metadata.get('test_start'), evaluation.metadata.get('test_end')
        if not start or not end:
            raise ResearchError('INCOMPATIBLE_ARTIFACT', '历史评估缺少实际使用的测试区间')
        window = {'split': 'test', 'start': start, 'end': end}
    lineage, iteration = inherited(artifact)
    diagnosis = check_diagnosis(artifact, artifacts['StageDiagnosis']) if 'StageDiagnosis' in artifacts else None
    require_check(evaluation.metadata, diagnosis)
    check = evaluation.metadata.get('basic_check') if window['split'] == 'validation' else None
    if not any(value is not None for group in groups.values() for value in group.values()):
        if not check or check['status'] != 'insufficient_evidence':
            raise ResearchError('INSUFFICIENT_COVERAGE', '回测没有可分析的指标')
    if diagnosis:
        lineage['diagnosis'] = diagnosis['artifact_id']
    record_input(action, ReportInput(evaluation_id=artifact['id'], market=action.session['market'],
                                    window_role=window['split'], test_window=f"{window['start']} 至 {window['end']}",
                                    diagnosis=diagnosis, basic_check=check, walk_forward=evaluation.metadata.get('walk_forward'),
                                    warnings=evaluation.warnings, **groups), lineage, iteration)


def reflection_preflight(action, params):
    if action.artifacts and not any(a['type'] == 'StageReport' for a in action.artifacts):
        raise ResearchError('REPORT_REQUIRED', '反思需要先完成并引用本轮验证期分析报告')
    require_types(action, ('StageHypothesis', 'StageEvaluation', 'StageReport', 'StageDiagnosis'), minimum=3, maximum=4)
    artifacts = {artifact['type']: artifact for artifact in action.artifacts}
    if len(artifacts) != len(action.artifacts) or not {'StageHypothesis', 'StageEvaluation', 'StageReport'} <= artifacts.keys():
        raise ResearchError('INCOMPATIBLE_ARTIFACT', '反思需要本轮假设、验证期评估和已完成的分析报告各一份')
    evaluated = artifacts['StageEvaluation']
    source = artifacts['StageHypothesis']
    lineage, iteration = inherited(evaluated)
    require_ancestor(source, evaluated)
    report = artifacts['StageReport']
    stored_report = validate_analysis_report(action, evaluated, report)
    diagnosis = stored_report.diagnosis
    if 'StageDiagnosis' in artifacts and check_diagnosis(evaluated, artifacts['StageDiagnosis']) != diagnosis:
        raise ResearchError('INCOMPATIBLE_ARTIFACT', '报告与反思选择了不同的诊断')
    if diagnosis:
        lineage['diagnosis'] = diagnosis['artifact_id']
    lineage['report'] = report['id']
    hypothesis = HypothesisOutput.model_validate(source['content'])
    evaluation = EvaluationOutput.model_validate(evaluated['content'])
    if evaluation.evaluation_status != 'COMPLETED' or not has_both_groups(evaluation.groups):
        raise ResearchError('INCOMPATIBLE_ARTIFACT', '反思需要两组都已完成的评估结果')
    if evaluation.metadata.get('evaluation_window', {}).get('split') != 'validation':
        raise ResearchError('DATA_LEAKAGE_RISK', '开发反思需要本轮验证期评估')
    experiment = EvaluationInput.model_validate(evaluated['metadata']['stage_input']).experiment
    source_check = evaluation.metadata.get('basic_check')
    if stored_report.basic_check is not None and stored_report.basic_check != source_check:
        raise ResearchError('INCOMPATIBLE_ARTIFACT', '报告的基础检查与本轮评估不一致')
    risk = risk_evidence(evaluated['id'], source_check, diagnosis, evaluation.metadata.get('walk_forward'))
    if stored_report.risk_evidence is not None and stored_report.risk_evidence != risk:
        raise ResearchError('INCOMPATIBLE_ARTIFACT', '报告风险证据与本轮评估或诊断不一致')
    evaluation.metadata['analysis_report'] = {'artifact_id': report['id'], 'summary': stored_report.summary,
                                              'risk_evidence': stored_report.risk_evidence or risk,
                                              'findings': [f.model_dump() for f in stored_report.findings],
                                              'limitations': stored_report.limitations}
    if diagnosis:
        evaluation.metadata['overfitting_diagnosis'] = diagnosis
    record_input(action, ReflectionInput(evaluation=evaluation, factors=hypothesis.factor_specifications,
                                        hypothesis=hypothesis, experiment_settings=experiment.training_metadata['settings']),
                 lineage, iteration)


def iteration_preflight(action, params):
    require_types(action, ('StageReflection',))
    source, = action.artifacts
    handoff = completed_reflection(action, source)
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
        raise ResearchError('HYPOTHESIS_BLOCKED', str(exc)) from None
    except DeepSeekError as exc:
        raise ResearchError('MODEL_STAGE_FAILED', str(exc), retryable=True) from None
    checked_hypothesis(output, action.session['market'])
    return Result(output, evidence={'hypothesis': output.hypothesis_description, 'factors': len(output.factor_specifications)})


async def run_preparation(action, params):
    output = PreparationOutput.model_validate(await run_worker('prepare', action, {
        'input': action.metadata['stage_input'], 'context': action.context.model_dump(mode='json'),
    }))
    if output.status != 'READY':
        reasons = [f'{item.name}：{item.detail}' for item in output.requirements if item.status != 'READY']
        reasons += [f'{item.name}：{item.detail}' for item in output.factors if item.status != 'READY']
        detail = '；'.join(dict.fromkeys(reasons))[:600] or output.data_detail or output.model_detail
        return Result(output, error=ResearchError('PREPARATION_BLOCKED', detail or '实验准备未就绪'))
    return Result(output, evidence={'status': output.status, 'data_status': output.data_status})


async def run_experiment(action, params):
    inp = ExperimentInput.model_validate(action.metadata['stage_input'])
    output = await QlibExperimentBackend(action.events).execute(inp, action.context)
    if (output.execution_status != 'COMPLETED' or not has_both_groups(output.group_results)
            or output.training_metadata.get('settings') != inp.preparation.settings.model_dump(mode='json')):
        raise ResearchError('OUTPUT_VALIDATION_FAILED', '实验结果须包含使用已批准设置完成的对照组和实验组')
    files = recorder_files(output.group_results, ('model.pkl', 'dataset_config.pkl', 'pred.pkl', 'label.pkl'))
    owner = next(group for group in output.group_results if group['group'] == 'experiment')
    detail, = recorder_files([owner], [RANK_IC_FILE])
    files.append(detail)
    output.training_metadata['daily_rank_ic'] = {
        'status': 'available', 'filename': RANK_IC_FILE, 'recorder_id': owner['recorder_id'],
    }
    return Result(output, files, {'groups': output.group_results})


async def run_evaluation(action, params):
    inp = EvaluationInput.model_validate(action.metadata['stage_input'])
    output = await QlibEvaluationBackend(action.events, isolate_recorder=True).execute(inp, action.context)
    if output.evaluation_status != 'COMPLETED' or not has_both_groups(output.groups):
        raise ResearchError('OUTPUT_VALIDATION_FAILED', '评估结果须包含对照组与实验组')
    source = inp.experiment.training_metadata.get('daily_rank_ic', {
        'status': 'unavailable', 'reason': 'experiment_has_no_daily_rank_ic',
    })
    output.metadata['daily_rank_ic'] = {**source, 'experiment_artifact_id': action.artifacts[0]['id']}
    if 'rolling_rule' in action.metadata:
        output.metadata['walk_forward'] = dict(status='queued', current=0, windows=[], seed=42,
            attempt=1, rule=action.metadata['rolling_rule'], experiment_id=action.artifacts[0]['id'])
    else:
        daily = await asyncio.to_thread(read_daily_rank_ic, action.artifacts[0])
        output.metadata['basic_check'] = basic_check(daily, output)
    path = CHARTS_ROOT / action.context.run_id / f'{action.context.iteration_id}.json'
    return Result(output, [path], {group['group']: group['metrics'] for group in output.groups})


async def run_reflection(action, params):
    inp = ReflectionInput.model_validate(action.metadata['stage_input'])
    try:
        output = await LLMReflection(gateway(action)).execute(inp, action.context)
    except DeepSeekError as exc:
        raise ResearchError('MODEL_STAGE_FAILED', str(exc), retryable=True) from None
    report = inp.evaluation.metadata['analysis_report']
    output.limitations = list(dict.fromkeys([*output.limitations, *report['limitations']]))
    return Result(output, evidence={'report_id': report['artifact_id'], 'assessment': output.hypothesis_assessment,
                                    'decision': output.decision, 'rationale': output.rationale,
                                    'validation_target': output.validation_target})


async def run_report(action, params):
    inp = ReportInput.model_validate(action.metadata['stage_input'])
    try:
        output = await generate_report(gateway(action), inp, action.context)
    except DeepSeekError as exc:
        raise ResearchError('MODEL_STAGE_FAILED', str(exc), retryable=True) from None
    return Result(output, evidence={'evaluation_id': inp.evaluation_id, 'risk_evidence': output.risk_evidence, 'metrics': [item.metric for item in output.findings]})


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
        ('evaluation', '结果评估：引用一份 StageExperiment。在开发验证区间回测，新研究自动执行滚动验证；parameters 为 {}。',
         EmptyInput, EvaluationInput, EvaluationOutput, evaluation_preflight, run_evaluation, True, False),
        ('diagnosis', '过拟合风险诊断：仅用于旧版基础检查触发异常的 StageEvaluation 及其来源 StageExperiment，parameters 默认为 {}。',
         BootstrapConfig, DiagnosisInput, DiagnosisOutput, diagnosis_preflight, run_diagnosis, False, True),
        ('report', '分析报告：引用一份 StageEvaluation，新研究须经滚动验证放行，旧版异常评估须附 StageDiagnosis，分析对照、实验两组指标；parameters 为 {}。',
         EmptyInput, ReportInput, ReportOutput, report_preflight, run_report, False, True),
        ('reflection', '研究反思：引用同一分支上的 StageEvaluation 及 StageHypothesis 各一份，必须同时引用该评估的 StageReport，报告内的诊断会随报告进入反思；parameters 为 {}。',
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
        if session['status'] == 'stopped':
            runtime._active(records)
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
