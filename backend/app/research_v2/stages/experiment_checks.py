"""Contracts and approval checks for analyses of paired model predictions."""

import os
from collections import Counter
from dataclasses import replace
from datetime import date
from typing import Literal

from pydantic import Field, FiniteFloat, model_validator

from app.contracts.base import Contract
from app.integrations.qlib.experiment import ExperimentError, QlibExperimentBackend
from app.modules.experiment.contracts import ExperimentInput
from app.modules.preparation.contracts import PreparationSettings
from app.services.compute_queue import validate_trial_settings

from ..capabilities import Result, dataset, recorder_files, require_types, run_worker
from ..contracts import ResearchError
from .common import has_both_groups, record_input
from .factor_diagnostics import (
    Correlation, Coverage, DateRange, DiagnosticInput, DiagnosticOptions, DiagnosticReport, Factor,
    NeutralizationInput, Recorder, diagnostic_preflight,
)


class ValidationOptions(DiagnosticOptions):
    split: Literal['validation'] = 'validation'


class AblationOptions(ValidationOptions):
    factor_id: str = Field(min_length=1, description='冻结实验中待移除的唯一新增因子 ID。')


class AblationInput(Contract):
    scope: DiagnosticInput
    training: ExperimentInput
    factor_id: str
    factor_name: str


class SensitivityOptions(ValidationOptions):
    reference_experiment_id: str = Field(min_length=1, description='输入产物中用作参考的一份实验 ID。')
    parameter: Literal[
        'max_depth', 'num_leaves', 'learning_rate', 'num_boost_round', 'early_stopping_rounds',
        'linear_alpha', 'mlp_hidden_size', 'mlp_learning_rate', 'mlp_max_steps', 'mlp_weight_decay',
    ] = Field(description='同一模型下实际生效且唯一变化的数值参数。')


TUNABLE = {
    'LightGBM': {'max_depth', 'num_leaves', 'learning_rate', 'num_boost_round', 'early_stopping_rounds'},
    'XGBoost': {'max_depth', 'learning_rate', 'num_boost_round', 'early_stopping_rounds'},
    'LinearModel': {'linear_alpha'},
    'MLP': {'mlp_hidden_size', 'mlp_learning_rate', 'mlp_max_steps', 'mlp_weight_decay'},
}


class Variant(Contract):
    scope: DiagnosticInput
    value: float


class SensitivityInput(Contract):
    parameter: str
    reference_experiment_id: str
    variants: list[Variant] = Field(min_length=3, max_length=6)


class SignalDelta(Contract):
    coverage: Coverage
    control_ic: Correlation | None
    experiment_ic: Correlation | None
    ic_delta: FiniteFloat | None
    control_rank_ic: Correlation | None
    experiment_rank_ic: Correlation | None
    rank_ic_delta: FiniteFloat | None


class ContributionReport(DiagnosticReport):
    method_id: Literal['marginal_contribution'] = 'marginal_contribution'
    comparison: SignalDelta
    candidates: list[Factor]


class AblationReport(DiagnosticReport):
    method_id: Literal['ablation'] = 'ablation'
    comparison: SignalDelta
    factor_id: str
    factor_name: str
    recorders: list[Recorder] = Field(min_length=2, max_length=2)


class SensitivityComparison(SignalDelta):
    experiment_id: str
    value: FiniteFloat
    gap_vs_reference: FiniteFloat | None


class SensitivityReport(DiagnosticReport):
    method_id: Literal['parameter_sensitivity'] = 'parameter_sensitivity'
    source_artifact_ids: list[str] = Field(min_length=3, max_length=6)
    split: Literal['validation']
    sample_purpose: Literal['iteration']
    parameter: str
    reference_experiment_id: str
    comparisons: list[SensitivityComparison] = Field(min_length=3, max_length=6)

    # Multi-experiment reports have a different source cardinality from a paired diagnostic.
    @model_validator(mode='after')
    def scope(self):
        ids = [row.experiment_id for row in self.comparisons]
        if (ids != self.source_artifact_ids or self.reference_experiment_id not in ids or len(set(ids)) != len(ids)
                or not self.window.start <= self.signal_window.start <= self.signal_window.end <= self.window.end
                or self.expected_signal_days < self.min_valid_days):
            raise ValueError('参数实验的来源或验证范围不一致')
        return self


class SubperiodScope(Contract):
    window: DateRange
    signal_window: DateRange | None


class RobustnessInput(DiagnosticInput):
    windows: list[SubperiodScope] = Field(min_length=3, max_length=3)


class Subperiod(SubperiodScope):
    comparison: SignalDelta


class RobustnessReport(DiagnosticReport):
    method_id: Literal['robustness'] = 'robustness'
    windows: list[Subperiod] = Field(min_length=3, max_length=3)


class DailyRankIC(Contract):
    date: date
    control: Correlation
    experiment: Correlation
    rows: int = Field(ge=1)


