"""Re-fit the approved pair only when a committed backtest warrants a robustness check."""
import hashlib
from datetime import date
from typing import Literal

from pydantic import Field, model_validator

from app.contracts.base import Contract
from app.modules.evaluation.contracts import EvaluationInput, EvaluationOutput
from app.modules.experiment.contracts import ExperimentInput, ExperimentOutput

from ...basic_check import finite
from ...capabilities import Result, require_types
from ...contracts import ResearchError
from ...rolling_training import calendar_path, run_windows
from ...walk_forward import RollingRule, windows
from ..common import has_both_groups, inherited, record_input
from ..definition import define_stage


class WalkForwardOptions(Contract):
    min_valid_days: int = Field(default=10, ge=5, le=60, description='每个训练期及评分期至少有多少配对有效交易日。')
    min_shared_instruments: int = Field(default=5, ge=3, le=100, description='每日至少有多少共同有效标的。')


class Trigger(Contract):
    metric: Literal['rank_ic', 'cumulative_return']
    control: float
    experiment: float
    gain: float


class Window(Contract):
    number: int = Field(ge=1, le=3)
    train_start: date
    train_end: date
    score_start: date
    score_end: date
    train_label_end: date
    score_label_end: date
    train_capacity: int
    score_capacity: int


class SampleMetrics(Contract):
    valid_days: int
    low_breadth_days: int
    unscorable_days: int
    mean_rank_ic_a: float | None
    mean_rank_ic_b: float | None
    mean_gain: float | None


class WindowResult(Window):
    train: SampleMetrics
    validation: SampleMetrics
    hit: bool | None
    recorders: dict[str, dict[str, str]] = Field(default_factory=dict)
    segments: dict[str, tuple[date, date]] = Field(default_factory=dict)
    gap: str = ''


class DateRange(Contract):
    start: date
    end: date


class WalkForwardInput(Contract):
    evaluation_id: str
    experiment_id: str
    experiment: ExperimentInput
    trigger: list[Trigger] = Field(min_length=1)
    assessment_window: DateRange
    calendar_sha256: str
    windows: list[Window] = Field(max_length=3)
    calendar_gap: str
    rule: RollingRule


class WalkForwardReport(Contract):
    method_id: Literal['walk_forward'] = 'walk_forward'
    status: Literal['stopped', 'passed', 'insufficient']
    summary: str
    source_artifact_ids: list[str] = Field(min_length=2, max_length=2)
    trigger: list[Trigger]
    assessment_window: DateRange
    development_window: DateRange
    windows: list[WindowResult] = Field(max_length=3)
    valid_windows: int = Field(ge=0, le=3)
    hits: int = Field(ge=0, le=3)
    rule: RollingRule
    method: str
    limitations: list[str]

    @model_validator(mode='after')
    def measured_status(self):
        valid = hits = 0
        for window in self.windows:
            train, scored = window.train, window.validation
            covered = min(train.valid_days, scored.valid_days) >= self.rule.min_valid_days
            if covered and (train.mean_gain is None or scored.mean_gain is None):
                raise ValueError('有效窗口缺少两期的配对 Rank IC 增益')
            hit = (train.mean_gain >= self.rule.min_train_gain
                   and scored.mean_gain <= self.rule.max_validation_gain) if covered else None
            if window.hit is not hit:
                raise ValueError('窗口命中状态与样本覆盖或增益不一致')
            valid += int(covered)
            hits += int(hit is True)
        status = ('stopped' if hits >= 2 else 'passed') if valid == 3 else 'insufficient'
        if (len({window.number for window in self.windows}) != len(self.windows)
                or (self.valid_windows, self.hits, self.status) != (valid, hits, status)):
            raise ValueError('滚动报告的覆盖、命中数或停止状态不一致')
        return self


def missing(field):
    return ResearchError('MISSING_WALK_FORWARD_INPUT', f'Walk-forward 缺少冻结输入 {field}。请重新运行对应的实验或模型回测。')


