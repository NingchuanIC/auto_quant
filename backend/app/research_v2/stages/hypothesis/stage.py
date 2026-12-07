from ...capabilities import Result, require_types
from ...contracts import ResearchError
from ...mode import ResearchMode
from ..common import (
    IterationHandoff,
    check_factor_expressions,
    checked_hypothesis,
    gateway,
    record_input,
)
from ..definition import define_stage
from app.contracts.base import Contract
from app.llm.providers.deepseek import DeepSeekError
from app.modules.hypothesis.contracts import HypothesisInput, HypothesisOutput
from app.modules.hypothesis.llm import HypothesisBlockedError, LLMHypothesis
from pydantic import Field


class HypothesisOptions(Contract):
    research_request: str | None = Field(
        default=None, min_length=1, max_length=4000,
        description='首轮研究问题或假设描述（保留用户原意；单标的时间序列 Qlib 表达式不支持无窗口截面 Rank($x)）。',
    )
    experiment_settings_request: str = Field(
        default='', max_length=4000,
        description='仅填写训练与数据切分设置（如 market、model、超参数、日期区间、label_horizon_days=1或5；系统5日标签固定为 Ref($close,-6)/Ref($close,-1)-1，无需手写标签公式，切勿放入候选因子公式或后续 stage.neutralization/evaluation 诊断计划）。默认可留空。',
    )
    revision_feedback: str = Field(default='', max_length=2000)
    proposed_interpretation: str | None = Field(default=None, max_length=4000, exclude_if=lambda value: value is None)


def hypothesis_preflight(action, params):
    require_types(action, ('StageIteration',), minimum=0)
    source = action.artifacts[0] if action.artifacts else None
    handoff = IterationHandoff.model_validate(source['content']) if source else None
    iteration = handoff.completed_iteration + 1 if handoff else 1
    request = handoff.next_hypothesis if handoff else (params.research_request or action.session['brief'])
    if not request or not request.strip():
        raise ResearchError('MISSING_HYPOTHESIS', '请先输入研究假设')
    context = {'asset_type': action.session['market'], 'require_executable_factors': iteration > 1}
    if params.proposed_interpretation and not handoff:
        context['proposed_interpretation'] = params.proposed_interpretation
    if params.revision_feedback:
        context['review_feedback'] = params.revision_feedback
    lineage = {}
    if handoff:
        check_factor_expressions(handoff.factors, action.session['market'])
        context['factor_constraints'] = [factor.model_dump(mode='json') for factor in handoff.factors]
        if handoff.settings:
            context['previous_settings'] = handoff.settings.model_dump(mode='json')
        lineage['previous_reflection'] = handoff.reflection_id
        lineage['previous_iteration'] = source['id']
    record_input(action, HypothesisInput(research_request=request, context=context,
                                         experiment_settings_request=params.experiment_settings_request,
                                         iteration_id=f'iteration-{iteration}'), lineage, iteration)


async def run_hypothesis(action, params):
    inp = HypothesisInput.model_validate(action.metadata['stage_input'])
    try:
        output = await LLMHypothesis(gateway(action)).execute(inp, action.context)
    except HypothesisBlockedError as exc:
        raise ResearchError('HYPOTHESIS_BLOCKED', str(exc), reason=exc.reason) from None
    except DeepSeekError as exc:
        raise ResearchError('MODEL_STAGE_FAILED', str(exc), reason=exc.reason, retryable=True) from None
    checked_hypothesis(output, action.session['market'])
    return Result(output, evidence={'hypothesis': output.hypothesis_description, 'factors': len(output.factor_specifications),
                                    'required_fields': sorted(set(output.required_variables)),
                                    'assumptions': output.assumptions,
                                    'expressions': [f.qlib_expression for f in output.factor_specifications]})


def approve_input(action, params, records):
    session = action.session
    frozen = action.frozen
    if not action.artifacts:
        previous = next((a for a in reversed(records.items('artifact'))
                         if a['type'] == 'StageHypothesis' and a['quality'] == 'verified'), None)
        if previous and frozen is None:
            executions = records.recent('execution', 1)
            latest = executions[0] if executions else {}
            proposal = records.get('proposal', latest['proposal_id']) if latest else {}
            lineage = proposal.get('preflight', {}).get('stage_lineage', {})
            reasons = {'INVALID_FACTOR_VALUES'}
            related = lineage.get('hypothesis') == previous['id']
            if session.get('research_mode') == ResearchMode.BUDGET_DRIVEN:
                reasons |= {'PREPARATION_BLOCKED', 'INVALID_FACTOR', 'EXECUTION_FAILED', 'OUTPUT_VALIDATION_FAILED'}
                if lineage.get('revised_hypothesis') == previous['id']:
                    reasons.add('HYPOTHESIS_BLOCKED')
                    related = True
            if (not params.revision_feedback or previous['metadata']['iteration'] != 1
                    or (latest.get('error') or {}).get('code') not in reasons
                    or not related):
                raise ResearchError('INCOMPATIBLE_ARTIFACT', '已有首轮假设，后续研究须引用 StageIteration 或修订数值失败的假设。')
            action.metadata['stage_lineage']['revised_hypothesis'] = previous['id']
        elif previous and frozen.get('stage_lineage', {}).get('revised_hypothesis'):
            if frozen['stage_lineage']['revised_hypothesis'] != previous['id']:
                raise ResearchError('STALE_PROPOSAL', '待修订的假设已经变化。')
            action.metadata['stage_lineage']['revised_hypothesis'] = previous['id']
        elif previous:
            raise ResearchError('STALE_PROPOSAL', '首轮假设已提交。')
    specifications = records.items('seed_specification')
    if specifications:
        action.metadata['stage_input']['context']['original_seed_task_id'] = specifications[0]['task_id']
        if not action.artifacts and (
            (frozen is not None and frozen['stage_input']['context'].get('validate_seed_arithmetic'))
            or (frozen is None and session.get('research_mode') == ResearchMode.BUDGET_DRIVEN)
        ):
            action.metadata['stage_input']['context']['validate_seed_arithmetic'] = True
    if not action.artifacts and session.get('brief'):
        # Bind the user's words to the approval, even when another tab sends a later message.
        if frozen is not None:
            question = frozen['stage_input']['context'].get('user_input')
        else:
            question = {'original_question': session['brief']}
            if session.get('research_preferences'):
                question['research_preferences'] = session['research_preferences']
            row = records.conn.execute(
                "SELECT json_extract(body,'$.content') FROM records WHERE session_id=? "
                "AND kind='message' AND json_extract(body,'$.role')='user' ORDER BY rowid DESC LIMIT 1",
                (records.session_id,),
            ).fetchone()
            if row and row[0] != session['brief']:
                question['latest_clarification'] = row[0]
        if question:
            action.metadata['stage_input']['context']['user_input'] = question


stage = define_stage(
    __file__, description='首轮依据研究问题定义模型输入特征；后续轮次须引用一份 StageIteration。',
    parameters=HypothesisOptions, module_input=HypothesisInput, output=HypothesisOutput,
    preflight=hypothesis_preflight, execute=run_hypothesis, worker=False,
    approval_check=approve_input,
)
