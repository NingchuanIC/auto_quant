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
    research_direction: str = Field(default='', max_length=500, exclude_if=lambda value: not value,
                                    description='Optional change of research direction using validation evidence.')

    @field_validator('mode', mode='before')
    @classmethod
    def normalize_blank_mode(cls, value):
        if isinstance(value, str) and not value.strip():
            return None
        return value


def reflection_preflight(action, params):
    require_types(action, ('StageHypothesis', 'StageEvaluation', 'StageReport'), minimum=2, maximum=12)
    hypotheses = [item for item in action.artifacts if item['type'] == 'StageHypothesis']
    evaluations = [item for item in action.artifacts if item['type'] == 'StageEvaluation']
    reports = [item for item in action.artifacts if item['type'] == 'StageReport']
    if len(hypotheses) != 1 or len(evaluations) > 1 or (not evaluations and not reports):
        raise ResearchError('INCOMPATIBLE_ARTIFACT', '反思需要本轮唯一的假设与可核查证据。')
    source = hypotheses[0]
    evaluated = evaluations[0] if evaluations else None
    evaluation = None
    if evaluated:
        evaluation = EvaluationOutput.model_validate(evaluated['content'])
        if evaluation.evaluation_status != 'COMPLETED' or not has_both_groups(evaluation.groups):
            raise ResearchError('INCOMPATIBLE_ARTIFACT', '反思需要两组都已完成的评估结果。')
        experiment = EvaluationInput.model_validate(evaluated['metadata']['stage_input']).experiment
        lineage, iteration = inherited(evaluated)
        settings = experiment.training_metadata['settings']
    else:
        first_report = reports[0]
        lineage, iteration = inherited(first_report)
        settings = first_report['metadata'].get('research_settings') or settings_from_hypothesis(
            source, HypothesisOutput.model_validate(source['content']), action.session['market'])
    if lineage.get('hypothesis') != source['id'] or iteration != source['metadata']['iteration']:
        raise ResearchError('INCOMPATIBLE_ARTIFACT', '证据与假设来自不同研究分支或不同轮次。')

    observations = []
    validation_diagnostics = []

    def _collect_walk_or_validation_diag(artifact_id: str, content: dict) -> None:
        if content.get('method_id') == 'walk_forward':
            walk = WalkForwardReport.model_validate(content)
            validation_diagnostics.append({
                'report_id': artifact_id,
                **walk.model_dump(mode='json', include={'development_window', 'windows', 'valid_windows', 'rule'}),
            })
        elif content.get('split') == 'validation' and content.get('sample_purpose') == 'iteration':
            entry = {
                'report_id': artifact_id,
                'summary': content.get('summary'),
                'method': content.get('method'),
                'status': content.get('status'),
            }
            for extra_key in ('method_id', 'comparison', 'verdict', 'p_value', 'exposures'):
                if extra_key in content and content[extra_key] is not None:
                    entry[extra_key] = content[extra_key]
            if isinstance(content.get('comparisons'), list):
                entry['comparisons'] = [
                    {
                        k: item.get(k)
                        for k in ('factor', 'before', 'after', 'ic_delta', 'rank_ic_delta', 'mean_explained_variance')
                        if isinstance(item, dict) and k in item
                    }
                    for item in content['comparisons'][:5]
                ]
            validation_diagnostics.append(entry)

    for report in reports:
        rmeta = report.get('metadata') or {}
        if (rmeta.get('stage_lineage') or {}).get('hypothesis') != source['id'] or rmeta.get('iteration') != iteration:
            raise ResearchError('INCOMPATIBLE_ARTIFACT', '报告与评估或假设来自不同研究分支')
        rcontent = report['content']
        if isinstance(rcontent, dict) and 'sections' in rcontent:
            bundle = AnalysisBundle.model_validate(rcontent)
            if bundle.hypothesis_id != source['id']:
                raise ResearchError('INCOMPATIBLE_ARTIFACT', '汇总报告须与本轮假设配对使用')
            for section in bundle.sections:
                observations.append(section.model_dump(mode='json'))
                if section.stage == 'StageReport' and isinstance(section.observations, dict):
                    _collect_walk_or_validation_diag(section.artifact_id, section.observations)
        elif isinstance(rcontent, dict) and 'findings' in rcontent and 'evaluation_id' in rcontent:
            parsed_report = ReportOutput.model_validate(rcontent)
            if not evaluated or parsed_report.evaluation_id != evaluated['id']:
                raise ResearchError('INCOMPATIBLE_ARTIFACT', '报告与评估来自不同研究分支')
            if len(reports) > 1:
                observations.append({'artifact_id': report['id'], 'stage': 'StageReport', 'observations': rcontent})
        else:
            observations.append({'artifact_id': report['id'], 'stage': 'StageReport', 'observations': rcontent})
            if isinstance(rcontent, dict):
                _collect_walk_or_validation_diag(report['id'], rcontent)
        lineage['report'] = report['id']

    hypothesis = HypothesisOutput.model_validate(source['content'])
    inputs = dict(evaluation=evaluation, factors=hypothesis.factor_specifications,
                  hypothesis=hypothesis, experiment_settings=settings, experiment_history=validation_diagnostics)
    if action.frozen is None or 'review_request' in action.frozen['stage_input']:
        if action.frozen is not None:
            resolved_mode = action.frozen['stage_input'].get('mode')
        else:
            resolved_mode = params.mode
            max_iters = action.session.get('maximum_iterations')
            if (
                resolved_mode is None
                and action.session.get('approval_mode') == 'auto'
                and isinstance(max_iters, int)
                and iteration < max_iters
            ):
                resolved_mode = 'propose_followup'
        question = action.research_question
        if params.research_direction:
            question += '\n新研究方向：' + params.research_direction
        inp = RegisteredReflectionInput(**inputs, aggregate_sections=observations, review_request=question, mode=resolved_mode)
    else:
        inp = ReflectionInput(**inputs)
    record_input(action, inp, lineage, iteration)


