"""Approved measurements of a registered factor against forward outcomes."""
import os
from typing import Literal

from pydantic import Field, model_validator

from app.contracts.base import Contract
from app.integrations.qlib.expressions import UnsafeExpression, validate_expression
from app.integrations.qlib.labels import LabelHorizon, label_expression
from app.modules.hypothesis.contracts import HypothesisOutput, MeasurementMetric
from app.modules.preparation.contracts import PreparationInput, PreparationOutput, PreparationSettings
from app.modules.preparation.settings import merge_experiment_settings
from app.services.factor_library import FIELD

from .capabilities import Result, dataset, require_types, respect_holdout, run_worker, verify_windows
from .contracts import Market, Pool, ResearchError, Window
from .measurement_statistics import MeasurementStatistics, measurement_daily_path


class MeasurementOptions(Contract):
    sample: Literal['validation', 'test'] = Field(description='Approved validation or test split.')
    metrics: list[MeasurementMetric] = Field(min_length=1, max_length=4)
    quantiles: int | None = Field(default=None, ge=2, le=10, strict=True,
                                  description='Number of within-date groups for quantile_returns.')
    factor_id: str | None = Field(default=None, min_length=1, max_length=160,
                                  description='Factor ID from the hypothesis. Optional for a single factor.')

    @model_validator(mode='after')
    def consistent_metrics(self):
        if len(set(self.metrics)) != len(self.metrics):
            raise ValueError('指标不能重复')
        if bool({'quantile_returns', 'low_minus_rest'}.intersection(self.metrics)) != (self.quantiles is not None):
            raise ValueError('选择分组收益或组间差时须指定 quantiles；仅测相关性时应省略 quantiles。')
        return self


def check_measurement_request(request, options):
    if request is None:
        return
    missing = set(request.metrics).difference(options.metrics)
    if missing:
        raise ResearchError('INVALID_PARAMETERS', '测量缺少假设已登记的指标：' + '、'.join(sorted(missing)))
    if request.sample is not None and request.sample != options.sample:
        raise ResearchError('INVALID_PARAMETERS', f'假设已登记测量样本 {request.sample}')
    if request.quantiles is not None and request.quantiles != options.quantiles:
        raise ResearchError('INVALID_PARAMETERS', f'假设已登记 {request.quantiles} 个分组')


class MeasurementInput(MeasurementOptions):
    hypothesis_id: str
    factor_id: str
    expression: str
    market: Market
    pool: Pool
    label_horizon_days: LabelHorizon
    label_expression: str
    window: Window
    instrument_limit: int | None


class MeasurementOutput(MeasurementInput):
    statistics: MeasurementStatistics


def settings_from_hypothesis(artifact, hypothesis, market):
    defaults = PreparationSettings(asset_type=market, market='main_dev' if market == 'future' else 'test250')
    prior = artifact['metadata']['stage_input'].get('context', {}).get('previous_settings')
    return merge_experiment_settings(prior or defaults.model_dump(mode='json'), hypothesis.experiment_settings)


def measurement_preflight(action, params):
    require_types(action, ('StageHypothesis', 'StagePreparation'))
    source, = action.artifacts
    market = action.session['market']
    lineage = {**source['metadata']['stage_lineage'], source['node_stage']: source['id']}
    if source['type'] == 'StageHypothesis':
        hypothesis = HypothesisOutput.model_validate(source['content'])
        settings = PreparationSettings.model_validate(settings_from_hypothesis(source, hypothesis, market))
    else:
        prepared = PreparationOutput.model_validate(source['content'])
        approved = PreparationInput.model_validate(source['metadata']['stage_input'])
        if prepared.status != 'READY' or prepared.settings != approved.settings:
            raise ResearchError('INCOMPATIBLE_ARTIFACT', '需要设置与审批一致且就绪的准备产物')
        hypothesis, settings = approved.hypothesis, approved.settings
    check_measurement_request(hypothesis.measurement_request, params)
    if settings.asset_type != market:
        raise ResearchError('INCOMPATIBLE_DATASET', '来源设置与会话市场不一致')
    if (os.environ.get('QUANT_TRIAL_MODE') == '1' and settings.market == 'all'
            and (settings.instrument_limit is None or settings.instrument_limit > 1000)):
        raise ResearchError('RESOURCE_LIMIT', '试用版全市场股票研究最多选择 1000 个标的')
    factors = [f for f in hypothesis.factor_specifications if params.factor_id is None or f.factor_id == params.factor_id]
    if len(factors) != 1:
        raise ResearchError('INVALID_FACTOR', '请从来源假设中选择唯一的 factor_id')
    factor = factors[0]
    if factor.implementation_type != 'QLIB_EXPRESSION' or not factor.qlib_expression:
        raise ResearchError('INVALID_FACTOR', '测量需要已登记的 Qlib 因子表达式')
    try:
        validate_expression(factor.qlib_expression, market)
    except UnsafeExpression as exc:
        raise ResearchError('INVALID_FACTOR', str(exc)) from None
    holdout = Window(start=settings.test_start, end=settings.test_end).model_dump(mode='json')
    if action.session.get('holdout') and action.session['holdout'] != holdout:
        raise ResearchError('DATA_LEAKAGE_RISK', '此设置与本会话已冻结的测试窗口不一致')
    respect_holdout(action.session, settings.valid_end)
    window = (Window(start=settings.valid_start, end=settings.valid_end) if params.sample == 'validation'
              else Window.model_validate(holdout))
    fields = {'$close', *(f.lower() for f in FIELD.findall(factor.qlib_expression))}
    data, dates = dataset(market, settings.market, fields)
    verify_windows([window], dates, settings.label_horizon_days + 2)
    inp = MeasurementInput(**params.model_dump(exclude={'factor_id'}), factor_id=factor.factor_id,
                           hypothesis_id=lineage['hypothesis'], expression=factor.qlib_expression, market=market,
                           pool=settings.market, label_horizon_days=settings.label_horizon_days,
                           label_expression=label_expression(settings.label_horizon_days), window=window,
                           instrument_limit=settings.instrument_limit)
    action.metadata.update(stage_input=inp.model_dump(mode='json'), stage_lineage=lineage,
                           iteration=source['metadata']['iteration'], dataset=data, holdout=holdout,
                           research_end=window.end.isoformat() if params.sample == 'validation' else None,
                           research_settings=settings.model_dump(mode='json', exclude={'baseline_factors'}))


async def run_measurement(action, params):
    inp = MeasurementInput.model_validate(action.metadata['stage_input'])
    stats = await run_worker('factor_outcomes', action, {**inp.model_dump(mode='json'), 'daily_output_id': action.context.run_id})
    output = MeasurementOutput(**inp.model_dump(), statistics=stats)
    return Result(output, files=[measurement_daily_path(action.context.run_id)], evidence=output.model_dump(mode='json'))