def backtest_trigger(evaluation):
    metrics = {group['group']: group.get('metrics') or {} for group in evaluation.groups}
    comparable, triggers = [], []
    for key in ('rank_ic', 'cumulative_return'):
        control, experiment = (metrics[group].get(key) for group in ('control', 'experiment'))
        if not all(map(finite, (control, experiment))):
            continue
        comparable.append(key)
        gain = round(experiment - control, 12)
        if ((key == 'rank_ic' and experiment >= .08 and gain >= .08)
                or (key == 'cumulative_return' and experiment >= .50 and gain >= .10)):
            triggers.append(Trigger(metric=key, control=control, experiment=experiment, gain=gain))
    if not comparable:
        raise missing('StageEvaluation.groups[].metrics 的配对 rank_ic 或 cumulative_return')
    if not triggers:
        raise ResearchError('WALK_FORWARD_NOT_TRIGGERED', '实验组未达到异常高表现门槛，跳过滚动检测。')
    return triggers


def preflight(action, params):
    require_types(action, ('StageEvaluation', 'StageExperiment'), minimum=2, maximum=2)
    sources = {artifact['type']: artifact for artifact in action.artifacts}
    if len(sources) != 2:
        raise ResearchError('INCOMPATIBLE_ARTIFACT', '需要一份模型回测及其直接来源实验，各一份。')
    evaluated, trained = sources['StageEvaluation'], sources['StageExperiment']
    for artifact in sources.values():
        metadata = artifact.get('metadata') or {}
        if not artifact.get('node_stage') or not isinstance(metadata.get('stage_lineage'), dict) or not metadata.get('iteration'):
            raise missing(artifact['type'] + ' 的 node_stage、metadata.stage_lineage 和 metadata.iteration')
    lineage, iteration = inherited(evaluated)
    source_lineage, source_iteration = inherited(trained)
    if (any(artifact.get('session_id') != action.session['id'] for artifact in sources.values())
            or not source_lineage.get('hypothesis') or iteration != source_iteration
            or evaluated.get('input_artifact_ids') != [trained['id']]
            or source_lineage.get('experiment') != trained['id']
            or any(lineage.get(key) != value for key, value in source_lineage.items())
            or lineage.get('evaluation') != evaluated['id']):
        raise ResearchError('INCOMPATIBLE_ARTIFACT', '回测和来源实验须来自本研究、同一轮次、同一假设，且属于同一次模型实验。')
    allowed_parents = {artifact['node_id'] for artifact in sources.values()}
    lineage_ids = set(lineage.values())
    if any(parent['id'] not in allowed_parents
           and set(parent.get('output_artifact_ids', [])).isdisjoint(lineage_ids)
           and (
               trained['id'] not in (parent.get('input_artifact_ids') or [])
               or parent.get('iteration') not in (None, iteration)
           )
           for parent in action.parents):
        raise ResearchError('INCOMPATIBLE_ARTIFACT', '父节点须属于所引用实验的来源链。')

    evaluation = EvaluationOutput.model_validate(evaluated['content'])
    experiment = ExperimentOutput.model_validate(trained['content'])
    if (evaluation.evaluation_status != 'COMPLETED' or not has_both_groups(evaluation.groups)
            or experiment.execution_status != 'COMPLETED' or not has_both_groups(experiment.group_results)):
        raise ResearchError('INCOMPATIBLE_ARTIFACT', '滚动检测需要两组均已完成的实验和回测。')

    payload = (trained['metadata'].get('stage_input') or {})
    settings_data = (payload.get('preparation') or {}).get('settings') or {}
    for key in ('asset_type', 'model', 'market', 'train_start', 'train_end', 'valid_start', 'valid_end',
                'test_start', 'test_end', 'baseline_factors'):
        if key not in settings_data or settings_data[key] is None:
            raise missing('StageExperiment.metadata.stage_input.preparation.settings.' + key)
    if not settings_data['baseline_factors']:
        raise missing('StageExperiment.metadata.stage_input.preparation.settings.baseline_factors 的非空快照')
    if not payload.get('factor_specifications'):
        raise missing('StageExperiment.metadata.stage_input.factor_specifications')
    original = ExperimentInput.model_validate(payload)
    settings = original.preparation.settings
    evaluation_input = evaluated['metadata'].get('stage_input')
    if not evaluation_input or 'experiment' not in evaluation_input:
        raise missing('StageEvaluation.metadata.stage_input.experiment')
    if 'settings' not in experiment.training_metadata:
        raise missing('StageExperiment.content.training_metadata.settings')
    if (EvaluationInput.model_validate(evaluation_input).experiment != experiment
            or experiment.training_metadata.get('settings') != settings.model_dump(mode='json')
            or settings.asset_type != action.session['market'] or original.preparation.status != 'READY'):
        raise ResearchError('INCOMPATIBLE_ARTIFACT', '回测冻结的实验或实验配置与引用的来源不一致。')

    observed = evaluation.metadata.get('evaluation_window')
    if original.research_validation_only or experiment.training_metadata.get('prediction_split', 'test') != 'test':
        raise ResearchError('INCOMPATIBLE_ARTIFACT', '触发回测必须使用来源实验的测试预测。')
    if observed:
        if observed.get('split') != 'test' or not observed.get('start') or not observed.get('end'):
            raise ResearchError('INCOMPATIBLE_ARTIFACT', '触发回测须来自已冻结方案的测试期。')
        assessment = DateRange.model_validate({'start': observed['start'], 'end': observed['end']})
    else:
        if not evaluation.metadata.get('test_start') or not evaluation.metadata.get('test_end'):
            raise missing('StageEvaluation.content.metadata.test_start / test_end')
        assessment = DateRange(start=evaluation.metadata['test_start'], end=evaluation.metadata['test_end'])
    if not settings.test_start <= assessment.start <= assessment.end <= settings.test_end:
        raise ResearchError('DATA_LEAKAGE_RISK', '回测样本超出批准的测试范围。')
    holdout_start = action.session.get('holdout_start')
    if holdout_start and str(settings.valid_end) >= holdout_start:
        raise ResearchError('DATA_LEAKAGE_RISK', '开发窗口触及本研究保留测试集。')

    trigger = backtest_trigger(evaluation)
    try:
        calendar = calendar_path(settings).read_bytes()
    except OSError:
        raise ResearchError('INSUFFICIENT_COVERAGE', '本地行情缺少 qlib_cn/calendars/day.txt，无法冻结滚动窗口。') from None
    plan, gap = windows(calendar.decode('utf-8-sig').splitlines(), settings)
    rule = RollingRule(**params.model_dump())
    record_input(action, WalkForwardInput(evaluation_id=evaluated['id'], experiment_id=trained['id'],
                                          experiment=original, assessment_window=assessment, trigger=trigger,
                                          calendar_sha256=hashlib.sha256(calendar).hexdigest(),
                                          windows=plan, calendar_gap=gap, rule=rule), lineage, iteration)


