"""Shared input, provenance and execution for independent factor diagnostics."""

from datetime import date
from typing import Annotated, Literal

from pydantic import Field, FiniteFloat, model_validator

from app.contracts.base import Contract
from app.core.config import ARTIFACT_ROOT
from app.integrations.qlib.expressions import UnsafeExpression, compile_expression
from app.integrations.qlib.feature_catalog import load_catalog
from app.integrations.qlib.labels import LabelHorizon, label_expression, last_signal_day
from app.integrations.qlib.run_protocol import current_protocol
from app.modules.evaluation.contracts import EvaluationInput, EvaluationOutput
from app.modules.experiment.contracts import ExperimentInput, ExperimentOutput
from app.services.factor_library import FIELD

from ..capabilities import Result, dataset, recorder_files, require_types, run_worker
from ..contracts import Market, Pool, ResearchError
from .common import has_both_groups, inherited, record_input


Split = Literal['validation', 'test']
Diagnostic = Literal['factor_correlation', 'orthogonalization', 'neutralization']
Risk = Literal['lagged_volatility', 'industry_and_size']
Correlation = Annotated[FiniteFloat, Field(ge=-1, le=1)]
Volatility = 'Ref(Std($close/Ref($close,1)-1,20),1)'
VolatilityCount = 'Ref(Count($close/Ref($close,1)-1,20),1)'


class DiagnosticOptions(Contract):
    split: Split = Field(default='validation', description='验证期用于迭代；测试期仅用于评议已回测的冻结方案。')
    min_valid_days: int = Field(default=10, ge=5, le=120, strict=True, description='可报告指标的最少有效交易日。')
    min_instruments: int = Field(default=20, ge=5, le=3000, strict=True, description='每日共同有限值样本的最少标的数。')

    @model_validator(mode='after')
    def fixed_test_coverage(self):
        if self.split == 'test' and (self.min_valid_days, self.min_instruments) != (10, 20):
            raise ValueError('测试期覆盖门槛固定为 10 个交易日和每日 20 个标的')
        return self


class NeutralizationOptions(DiagnosticOptions):
    risk: Risk = Field(default='lagged_volatility', description='滞后 20 日波动率，或 A 股历史行业与对数总市值。')


class DateRange(Contract):
    start: date
    end: date

    @model_validator(mode='after')
    def chronological(self):
        if self.start > self.end:
            raise ValueError('样本起始日须早于或等于结束日')
        return self


class Factor(Contract):
    key: str
    name: str
    expression: str


class Recorder(Contract):
    group: Literal['control', 'experiment']
    experiment_id: str
    recorder_id: str


class DiagnosticInput(Contract):
    source_artifact_ids: list[str] = Field(min_length=1, max_length=2)
    split: Split
    window: DateRange
    signal_window: DateRange
    recorder_window: DateRange | None = Field(default=None, exclude_if=lambda value: value is None)
    expected_signal_days: int = Field(ge=5)
    market: Market
    pool: Pool
    label_horizon_days: LabelHorizon
    baseline: list[Factor] = Field(min_length=1)
    candidates: list[Factor] = Field(min_length=1)
    recorders: list[Recorder] = Field(min_length=2, max_length=2)
    validation_records: bool
    label_fingerprint: str | None
    fields: list[str] = Field(min_length=1)
    dataset_fingerprint: str = Field(pattern=r'^[0-9a-f]{64}$')
    min_valid_days: int = Field(ge=5, le=120)
    min_instruments: int = Field(ge=5, le=3000)


class NeutralizationInput(DiagnosticInput):
    risk: Risk


class Coverage(Contract):
    available_days: int = Field(ge=0)
    available_rows: int = Field(ge=0)
    valid_days: int = Field(ge=0)
    valid_rows: int = Field(ge=0)
    observed: DateRange | None
    excluded_days: dict[str, int]

    @model_validator(mode='after')
    def counts(self):
        if (self.valid_days + sum(self.excluded_days.values()) != self.available_days
                or self.valid_rows > self.available_rows or bool(self.valid_days) != bool(self.observed)):
            raise ValueError('样本覆盖统计不一致')
        return self


class DiagnosticReport(Contract):
    status: Literal['complete', 'partial', 'insufficient']
    summary: str
    source_artifact_ids: list[str] = Field(min_length=1, max_length=2)
    split: Split
    sample_purpose: Literal['iteration', 'assessment_only']
    window: DateRange
    signal_window: DateRange
    recorder_window: DateRange | None = Field(default=None, exclude_if=lambda value: value is None)
    expected_signal_days: int = Field(ge=5)
    pool: Pool
    label_horizon_days: LabelHorizon
    dataset_fingerprint: str = Field(pattern=r'^[0-9a-f]{64}$')
    sample_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')
    min_valid_days: int
    min_instruments: int
    method: str
    limitations: list[str]

    @model_validator(mode='after')
    def scope(self):
        test = self.split == 'test'
        if (len(self.source_artifact_ids) != (2 if test else 1)
                or len(set(self.source_artifact_ids)) != len(self.source_artifact_ids)
                or self.sample_purpose != ('assessment_only' if test else 'iteration')
                or not self.window.start <= self.signal_window.start <= self.signal_window.end <= self.window.end
                or self.expected_signal_days < self.min_valid_days):
            raise ValueError('报告的来源或样本范围与用途不一致')
        return self