def approve_reflection(action, params, records):
    if records.items('seed_specification'):
        action.metadata['tracks_seed'] = True
    stage_input = action.metadata.get('stage_input')
    if not isinstance(stage_input, dict) or 'review_request' not in stage_input:
        return
    if action.frozen is not None:
        if 'prior_expressions' in action.frozen['stage_input']:
            stage_input['prior_expressions'] = action.frozen['stage_input']['prior_expressions']
        else:
            stage_input.pop('prior_expressions', None)
        return
    seen: list[str] = []
    for artifact in records.items('artifact'):
        if artifact.get('type') == 'StageHypothesis' and artifact.get('quality') == 'verified':
            for factor in (artifact.get('content') or {}).get('factor_specifications') or []:
                expr = factor.get('qlib_expression')
                if isinstance(expr, str) and expr.strip() and expr not in seen:
                    seen.append(expr)
    stage_input['prior_expressions'] = seen


async def run_reflection(action, params):
    payload = action.metadata['stage_input']
    schema = RegisteredReflectionInput if 'review_request' in payload else ReflectionInput
    inp = schema.model_validate(payload)
    try:
        output = await LLMReflection(gateway(action), isolate_holdout=True).execute(inp, action.context)
    except DeepSeekError as exc:
        raise ResearchError('MODEL_STAGE_FAILED', str(exc), reason=exc.reason, retryable=True) from None
    if action.metadata.get('tracks_seed'):
        for candidate in output.next_factor_specifications:
            candidate.submission_role = 'derived_candidate'
    return Result(output, evidence={'assessment': output.hypothesis_assessment, 'decision': output.decision,
                                    'rationale': output.rationale, 'limitations': output.limitations})


stage = define_stage(
    __file__, description='依据本轮假设、模型回测或聚合报告进行反思，并决定是否提出下轮方案。',
    parameters=ReflectionOptions, module_input=RegisteredReflectionInput, output=ReflectionOutput,
    preflight=reflection_preflight, execute=run_reflection, worker=False, approval_check=approve_reflection,
)