async def execute(action, params):
    inp = WalkForwardInput.model_validate((action.frozen or action.metadata)['stage_input'])
    decision, files = await run_windows(inp, action.context, action.events, action.session['id'],
                                        action.metadata['stage_lineage'])
    settings = inp.experiment.preparation.settings
    output = WalkForwardReport(
        status=decision['status'], summary=decision['reason'], source_artifact_ids=[inp.evaluation_id, inp.experiment_id],
        trigger=inp.trigger, assessment_window=inp.assessment_window,
        development_window=DateRange(start=settings.train_start, end=settings.valid_end),
        windows=decision['windows'], valid_windows=decision['valid_windows'], hits=decision['hits'], rule=inp.rule,
        method='在三个不重叠的开发评分窗口前逐窗扩展训练集。每窗重训对照组和实验组，按同日共同有效标的计算 '
               'Spearman Rank IC，逐日等权平均。训练增益 ≥ 0.02 且样本外增益 ≤ 0.005 时命中。',
        limitations=[
            '训练窗互相重叠，停止规则是针对当前方案的诊断标准，未提供独立统计检验或因果证明。',
            '测试期回测仅用于触发已冻结方案的复核。模型和因子保持冻结，后续选参只参考开发期证据。',
            '数据和可用标的限制会影响覆盖。未命中停止规则时，仍需结合其他证据评议方案。',
        ],
    )
    return Result(output, files, output.model_dump(mode='json'))


stage = define_stage(
    __file__,
    description='仅在已完成的测试回测中实验组 Rank IC ≥ 0.08 且高出对照 ≥ 0.08，或累计收益 ≥ 50% 且超对照至少 10 个百分点时使用。'
                '引用一份 StageEvaluation 和它直接引用的一份 StageExperiment，须同研究、同轮、同假设。'
                '常规表现、无配对指标或无冻结配置时跳过。仅在有覆盖理由时重新审批覆盖参数。'
                '以原训练、验证数据重训三窗，保留测试仅供评议。三窗均有效且至少两窗命中时自动汇总并结束研究。',
    parameters=WalkForwardOptions, module_input=WalkForwardInput, output=WalkForwardReport,
    preflight=preflight, execute=execute, worker=True, timeout=7500, artifact_type='StageReport',
)