class SignificanceReport(DiagnosticReport):
    method_id: Literal['statistical_significance'] = 'statistical_significance'
    comparison: SignalDelta
    daily_rank_ic: list[DailyRankIC]
    bandwidth: int | None
    standard_error: FiniteFloat | None
    ci95: tuple[FiniteFloat, FiniteFloat] | None
    p_value: FiniteFloat | None = Field(ge=0, le=1)
    verdict: Literal['positive', 'negative', 'inconclusive', 'insufficient']
    gap: str | None


class Exposure(Contract):
    name: str
    expression: str
    statistic: Literal['pearson', 'correlation_ratio']
    coverage: Coverage
    control_mean: Correlation | None
    experiment_mean: Correlation | None
    control_mean_abs: FiniteFloat | None = Field(ge=0, le=1)
    experiment_mean_abs: FiniteFloat | None = Field(ge=0, le=1)
    abs_delta: FiniteFloat | None


class RiskExposureReport(DiagnosticReport):
    method_id: Literal['risk_exposure'] = 'risk_exposure'
    risk: Literal['lagged_volatility', 'industry_and_size']
    exposures: list[Exposure] = Field(min_length=1)


def prediction_preflight(action, params):
    return diagnostic_preflight(action, params, extra_fields=('$close',))


def risk_preflight(action, params):
    diagnostic_preflight(action, params, NeutralizationInput)


def robustness_preflight(action, params):
    scope = prediction_preflight(action, params)
    data, calendar = dataset(scope.market, scope.pool, scope.fields)
    if data['fingerprint'] != scope.dataset_fingerprint:
        raise ResearchError('INCOMPATIBLE_DATASET', '预检期间行情已变化，请重试。')
    dates = sorted(day for day in calendar if scope.window.start <= day <= scope.window.end)
    size, remainder = divmod(len(dates), 3)
    windows, offset = [], 0
    for index in range(3):
        block = dates[offset:offset + size + (index < remainder)]
        offset += len(block)
        eligible = block[:-(scope.label_horizon_days + 1)]
        windows.append(SubperiodScope(
            window=DateRange(start=block[0], end=block[-1]),
            signal_window=DateRange(start=eligible[0], end=eligible[-1]) if eligible else None,
        ))
    record_input(action, RobustnessInput(**scope.model_dump(), windows=windows),
                 action.metadata['stage_lineage'], action.metadata['iteration'])


def sensitivity_preflight(action, params):
    require_types(action, ('StageExperiment',), minimum=3, maximum=6)
    artifacts = {item['id']: item for item in action.artifacts}
    if len(artifacts) != len(action.artifacts) or params.reference_experiment_id not in artifacts:
        raise ResearchError('INCOMPATIBLE_ARTIFACT', '参数敏感性须引用三至六份不同实验且包含指定的参考实验。')
    inputs, lineages = {}, {}
    parent_artifacts = set()
    options = ValidationOptions.model_validate(params.model_dump(exclude={'parameter', 'reference_experiment_id'}))
    for artifact in action.artifacts:
        subaction = replace(action, artifacts=[artifact], parents=[], metadata={})
        scope = prediction_preflight(subaction, options)
        inputs[artifact['id']] = (scope, ExperimentInput.model_validate(artifact['metadata']['stage_input']))
        lineages[artifact['id']] = (subaction.metadata['stage_lineage'], subaction.metadata['iteration'])
        parent_artifacts.update(subaction.metadata['stage_lineage'].values())
    ref_scope, reference = inputs[params.reference_experiment_id]
    lineage, iteration = lineages[params.reference_experiment_id]
    settings = reference.preparation.settings
    parameter = params.parameter
    if parameter not in TUNABLE[settings.model] or (parameter == 'linear_alpha' and settings.linear_estimator not in ('ridge', 'lasso')):
        raise ResearchError('INVALID_PARAMETERS', '所选参数在参考实验的模型或估计器中不生效。')
    variants = []
    recorders = set()
    for artifact_id, (scope, experiment) in inputs.items():
        source_lineage, source_iteration = lineages[artifact_id]
        other = experiment.preparation.settings
        if (source_iteration != iteration or source_lineage.get('hypothesis') != lineage['hypothesis']
                or experiment.factor_specifications != reference.factor_specifications
                or experiment.data_config != reference.data_config or experiment.experiment_config != reference.experiment_config
                or experiment.research_validation_only != reference.research_validation_only
                or experiment.rank_ic_source or reference.rank_ic_source
                or any(getattr(settings, key) != getattr(other, key) for key in PreparationSettings.model_fields if key != parameter)
                or scope.signal_window != ref_scope.signal_window or scope.dataset_fingerprint != ref_scope.dataset_fingerprint):
            raise ResearchError('INCOMPATIBLE_ARTIFACT', '实验须同轮同假设，锁定因子、样本、模型和其余配置，仅改变所选参数。')
        locators = {(item.experiment_id, item.recorder_id) for item in scope.recorders}
        if recorders & locators:
            raise ResearchError('INCOMPATIBLE_ARTIFACT', '不同参数实验须有各自的 Recorder。')
        recorders.update(locators)
        variants.append(Variant(scope=scope, value=getattr(other, parameter)))
    if len({variant.value for variant in variants}) != len(variants):
        raise ResearchError('INCOMPATIBLE_ARTIFACT', '每份实验须具有不同的所选参数取值。')
    if any(set(parent.get('output_artifact_ids', [])).isdisjoint(parent_artifacts) for parent in action.parents):
        raise ResearchError('INCOMPATIBLE_ARTIFACT', '父节点须属于所选实验的来源链。')
    variants.sort(key=lambda variant: variant.value)
    record_input(action, SensitivityInput(parameter=parameter, reference_experiment_id=params.reference_experiment_id,
                                          variants=variants), lineage, iteration)
    action.metadata['research_settings'] = settings.model_dump(mode='json')


