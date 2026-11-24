from ...capabilities import Result, require_types
from ...contracts import EmptyInput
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


async def run_iteration(action, params):
    return Result(IterationHandoff.model_validate(action.metadata['stage_input']))


stage = define_stage(
    __file__, description='引用一份 StageReflection，标记本轮收尾并记录已有的下一轮 Qlib 表达式；parameters 为 {}。仅记录交接。',
    parameters=EmptyInput, module_input=IterationHandoff, output=IterationHandoff,
    preflight=iteration_preflight, execute=run_iteration, worker=False,
)
