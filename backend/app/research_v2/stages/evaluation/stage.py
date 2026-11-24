from ...capabilities import Result, require_types
from ...contracts import EmptyInput, ResearchError
from ...iteration_summary import evaluation_summary
from ..common import has_both_groups, inherited, record_input
from ..definition import define_stage
from app.core.config import CHARTS_ROOT
from app.integrations.qlib.evaluation import QlibEvaluationBackend
from app.modules.evaluation.contracts import EvaluationInput, EvaluationOutput
from app.modules.experiment.contracts import ExperimentOutput


def evaluation_preflight(action, params):
    require_types(action, ('StageExperiment',))
    artifact, = action.artifacts
    experiment = ExperimentOutput.model_validate(artifact['content'])
    if experiment.execution_status != 'COMPLETED' or not has_both_groups(experiment.group_results):
        raise ResearchError('INCOMPATIBLE_ARTIFACT', '评估需要两组都已完成的实验结果')
    lineage, iteration = inherited(artifact)
    record_input(action, EvaluationInput(experiment=experiment), lineage, iteration)


async def run_evaluation(action, params):
    inp = EvaluationInput.model_validate(action.metadata['stage_input'])
    output = await QlibEvaluationBackend(action.events, isolate_recorder=True).execute(inp, action.context)
    if output.evaluation_status != 'COMPLETED' or not has_both_groups(output.groups):
        raise ResearchError('OUTPUT_VALIDATION_FAILED', '评估结果须包含对照组与实验组')
    path = CHARTS_ROOT / action.context.run_id / f'{action.context.iteration_id}.json'
    return Result(output, [path], {group['group']: group['metrics'] for group in output.groups})


def iteration_update(output):
    return evaluation_summary(output.groups)


stage = define_stage(
    __file__, description='引用一份 StageExperiment。使用原指标和测试区间进行评估，记录本轮实验组的 Rank IC、累计收益和最大回撤；parameters 为 {}。',
    parameters=EmptyInput, module_input=EvaluationInput, output=EvaluationOutput,
    preflight=evaluation_preflight, execute=run_evaluation, worker=True, iteration_update=iteration_update,
)