def ablation_preflight(action, params):
    options = ValidationOptions.model_validate(params.model_dump(exclude={'factor_id'}))
    scope = prediction_preflight(action, options)
    trained, = action.artifacts
    approved = ExperimentInput.model_validate(trained['metadata']['stage_input'])
    targets = [item for item in approved.factor_specifications if item.factor_id == params.factor_id]
    if len(targets) != 1:
        counts = Counter(item.factor_id for item in approved.factor_specifications)
        allowed = ', '.join(key for key, count in counts.items() if count == 1) or '无'
        raise ResearchError('INVALID_PARAMETERS', f'请使用冻结实验中唯一的新增因子 ID。可用 ID：{allowed}。')
    if approved.rank_ic_source:
        raise ResearchError('INCOMPATIBLE_ARTIFACT', '消融需要原始实验，滚动重训配置不可作为输入。')
    if os.environ.get('QUANT_TRIAL_MODE') == '1':
        try:
            validate_trial_settings(approved.preparation.settings)
        except ExperimentError as exc:
            raise ResearchError('RESOURCE_LIMIT', str(exc)) from None
    approved.research_validation_only = True
    data, _ = dataset(scope.market, scope.pool, scope.fields)
    if data['fingerprint'] != scope.dataset_fingerprint or approved.preparation.settings.train_start < date.fromisoformat(data['start']):
        raise ResearchError('INCOMPATIBLE_DATASET', '原实验训练期须在当前冻结行情范围内。')
    record_input(action, AblationInput(scope=scope, training=approved, factor_id=params.factor_id,
                                      factor_name=targets[0].factor_name),
                 action.metadata['stage_lineage'], action.metadata['iteration'])


def approved_input(action, input_schema):
    return input_schema.model_validate((action.frozen or action.metadata)['stage_input'])


async def measure_check(action, method, inp, report_schema):
    output = await run_worker('experiment_check', action, {'method': method, 'input': inp.model_dump(mode='json')})
    return report_schema.model_validate(output)


def check_executor(method, input_schema, report_schema):
    async def execute(action, params):
        report = await measure_check(action, method, approved_input(action, input_schema), report_schema)
        error = ResearchError('INSUFFICIENT_COVERAGE', report.summary) if report.status == 'insufficient' else None
        return Result(report, evidence=report.model_dump(mode='json', exclude={'daily_rank_ic'}), error=error)
    return execute


async def execute_ablation(action, params):
    inp = approved_input(action, AblationInput)
    training = inp.training.model_copy(update={'run_id': action.context.run_id, 'iteration_id': action.context.iteration_id})
    output = await QlibExperimentBackend(action.events, ablation_factor_id=inp.factor_id).execute(training, action.context)
    meta = output.training_metadata
    if (output.execution_status != 'COMPLETED' or not has_both_groups(output.group_results)
            or meta.get('settings') != training.preparation.settings.model_dump(mode='json')
            or list(meta.get('segments', {}).get('test', ())) != [
                str(inp.scope.signal_window.start), str(inp.scope.signal_window.end)]
            or not meta.get('sample_fingerprint')):
        raise ResearchError('OUTPUT_VALIDATION_FAILED', '消融重训的配置、分组或评分区间与审批不一致。')
    recorders = [Recorder(group=row['group'], experiment_id=row['experiment_id'], recorder_id=row['recorder_id'])
                 for row in output.group_results]
    rescored = inp.scope.model_copy(update={'recorders': recorders, 'validation_records': False, 'recorder_window': None,
                                          'label_fingerprint': meta['sample_fingerprint']})
    report = await measure_check(action, 'ablation', inp.model_copy(update={'scope': rescored}), AblationReport)
    files = recorder_files(output.group_results, ('pred.pkl', 'label.pkl', 'dataset_config.pkl'))
    error = ResearchError('INSUFFICIENT_COVERAGE', report.summary) if report.status == 'insufficient' else None
    return Result(report, files, report.model_dump(mode='json'), error=error)
