from ...capabilities import Result, require_types, run_worker
from ...contracts import ResearchError
from ..common import settings_from_hypothesis
from ..common import checked_hypothesis, inherited, record_input
from ..definition import define_stage
from app.contracts.base import Contract
from pydantic import Field
from app.core.config import FUTURE_DATA_ROOT, STOCK_DATA_ROOT
from app.integrations.qlib.experiment import ExperimentError
from app.modules.hypothesis.contracts import HypothesisOutput
from app.modules.preparation.contracts import PreparationInput, PreparationOutput, PreparationSettings
from app.services.compute_queue import validate_trial_settings
import os


class PreparationOptions(Contract):
    settings: PreparationSettings | None = Field(
        default=None,
        description='可选配置覆盖项；仅填写需要覆盖的字段（如 market、model），未指定日期区间时请省略日期字段以自动采用当前数据集默认切分，或先调用 inspect_dataset 查询真实覆盖区间。',
    )


def preparation_preflight(action, params):
    require_types(action, ('StageHypothesis',))
    artifact, = action.artifacts
    market = action.session['market']
    hypothesis = checked_hypothesis(HypothesisOutput.model_validate(artifact['content']), market)
    prior = artifact['metadata']['stage_input'].get('context', {}).get('previous_settings')
    settings = settings_from_hypothesis(artifact, hypothesis, market)
    overrides = params.settings.model_dump(mode='json', exclude_unset=True) if params.settings else {}
    requested_horizon = hypothesis.experiment_settings.get('label_horizon_days')
    if requested_horizon and overrides.get('label_horizon_days', requested_horizon) != requested_horizon:
        raise ResearchError('INCOMPATIBLE_LABEL', f'已确认的研究假设使用 {requested_horizon} 日收益。请先修改研究假设，再改变标签期限。')
    if overrides.get('baseline_factors') is not None:
        raise ResearchError('INVALID_FACTOR_POOL', '请引用因子库中的因子 ID，基准因子定义由系统加载')
    settings = PreparationSettings.model_validate({**settings, **overrides})
    if settings.asset_type != market:
        raise ResearchError('INCOMPATIBLE_DATASET', '实验设置必须使用当前研究市场')
    if os.environ.get('QUANT_TRIAL_MODE') == '1':
        try:
            validate_trial_settings(settings)
        except ExperimentError as exc:
            raise ResearchError('RESOURCE_LIMIT', str(exc)) from None
    previous = action.frozen['stage_input']['settings']['baseline_factors'] if action.frozen else None
    try:
        # Keep the earlier approved baseline definitions when the selection stays the same.
        if previous is None and prior and settings.baseline_factor_ids == prior.get('baseline_factor_ids'):
            previous = prior.get('baseline_factors')
        baseline = previous if previous is not None else action.library.resolve(market, settings.baseline_factor_ids)
    except ValueError as exc:
        raise ResearchError('INVALID_FACTOR_POOL', str(exc)) from None
    settings = settings.model_copy(update={'baseline_factors': baseline, 'baseline_factor_ids': [item['id'] for item in baseline]})
    root = FUTURE_DATA_ROOT if market == 'future' else STOCK_DATA_ROOT
    cal_file = root / 'qlib_cn' / 'calendars' / 'day.txt'
    if not cal_file.is_file():
        raise ResearchError('INSUFFICIENT_COVERAGE', '当前市场缺少本地行情与交易日历')
    cal_days = [line.strip() for line in cal_file.read_text(encoding='utf-8-sig').splitlines() if line.strip()]
    if cal_days:
        from datetime import date as _date, timedelta as _td
        c_first, c_last = _date.fromisoformat(cal_days[0]), _date.fromisoformat(cal_days[-1])
        if settings.train_start < c_first - _td(days=7) or settings.test_end > c_last + _td(days=7):
            raise ResearchError(
                'INSUFFICIENT_COVERAGE',
                f'所设日期区间（{settings.train_start} 至 {settings.test_end}）不在本地数据日历（{c_first} 至 {c_last}）覆盖范围内；'
                f'请省略日期字段以采用当前数据集默认切分，或调用 inspect_dataset 查看有效区间。',
            )
    lineage, iteration = inherited(artifact)
    record_input(action, PreparationInput(hypothesis=hypothesis, settings=settings), lineage, iteration)


async def run_preparation(action, params):
    output = PreparationOutput.model_validate(await run_worker('prepare', action, {
        'input': action.metadata['stage_input'], 'context': action.context.model_dump(mode='json'),
    }))
    evidence = {'status': output.status, 'data_status': output.data_status, 'model_status': output.model_status,
                'checks_passed': sum(item.status == 'READY' for item in [*output.requirements, *output.factors]),
                'checks_total': len(output.requirements) + len(output.factors)}
    if output.status != 'READY':
        reasons = [f'{item.name}：{item.detail}' for item in output.requirements if item.status != 'READY']
        reasons += [f'{item.name}：{item.detail}' for item in output.factors if item.status != 'READY']
        detail = '；'.join(dict.fromkeys(reasons))[:600] or output.data_detail or output.model_detail
        return Result(output, evidence=evidence, error=ResearchError('PREPARATION_BLOCKED', detail or '实验准备未就绪'))
    return Result(output, evidence=evidence)


stage = define_stage(
    __file__, description='引用一份 StageHypothesis。通过原准备模块校验行情、因子和实验设置；parameters 可省略，以采用假设建议及市场默认值。',
    parameters=PreparationOptions, module_input=PreparationInput, output=PreparationOutput,
    preflight=preparation_preflight, execute=run_preparation, worker=True,
)
