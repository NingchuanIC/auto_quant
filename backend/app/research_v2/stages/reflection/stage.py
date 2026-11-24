from ...capabilities import Result, require_types
from ...contracts import ResearchError
from ...report import AnalysisBundle, ReportOutput
from ..common import settings_from_hypothesis
from ..common import gateway, has_both_groups, inherited, record_input
from ..definition import define_stage
from ..walk_forward.stage import WalkForwardReport
from app.contracts.base import Contract
from app.llm.providers.deepseek import DeepSeekError
from app.modules.evaluation.contracts import EvaluationInput, EvaluationOutput
from app.modules.hypothesis.contracts import HypothesisOutput
from app.modules.reflection.contracts import (
    ReflectionInput,
    ReflectionMode,
    ReflectionOutput,
    RegisteredReflectionInput,
)
from app.modules.reflection.llm import LLMReflection
from pydantic import Field, field_validator


class ReflectionOptions(Contract):
    mode: ReflectionMode | None = Field(
        default=None,
        description="Optional review scope: 'assessment_only' or 'propose_followup'. Omit or pass null to let the reviewer decide.",
    )

    @field_validator('mode', mode='before')
    @classmethod
    def normalize_blank_mode(cls, value):
        if isinstance(value, str) and not value.strip():
            return None
        return value


def reflection_preflight(action, params):
    require_types(action, ('StageHypothesis', 'StageEvaluation', 'StageReport'), minimum=2, maximum=3)
    artifacts = {item['type']: item for item in action.artifacts}
    source = artifacts.get('StageHypothesis')
    evaluated = artifacts.get('StageEvaluation')
    if len(artifacts) != len(action.artifacts) or source is None:
        raise ResearchError('INCOMPATIBLE_ARTIFACT', '反思需要本轮唯一的假设与可核查证据。')
    report = artifacts.get('StageReport')
    bundle = AnalysisBundle.model_validate(report['content']) if report and 'sections' in report['content'] else None
    evaluation = None
    if evaluated:
        evaluation = EvaluationOutput.model_validate(evaluated['content'])
        if evaluation.evaluation_status != 'COMPLETED' or not has_both_groups(evaluation.groups):
            raise ResearchError('INCOMPATIBLE_ARTIFACT', '反思需要两组都已完成的评估结果。')
        experiment = EvaluationInput.model_validate(evaluated['metadata']['stage_input']).experiment
        lineage, iteration = inherited(evaluated)
        settings = experiment.training_metadata['settings']
    elif bundle and len(action.artifacts) == 2 and bundle.hypothesis_id == source['id']:
        lineage, iteration = inherited(report)
        settings = report['metadata'].get('research_settings') or settings_from_hypothesis(
            source, HypothesisOutput.model_validate(source['content']), action.session['market'])
    else:
        raise ResearchError('INCOMPATIBLE_ARTIFACT', '需要同源的模型回测或聚合报告。')
    if lineage.get('hypothesis') != source['id']:
        raise ResearchError('INCOMPATIBLE_ARTIFACT', '证据与假设来自不同研究分支。')
    observations = []
    validation_diagnostics = []
    if bundle:
        if (bundle.hypothesis_id != source['id'] or report['metadata']['stage_lineage'].get('hypothesis') != source['id']
                or report['metadata']['iteration'] != iteration or iteration != source['metadata']['iteration']):
            raise ResearchError('INCOMPATIBLE_ARTIFACT', '汇总报告须与本轮假设配对使用')
        lineage['report'] = report['id']
        observations = [section.model_dump(mode='json') for section in bundle.sections]
        for section in bundle.sections:
            if section.stage == 'StageReport' and section.observations.get('method_id') == 'walk_forward':
                walk = WalkForwardReport.model_validate(section.observations)
                # Keep the observed test metrics and their interpretation out of the next-factor prompt.
                validation_diagnostics.append({
                    'report_id': section.artifact_id,
                    **walk.model_dump(mode='json', include={'development_window', 'windows', 'valid_windows', 'rule'}),
                })
    elif report:
        if not evaluated or ReportOutput.model_validate(report['content']).evaluation_id != evaluated['id']:
            raise ResearchError('INCOMPATIBLE_ARTIFACT', '报告与评估来自不同研究分支')
        lineage['report'] = report['id']
    hypothesis = HypothesisOutput.model_validate(source['content'])
    inputs = dict(evaluation=evaluation, factors=hypothesis.factor_specifications,
                  hypothesis=hypothesis, experiment_settings=settings, experiment_history=validation_diagnostics)
    if action.frozen is None or 'review_request' in action.frozen['stage_input']:
        inp = RegisteredReflectionInput(**inputs, aggregate_sections=observations, review_request=action.research_question, mode=params.mode)
    else:
        inp = ReflectionInput(**inputs)
    record_input(action, inp, lineage, iteration)


async def run_reflection(action, params):
    payload = action.metadata['stage_input']
    schema = RegisteredReflectionInput if 'review_request' in payload else ReflectionInput
    inp = schema.model_validate(payload)
    try:
        output = await LLMReflection(gateway(action), isolate_holdout=True).execute(inp, action.context)
    except DeepSeekError as exc:
        raise ResearchError('MODEL_STAGE_FAILED', str(exc), retryable=True) from None
    return Result(output, evidence={'assessment': output.hypothesis_assessment, 'decision': output.decision,
                                    'rationale': output.rationale, 'limitations': output.limitations})


stage = define_stage(
    __file__, description='依据本轮假设、模型回测或聚合报告进行反思，并决定是否提出下轮方案。',
    parameters=ReflectionOptions, module_input=RegisteredReflectionInput, output=ReflectionOutput,
    preflight=reflection_preflight, execute=run_reflection, worker=False,
)