class ResidualMetrics(Contract):
    ic: Correlation
    rank_ic: Correlation
    max_abs_exposure: Annotated[FiniteFloat, Field(ge=0, le=1)]


class ResidualComparison(Contract):
    factor: Factor
    coverage: Coverage
    before: ResidualMetrics | None
    after: ResidualMetrics | None
    ic_delta: FiniteFloat | None
    rank_ic_delta: FiniteFloat | None
    mean_explained_variance: Annotated[FiniteFloat, Field(ge=0, le=1)] | None
    dependent_control_days: int = Field(ge=0)
    gap: str | None


class ResidualReport(DiagnosticReport):
    comparisons: list[ResidualComparison] = Field(min_length=1)


def missing(field):
    return ResearchError('MISSING_FACTOR_DIAGNOSTIC_INPUT', f'因子诊断缺少 {field}。')


def check_sources(action, split):
    kinds = ('StageExperiment',) if split == 'validation' else ('StageExperiment', 'StageEvaluation')
    require_types(action, kinds, minimum=len(kinds), maximum=len(kinds))
    artifacts = {item['type']: item for item in action.artifacts}
    if set(artifacts) != set(kinds):
        raise ResearchError('INCOMPATIBLE_ARTIFACT', '验证期须引用一份实验；测试期另须引用该实验的直接回测。')
    for kind, artifact in artifacts.items():
        meta = artifact.get('metadata') or {}
        if (artifact.get('node_stage') != kind.removeprefix('Stage').lower()
                or not isinstance(meta.get('stage_lineage'), dict) or not meta.get('iteration')):
            raise missing(f'{kind} 的阶段、来源链或轮次')
        if artifact.get('session_id') != action.session['id']:
            raise ResearchError('INCOMPATIBLE_ARTIFACT', '来源产物须属于本研究。')
    trained = artifacts['StageExperiment']
    lineage, iteration = inherited(trained)
    if not lineage.get('hypothesis'):
        raise missing('StageExperiment.metadata.stage_lineage.hypothesis')
    evaluated = artifacts.get('StageEvaluation')
    if evaluated:
        evaluation_lineage, evaluation_iteration = inherited(evaluated)
        if (iteration != evaluation_iteration or evaluated.get('input_artifact_ids') != [trained['id']]
                or evaluation_lineage != {**lineage, 'evaluation': evaluated['id']}):
            raise ResearchError('INCOMPATIBLE_ARTIFACT', '实验与回测须同轮、同假设，且回测须直接引用该实验。')
        lineage = evaluation_lineage
    lineage_ids = set(lineage.values())
    if any(
        set(parent.get('output_artifact_ids', [])).isdisjoint(lineage_ids)
        and (
            trained['id'] not in (parent.get('input_artifact_ids') or [])
            or parent.get('iteration') not in (None, iteration)
        )
        for parent in action.parents
    ):
        raise ResearchError('INCOMPATIBLE_ARTIFACT', '父节点须属于所引用实验的来源链。')
    return trained, evaluated, lineage, iteration


def check_evaluation(artifact, experiment, window, settings):
    evaluation = EvaluationOutput.model_validate(artifact['content'])
    payload = artifact['metadata'].get('stage_input') or {}
    if 'experiment' not in payload:
        raise missing('StageEvaluation.metadata.stage_input.experiment')
    if (evaluation.evaluation_status != 'COMPLETED' or not has_both_groups(evaluation.groups)
            or EvaluationInput.model_validate(payload).experiment != experiment):
        raise ResearchError('INCOMPATIBLE_ARTIFACT', '需要使用所引用实验且两组均完成的模型回测。')
    meta = evaluation.metadata
    observed = meta.get('evaluation_window') or {'split': 'test', 'start': meta.get('test_start'), 'end': meta.get('test_end')}
    if not observed.get('start') or not observed.get('end'):
        raise missing('StageEvaluation.content.metadata 的测试窗口')
    for key in ('market', 'label_expression', 'sample_fingerprint'):
        if not meta.get(key):
            raise missing('StageEvaluation.content.metadata.' + key)
    if ({key: observed.get(key) for key in ('split', 'start', 'end')} != {'split': 'test', **window.model_dump(mode='json')}
            or meta.get('market') != settings.market
            or meta.get('label_expression') != label_expression(settings.label_horizon_days)
            or meta.get('sample_fingerprint') != experiment.training_metadata.get('sample_fingerprint')):
        raise ResearchError('INCOMPATIBLE_ARTIFACT', '回测的测试窗口、标的池或标签与冻结实验不一致。')


