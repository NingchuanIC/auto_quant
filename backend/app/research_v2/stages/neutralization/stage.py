from typing import Literal

from pydantic import Field

from ..definition import define_stage
from ..factor_diagnostics import (
    Factor, NeutralizationInput, NeutralizationOptions, ResidualReport, Risk, diagnostic_preflight, run_diagnostic,
)


class NeutralizationReport(ResidualReport):
    method_id: Literal['neutralization'] = 'neutralization'
    risk: Risk
    controls: list[Factor] = Field(min_length=1)


def preflight(action, params):
    diagnostic_preflight(action, params, NeutralizationInput)


async def execute(action, params):
    return await run_diagnostic(action, 'neutralization', NeutralizationInput, NeutralizationReport)


stage = define_stage(
    __file__,
    description='需要检查新增因子控制指定风险暴露后的信号时使用。默认控制截至前一交易日的 20 日实现波动率。'
                'A 股可选历史行业与对数总市值，缺少有可得时点声明的行业和总市值面板时跳过该模式。'
                '验证期引用一份已完成的 StageExperiment；测试期还须引用该实验直接生成的同轮同假设 StageEvaluation。'
                '缺少配对 Recorder 或有效风险覆盖时跳过。验证期可重新审批调整覆盖门槛；测试期仅评议冻结方案。',
    parameters=NeutralizationOptions, module_input=NeutralizationInput, output=NeutralizationReport,
    preflight=preflight, execute=execute, worker=True, artifact_type='StageReport',
)
