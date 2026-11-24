from app.modules.preparation.contracts import PreparationSettings
from app.modules.preparation.settings import default_preparation_settings, merge_experiment_settings
from ..contracts import ResearchError
from app.contracts.base import Contract
from app.integrations.qlib.contracts import FactorSpecification
from app.integrations.qlib.expressions import UnsafeExpression, validate_expression
from app.llm.gateway import LLMGateway
from app.llm.providers.deepseek import DeepSeekProvider
from app.modules.reflection.contracts import ReflectionOutput
from pydantic import Field


class IterationHandoff(Contract):
    reflection_id: str
    completed_iteration: int = Field(ge=1)
    next_hypothesis: str = Field(min_length=1)
    factors: list[FactorSpecification] = Field(min_length=1)
    settings: PreparationSettings | None = None
    assessment: str | None = None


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
    if output.decision == 'ASSESSMENT_ONLY' or not output.proposed_next_hypothesis.strip() or not output.next_factor_specifications:
        raise ResearchError('MISSING_NEXT_HYPOTHESIS', '反思尚未给出新的假设及可执行的 Qlib 表达式')
    settings = (source['metadata'].get('stage_input') or {}).get('experiment_settings')
    return IterationHandoff(reflection_id=source['id'], completed_iteration=source['metadata']['iteration'],
                            next_hypothesis=output.proposed_next_hypothesis, factors=output.next_factor_specifications,
                            settings=settings or None, assessment=output.hypothesis_assessment)


def gateway(action):
    if not action.model_key:
        raise ResearchError('MISSING_MODEL_KEY', '此阶段需要 DeepSeek API Key', retryable=True)
    return LLMGateway(DeepSeekProvider(action.model_key), action.events)


def has_both_groups(groups):
    return len(groups) == 2 and {group.get('group') for group in groups} == {'control', 'experiment'}


def settings_from_hypothesis(artifact, hypothesis, market):
    defaults = default_preparation_settings(market, 'main_dev' if market == 'future' else 'test250')
    prior = artifact['metadata']['stage_input'].get('context', {}).get('previous_settings')
    return merge_experiment_settings(prior or defaults.model_dump(mode='json'), hypothesis.experiment_settings)