def freeze_recorders(artifact, experiment, validation_records):
    paths = ('validation_pred.pkl', 'validation_label.pkl') if validation_records else ('pred.pkl', 'label.pkl')
    if any(not group.get('experiment_id') or not group.get('recorder_id') for group in experiment.group_results):
        raise missing('StageExperiment.content.group_results[] 的 experiment_id 和 recorder_id')
    recorders = [Recorder(group=group['group'], experiment_id=group['experiment_id'], recorder_id=group['recorder_id'])
                 for group in experiment.group_results]
    if len({(item.experiment_id, item.recorder_id) for item in recorders}) != 2:
        raise ResearchError('INCOMPATIBLE_ARTIFACT', '两组须有不同的 Recorder。')
    committed = {item['path']: item['sha256'] for item in artifact.get('files', [])}
    for path in recorder_files([item.model_dump() for item in recorders], paths):
        key = path.relative_to(ARTIFACT_ROOT).as_posix()
        if not committed.get(key) or not path.is_file():
            raise missing(f'StageExperiment 已提交的 Recorder 文件 {path.name}（{path.parts[-3]}）')
    return recorders


def risk_fields(risk, market):
    if risk == 'lagged_volatility':
        return {'$close'}
    if risk == 'industry_and_size':
        if market != 'stock':
            raise ResearchError('INCOMPATIBLE_DATASET', '行业和总市值中性化仅支持股票。')
        catalog = {item['name']: item for item in load_catalog(market)}
        fields = {'industry_code', 'total_mv'}
        unavailable = sorted(field for field in fields if catalog.get(field, {}).get('available_at') != 'signal_close'
                             or catalog[field].get('point_in_time') is not True)
        if unavailable:
            raise missing('按交易日和标的对齐的历史风险暴露 '
                          + '、'.join('$' + field for field in unavailable)
                          + '（行情目录须声明 point_in_time=true、available_at=signal_close；'
                            'industry_code 为稳定的正整数行业编码，total_mv 为正的总市值）')
        return {'$' + field for field in fields}
    return set()


def diagnostic_windows(window, days, horizon, min_days, segments, segment, *, native):
    if not days or window.start < min(days) or window.end > max(days):
        raise ResearchError('INSUFFICIENT_COVERAGE', '交易日历未覆盖已批准的诊断区间。')
    eligible = sorted(day for day in days if window.start <= day <= window.end)
    if len(eligible) != len(set(eligible)):
        raise ResearchError('INCOMPATIBLE_DATASET', '交易日历存在重复日期。')
    count = len(eligible) - horizon - 1
    if count < min_days:
        raise ResearchError('INSUFFICIENT_COVERAGE', '冻结区间剔除标签尾部后达不到最少交易日。')
    cutoff = last_signal_day(eligible, horizon)
    expected = (str(window.start), str(window.end if native else cutoff))
    if (segments or {}).get(segment) not in (expected, list(expected)):
        raise ResearchError('DATA_LEAKAGE_RISK', f'实验训练记录的 {segment} 区间与批准的标签边界不一致。')
    return DateRange(start=window.start, end=cutoff), count


