from ..definition import define_stage
from ..experiment_checks import SensitivityOptions, SensitivityInput, SensitivityReport, sensitivity_preflight, check_executor


stage = define_stage(
    __file__,
    description='引用 3–6 份同研究、同轮、同假设的已完成 StageExperiment，指定 reference_experiment_id 和 parameter。'
                '锁定模型、因子、样本和其余设置，各取值须不同。'
                '比较相同验证样本上的两组 IC、Rank IC 增量和相对参考点变化。'
                '缺少已训练取值或共同验证样本时跳过。'
                '覆盖调整后可重提审批。',
    parameters=SensitivityOptions, module_input=SensitivityInput, output=SensitivityReport,
    preflight=sensitivity_preflight, execute=check_executor('parameter_sensitivity', SensitivityInput, SensitivityReport),
    worker=True, artifact_type='StageReport',
)
