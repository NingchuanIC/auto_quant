"""Optional diagnostics on the approved training run's validation sample."""
from pathlib import Path
from typing import Literal

from pydantic import Field, FiniteFloat

from app.contracts.base import Contract
from app.modules.experiment.contracts import ExperimentOutput

from .capabilities import Result, paired_fit_losses, require_types, run_worker
from .contracts import ResearchError, RobustnessResult, Window

Method = Literal['fit_gap', 'validation_stability']


class DiagnosticOptions(Contract):
    method: Method


class DiagnosticInput(DiagnosticOptions):
    experiment_id: str
    window: Window


class DiagnosticMetric(Contract):
    name: str
    group: Literal['control', 'experiment', 'comparison']
    value: FiniteFloat


class DiagnosticOutput(DiagnosticInput):
    metrics: list[DiagnosticMetric] = Field(min_length=1)
    limitations: list[str]


def diagnostic_preflight(action, params):
    require_types(action, ('StageExperiment', 'StageEvaluation'), minimum=1, maximum=2)
    by_kind = {item['type']: item for item in action.artifacts}
    training = by_kind.get('StageExperiment')
    if training is None or len(by_kind) != len(action.artifacts):
        raise ResearchError('INCOMPATIBLE_ARTIFACT', '诊断需要本轮的一份训练产物，可附上同一训练的评估。')
    experiment = ExperimentOutput.model_validate(training['content'])
    if (experiment.execution_status != 'COMPLETED' or len(experiment.group_results) != 2
            or {g['group'] for g in experiment.group_results} != {'control', 'experiment'}):
        raise ResearchError('INCOMPATIBLE_ARTIFACT', '诊断需要已完成的两组训练。')
    lineage = {**training['metadata']['stage_lineage'], 'experiment': training['id']}
    if assessment := by_kind.get('StageEvaluation'):
        if assessment['metadata']['stage_lineage'].get('experiment') != training['id']:
            raise ResearchError('INCOMPATIBLE_ARTIFACT', '诊断的评估与训练来自不同研究分支。')
        lineage['evaluation'] = assessment['id']
    limits = experiment.training_metadata.get('segments', {}).get('valid')
    if not limits or len(limits) != 2:
        raise ResearchError('INSUFFICIENT_COVERAGE', '训练产物缺少验证区间，无法审计样本范围。')
    window = Window(start=limits[0], end=limits[1])
    settings = experiment.training_metadata['settings']
    approved_window = Window(start=settings['valid_start'], end=settings['valid_end'])
    if not approved_window.start <= window.start <= window.end <= approved_window.end:
        raise ResearchError('INCOMPATIBLE_ARTIFACT', '记录的验证样本超出已批准的验证区间。')
    if params.method == 'fit_gap':
        paired_fit_losses(experiment.group_results)
    else:
        for group in experiment.group_results:
            recorder = group['recorder_id']
            names = {Path(f['path']).name for f in training['files'] if recorder in Path(f['path']).parts}
            if not {'validation_pred.pkl', 'validation_label.pkl'} <= names:
                raise ResearchError('INSUFFICIENT_COVERAGE', '该训练未保存可核验的验证预测与标签，请改选损失诊断或重新训练。')
    inp = DiagnosticInput(method=params.method, experiment_id=training['id'], window=window)
    action.metadata.update(stage_input=inp.model_dump(mode='json'), stage_lineage=lineage,
                           iteration=training['metadata']['iteration'])


async def run_diagnostic(action, params):
    inp = DiagnosticInput.model_validate(action.metadata['stage_input'])
    experiment = next(a['content'] for a in action.artifacts if a['type'] == 'StageExperiment')
    metrics = []
    limitations = ['验证集曾用于选择模型，结果仅作为后续独立检验的线索。']
    if inp.method == 'fit_gap':
        for group, losses in paired_fit_losses(experiment['group_results']).items():
            for key, value in losses.items():
                if key == 'validation_minus_train':
                    name = '验证损失 − 训练损失'
                else:
                    split, unit = key.split('_', 1)
                    name = ('训练损失' if split == 'train' else '验证损失') + f'（{unit}）'
                metrics.append(DiagnosticMetric(name=name, group=group, value=value))
    else:
        data = await run_worker('robustness', action, {
            'experiment': experiment, 'window': inp.window.model_dump(mode='json'), 'validation_records': True,
        })
        stability = RobustnessResult.model_validate(data)
        for period in [stability.overall, *stability.subperiods]:
            label = f'{period.window.start} 至 {period.window.end}'
            for group, scores in period.scores.items():
                metrics.append(DiagnosticMetric(name=f'{label} Rank IC', group=group, value=scores.rank_ic))
            for name, value in [('Rank IC 增量', period.rank_ic_delta), ('共同有效样本数', period.shared_rows),
                                ('有效交易日', period.days)]:
                metrics.append(DiagnosticMetric(name=f'{label} {name}', group='comparison', value=value))
        limitations.append('按验证期实际交易日期顺序二等分，相关系数使用两组共同有效的截面。')
    output = DiagnosticOutput(**inp.model_dump(), metrics=metrics, limitations=limitations)
    return Result(output, evidence=output.model_dump(mode='json'))
