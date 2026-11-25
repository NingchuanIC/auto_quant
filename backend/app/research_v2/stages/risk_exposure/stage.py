from ..definition import define_stage
from ..factor_diagnostics import NeutralizationOptions, NeutralizationInput
from ..experiment_checks import RiskExposureReport, risk_preflight, check_executor


stage = define_stage(
    __file__,
    description='引用一份已完成 StageExperiment；测试期另需同轮同假设的直接 StageEvaluation。'
                '比较共同样本中两组评分对滞后 20 日波动率，或对有时点声明的股票行业与总市值的截面暴露。'
                '缺少相应风险字段或有效暴露覆盖时跳过。'
                '验证期可重新审批门槛。'
                '结论适用于模型评分。',
    parameters=NeutralizationOptions, module_input=NeutralizationInput, output=RiskExposureReport,
    preflight=risk_preflight, execute=check_executor('risk_exposure', NeutralizationInput, RiskExposureReport),
    worker=True, artifact_type='StageReport',
)
