from ...capabilities import Result, recorder_files, require_types
from ...contracts import EmptyInput, ResearchError
from ..common import checked_hypothesis, has_both_groups, inherited, record_input
from ..definition import define_stage
from app.integrations.qlib.experiment import QlibExperimentBackend
from app.integrations.qlib.factor_values import InvalidFactorValues
from app.modules.experiment.contracts import ExperimentInput, ExperimentOutput
from app.modules.preparation.contracts import PreparationInput, PreparationOutput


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


async def run_experiment(action, params):
    inp = ExperimentInput.model_validate(action.metadata['stage_input'])
    try:
        output = await QlibExperimentBackend(action.events, capture_validation=True).execute(inp, action.context)
    except InvalidFactorValues as exc:
        raise ResearchError('INVALID_FACTOR_VALUES', str(exc)) from None
    if (output.execution_status != 'COMPLETED' or not has_both_groups(output.group_results)
            or output.training_metadata.get('settings') != inp.preparation.settings.model_dump(mode='json')):
        raise ResearchError('OUTPUT_VALIDATION_FAILED', '实验结果须包含使用已批准设置完成的对照组和实验组')
    return Result(output, recorder_files(output.group_results, ('model.pkl', 'dataset_config.pkl', 'pred.pkl', 'label.pkl',
                                                                'validation_pred.pkl', 'validation_label.pkl')),
                  {'groups': output.group_results})


stage = define_stage(
    __file__, description='引用一份已就绪的 StagePreparation。按获批设置训练对照组及实验组；parameters 为 {}。',
    parameters=EmptyInput, module_input=ExperimentInput, output=ExperimentOutput,
    preflight=experiment_preflight, execute=run_experiment, worker=True, timeout=2400,
)
