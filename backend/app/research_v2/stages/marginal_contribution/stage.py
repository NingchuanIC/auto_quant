from ..definition import define_stage
from ..factor_diagnostics import DiagnosticOptions, DiagnosticInput
from ..experiment_checks import ContributionReport, prediction_preflight, check_executor


stage = define_stage(
    __file__,
    description='引用一份已完成 StageExperiment 计算共同样本上的实验组减基准组配对 IC、Rank IC。'
                '测试期还须引用该实验直接生成的同轮同假设 StageEvaluation，仅用于评议。'
                '多因子增量按整组解释。'
                '缺少配对 Recorder 或足够样本时跳过。'
                '验证期可重新审批覆盖门槛。',
    parameters=DiagnosticOptions, module_input=DiagnosticInput, output=ContributionReport,
    preflight=prediction_preflight, execute=check_executor('marginal_contribution', DiagnosticInput, ContributionReport),
    worker=True, artifact_type='StageReport',
)
