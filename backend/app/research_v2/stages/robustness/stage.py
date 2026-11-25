from ..definition import define_stage
from ..factor_diagnostics import DiagnosticOptions
from ..experiment_checks import RobustnessInput, RobustnessReport, robustness_preflight, check_executor


stage = define_stage(
    __file__,
    description='引用一份已完成 StageExperiment；测试期另需其直接生成的同轮同假设 StageEvaluation。'
                '将冻结样本均分为三个连续交易日子窗，剔除各窗标签越界日期并分别计算配对 IC 与 Rank IC 增量。'
                '缺少配对或有效覆盖时跳过。'
                '验证期可重新审批覆盖门槛。',
    parameters=DiagnosticOptions, module_input=RobustnessInput, output=RobustnessReport,
    preflight=robustness_preflight, execute=check_executor('robustness', RobustnessInput, RobustnessReport),
    worker=True, artifact_type='StageReport',
)
