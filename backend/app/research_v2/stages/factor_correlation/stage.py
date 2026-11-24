from typing import Literal

from pydantic import Field

from app.contracts.base import Contract

from ..definition import define_stage
from ..factor_diagnostics import (
    Correlation, Coverage, DiagnosticInput, DiagnosticOptions, DiagnosticReport, Factor,
    diagnostic_preflight, run_diagnostic,
)


class PairCorrelation(Contract):
    candidate: Factor
    baseline: Factor
    coverage: Coverage
    mean_daily_value_rank_correlation: Correlation | None
    daily_ic_correlation: Correlation | None
    forward_spread_correlation: Correlation | None
    gaps: list[str]


class CorrelationReport(DiagnosticReport):
    method_id: Literal['factor_correlation'] = 'factor_correlation'
    comparisons: list[PairCorrelation] = Field(min_length=1)


async def execute(action, params):
    return await run_diagnostic(action, 'factor_correlation', DiagnosticInput, CorrelationReport)


stage = define_stage(
    __file__,
    description='检验新增因子与冻结基准因子是否在原始排序、逐日 IC 和理论分组收益上同向变化。'
                '验证期引用一份已完成的 StageExperiment；测试期还须引用该实验直接生成的同轮同假设 StageEvaluation。'
                '公式、配对 Recorder 或样本范围缺失时跳过。验证期可重新审批覆盖门槛；测试期固定门槛，仅评议冻结方案。'
                '收益是最高与最低各约 20% 标的的等权前瞻标签差，不能解释为模型组合回测收益。',
    parameters=DiagnosticOptions, module_input=DiagnosticInput, output=CorrelationReport,
    preflight=diagnostic_preflight, execute=execute, worker=True, artifact_type='StageReport',
)
