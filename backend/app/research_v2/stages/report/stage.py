from ...capabilities import Result, require_types
from ...contracts import EmptyInput, ResearchError
from pydantic import RootModel
from ...report import AnalysisBundle, AnalysisSection
from ...report import ReportInput, ReportOutput, generate_report
from ..common import gateway, has_both_groups, inherited, record_input
from ..definition import define_stage
from app.llm.providers.deepseek import DeepSeekError
from app.modules.evaluation.contracts import EvaluationInput, EvaluationOutput
from app.modules.preparation.contracts import PreparationSettings


class StageReportInput(RootModel[ReportInput | AnalysisBundle]):
    pass


class StageReportOutput(RootModel[ReportOutput | AnalysisBundle]):
    pass


def completed_evaluation(artifact):
    evaluation = EvaluationOutput.model_validate(artifact['content'])
    if evaluation.evaluation_status != 'COMPLETED' or not has_both_groups(evaluation.groups):
        raise ResearchError('INCOMPATIBLE_ARTIFACT', '报告需要两组都已完成的模型回测')
    return evaluation


def prepare_analysis_bundle(action):
    require_types(action, ('StageReport', 'StageEvaluation'), minimum=1, maximum=20)
    first = action.artifacts[0]
    lineage, iteration = inherited(first)
    hypothesis = lineage.get('hypothesis')
    if not hypothesis:
        raise ResearchError('INCOMPATIBLE_ARTIFACT', '分析结果缺少可核查的上游输入')
    sections = []
    for artifact in action.artifacts:
        meta = artifact['metadata']
        if (meta['stage_lineage'].get('hypothesis') != hypothesis or meta['iteration'] != iteration):
            raise ResearchError('INCOMPATIBLE_ARTIFACT', '汇总报告需要同一轮、同一假设的分析结果')
        if artifact['type'] == 'StageEvaluation':
            completed_evaluation(artifact)
        sections.append(AnalysisSection(artifact_id=artifact['id'], stage=artifact['type'],
                                        observations=artifact['content']))
    record_input(action, AnalysisBundle(hypothesis_id=hypothesis, sections=sections),
                 dict(first['metadata']['stage_lineage']), iteration)
    if 'research_settings' in first['metadata']:
        action.metadata['research_settings'] = first['metadata']['research_settings']


def report_preflight(action, params):
    if len(action.artifacts) > 1 or any(item['type'] == 'StageReport' for item in action.artifacts):
        prepare_analysis_bundle(action)
        return
    require_types(action, ('StageEvaluation',))
    artifact, = action.artifacts
    evaluation = completed_evaluation(artifact)
    groups = {item['group']: item['metrics'] for item in evaluation.groups}
    if not any(value is not None for group in groups.values() for value in group.values()):
        raise ResearchError('INSUFFICIENT_COVERAGE', '回测没有可分析的指标')
    experiment = EvaluationInput.model_validate(artifact['metadata']['stage_input']).experiment
    settings = PreparationSettings.model_validate(experiment.training_metadata['settings'])
    lineage, iteration = inherited(artifact)
    record_input(action, ReportInput(evaluation_id=artifact['id'], market=action.session['market'],
                                    test_window=f'{settings.test_start} 至 {settings.test_end}',
                                    warnings=evaluation.warnings, **groups), lineage, iteration)


async def run_report(action, params):
    if 'sections' in action.metadata['stage_input']:
        return aggregate_result(action.metadata['stage_input'])
    inp = ReportInput.model_validate(action.metadata['stage_input'])
    try:
        output = await generate_report(gateway(action), inp, action.context)
    except DeepSeekError as exc:
        raise ResearchError('MODEL_STAGE_FAILED', str(exc), retryable=True) from None
    return Result(output, evidence={'evaluation_id': inp.evaluation_id, 'metrics': [item.metric for item in output.findings]})


def aggregate_result(payload):
    bundle = AnalysisBundle.model_validate(payload)
    return Result(bundle, evidence={'analysis_ids': [section.artifact_id for section in bundle.sections]})


stage = define_stage(
    __file__, description='汇总同轮同假设的 StageEvaluation 和 StageReport，允许单独或组合引用。保留各结果及其产物 ID。',
    parameters=EmptyInput, module_input=StageReportInput, output=StageReportOutput,
    preflight=report_preflight, execute=run_report, worker=False,
)
