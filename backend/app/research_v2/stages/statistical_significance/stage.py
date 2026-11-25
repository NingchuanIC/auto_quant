from ..definition import define_stage
from ..factor_diagnostics import DiagnosticOptions, DiagnosticInput
from ..experiment_checks import SignificanceReport, prediction_preflight, check_executor


stage = define_stage(
    __file__,
    description='引用一份已完成 StageExperiment；测试期另需该实验直接生成的同轮同假设 StageEvaluation。'
                '对配对日度 Rank IC 差执行双侧 Newey–West 检验并报告区间、p 值和有效样本。'
                '在 30 日、80% 覆盖及审批门槛以下，或时序方差不可估计时不给显著性结论。'
                '重复验证属于探索，测试仅评议冻结方案。',
    parameters=DiagnosticOptions, module_input=DiagnosticInput, output=SignificanceReport,
    preflight=prediction_preflight, execute=check_executor('statistical_significance', DiagnosticInput, SignificanceReport),
    worker=True, artifact_type='StageReport',
)
