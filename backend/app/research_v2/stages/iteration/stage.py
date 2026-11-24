from ...capabilities import Result, require_types
from ...contracts import EmptyInput
from ...iteration_summary import assessment_summary
from ..common import (
    IterationHandoff,
    check_factor_expressions,
    handoff_from_reflection,
    inherited,
    record_input,
)
from ..definition import define_stage


def iteration_preflight(action, params):
    require_types(action, ('StageReflection',))
    source, = action.artifacts
    handoff = handoff_from_reflection(source)
    check_factor_expressions(handoff.factors, action.session['market'])
    lineage, iteration = inherited(source)
    record_input(action, handoff, lineage, iteration)
    if action.frozen is not None and 'assessment' not in action.frozen['stage_input']:
        # Keep the approved payload of older proposals unchanged.
        action.metadata['stage_input'].pop('assessment')


async def run_iteration(action, params):
    payload = action.metadata['stage_input']
    handoff = IterationHandoff.model_validate(payload)
    if 'assessment' not in payload:
        source, = action.artifacts
        handoff = handoff.model_copy(update={'assessment': source['content']['hypothesis_assessment']})
    return Result(handoff)


def iteration_update(output):
    return assessment_summary(output.assessment)


stage = define_stage(
    __file__, description='引用一份含下一轮方案的 StageReflection，记录本轮假设评价并交接已有的下一轮 Qlib 表达式；parameters 为 {}。',
    parameters=EmptyInput, module_input=IterationHandoff, output=IterationHandoff,
    preflight=iteration_preflight, execute=run_iteration, worker=False, iteration_update=iteration_update,
)