def diagnostic_preflight(action, params, schema=DiagnosticInput, *, extra_fields=()):
    market = action.session['market']
    trained, evaluated, lineage, iteration = check_sources(action, params.split)
    experiment = ExperimentOutput.model_validate(trained['content'])
    if experiment.execution_status != 'COMPLETED' or not has_both_groups(experiment.group_results):
        raise ResearchError('INCOMPATIBLE_ARTIFACT', '分析需要两组均已完成的实验。')
    payload = trained['metadata'].get('stage_input') or {}
    snapshot = (payload.get('preparation') or {}).get('settings') or {}
    for key in ('asset_type', 'market', 'baseline_factors', 'valid_start', 'valid_end', 'test_start', 'test_end'):
        if not snapshot.get(key):
            raise missing('StageExperiment.metadata.stage_input.preparation.settings.' + key)
    if not payload.get('factor_specifications'):
        raise missing('StageExperiment.metadata.stage_input.factor_specifications')
    approved = ExperimentInput.model_validate(payload)
    settings = approved.preparation.settings
    meta = experiment.training_metadata
    for key in ('settings', 'label_expression', 'segments'):
        if not meta.get(key):
            raise missing('StageExperiment.content.training_metadata.' + key)
    if (settings.asset_type != market or approved.preparation.status != 'READY'
            or meta.get('settings') != settings.model_dump(mode='json')
            or meta.get('label_expression') != label_expression(settings.label_horizon_days)
            or meta.get('prediction_split', 'validation' if approved.research_validation_only else 'test')
            != ('validation' if approved.research_validation_only else 'test')):
        raise ResearchError('INCOMPATIBLE_ARTIFACT', '实验市场、标签或配置与已批准输入不一致。')
    validation = params.split == 'validation'
    window = DateRange(start=settings.valid_start, end=settings.valid_end) if validation else DateRange(
        start=settings.test_start, end=settings.test_end)
    holdout = action.session.get('holdout_start')
    if validation and holdout and window.end >= date.fromisoformat(holdout):
        raise ResearchError('DATA_LEAKAGE_RISK', '验证期触及本研究保留测试集。')
    if evaluated:
        if approved.research_validation_only:
            raise ResearchError('INCOMPATIBLE_ARTIFACT', '仅验证实验没有已冻结的测试预测。')
        check_evaluation(evaluated, experiment, window, settings)
    fingerprint = meta.get('sample_fingerprint') if not validation or approved.research_validation_only else None
    if not validation and not fingerprint:
        raise missing('StageExperiment.content.training_metadata.sample_fingerprint')
    validation_records = validation and not approved.research_validation_only
    recorders = freeze_recorders(trained, experiment, validation_records)
    if any(not item.get('name') or not item.get('expression') for item in settings.baseline_factors):
        raise missing('冻结基准因子的 name 和 expression')
    if any(not item.qlib_expression or item.implementation_type != 'QLIB_EXPRESSION'
           for item in approved.factor_specifications):
        raise missing('冻结新增因子的可执行 qlib_expression')
    baseline = [Factor(key=f'BASE_{i}', name=item['name'], expression=item['expression'])
                for i, item in enumerate(settings.baseline_factors, 1)]
    candidates = [Factor(key=f'NEW_{i}', name=item.factor_name, expression=item.qlib_expression)
                  for i, item in enumerate(approved.factor_specifications, 1)]
    fields = risk_fields(getattr(params, 'risk', None), market) | set(extra_fields)
    for factor in baseline + candidates:
        try:
            factor.expression = compile_expression(factor.expression, market)
        except UnsafeExpression as exc:
            raise ResearchError('INCOMPATIBLE_DATASET', f'冻结因子 {factor.name} 无法读取：{exc}') from None
        fields.update(name.lower() for name in FIELD.findall(factor.expression))
    data, dates = dataset(market, settings.market, fields)
    if settings.instrument_limit is not None and settings.instrument_limit < params.min_instruments:
        raise ResearchError('INSUFFICIENT_COVERAGE', '冻结实验的标的数上限低于本次审批的最少标的数。')
    segment = 'valid' if validation and not approved.research_validation_only else 'test'
    boundary = meta.get('label_boundary_policy')
    if boundary is None:  # Older receipts rely on the frozen launcher protocol.
        protocol = current_protocol()
        boundary = 'native' if protocol and protocol.native_label_boundaries and not approved.research_validation_only else 'purged'
    if boundary not in ('native', 'purged') or (approved.research_validation_only and boundary != 'purged'):
        raise ResearchError('INCOMPATIBLE_ARTIFACT', '源实验的标签边界策略无效。')
    native = boundary == 'native'
    signal_window, expected_days = diagnostic_windows(window, dates, settings.label_horizon_days, params.min_valid_days,
                                                     meta['segments'], segment, native=native)
    inp = schema(source_artifact_ids=[trained['id'], *([evaluated['id']] if evaluated else [])],
                 market=market, pool=settings.market, window=window, signal_window=signal_window,
                 recorder_window=window if native else None,
                 expected_signal_days=expected_days,
                 label_horizon_days=settings.label_horizon_days, baseline=baseline, candidates=candidates,
                 recorders=recorders, validation_records=validation_records, label_fingerprint=fingerprint, fields=sorted(fields),
                 dataset_fingerprint=data['fingerprint'], **params.model_dump())
    record_input(action, inp, lineage, iteration)
    action.metadata['research_settings'] = settings.model_dump(mode='json')
    return inp


async def run_diagnostic(action, method, input_schema, report_schema):
    frozen = (action.frozen or action.metadata)['stage_input']
    inp = input_schema.model_validate(frozen)
    result = await run_worker('factor_diagnostic', action, {
        'method': method, 'input': inp.model_dump(mode='json'),
    })
    output = report_schema.model_validate(result)
    error = ResearchError('INSUFFICIENT_COVERAGE', output.summary) if output.status == 'insufficient' else None
    return Result(output, evidence=output.model_dump(mode='json'), error=error)
