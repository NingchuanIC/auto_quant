from typing import Literal

from pydantic import Field

from ..definition import define_stage
from ..factor_diagnostics import DiagnosticInput, DiagnosticOptions, Factor, ResidualReport, diagnostic_preflight, run_diagnostic


class OrthogonalizationReport(ResidualReport):
    method_id: Literal['orthogonalization'] = 'orthogonalization'
    controls: list[Factor] = Field(min_length=1)


async def execute(action, params):
    return await run_diagnostic(action, 'orthogonalization', DiagnosticInput, OrthogonalizationReport)


stage = define_stage(
    __file__,
    description='需要检验新增因子去除冻结基准因子的同日线性暴露后是否仍有信号时使用。'
                '验证期引用一份已完成的 StageExperiment；测试期还须引用该实验直接生成的同轮同假设 StageEvaluation。'
                '没有可读因子公式、配对 Recorder 或足够样本时跳过。验证期可重新审批覆盖门槛；测试期仅评议冻结方案。'
                '使用同一批标的与标签比较残差化前后的 IC、Rank IC 和基准暴露，报告解释方差和退化样本。',
    parameters=DiagnosticOptions, module_input=DiagnosticInput, output=OrthogonalizationReport,
    preflight=diagnostic_preflight, execute=execute, worker=True, artifact_type='StageReport',
)
