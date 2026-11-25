from ..definition import define_stage
from ..experiment_checks import AblationOptions, AblationInput, AblationReport, ablation_preflight, execute_ablation


stage = define_stage(
    __file__,
    description='引用一份同研究已完成的 StageExperiment，指定其中一个新增 factor_id。'
                '冻结原实验设置，以全量因子为实验组、只移除指定因子为对照组，在两组共同数据加载后去掉列并分别重训。'
                '只用验证期评分。'
                '找不到因子、原训练期或验证样本不足时跳过；每个待移除因子须单独审批。',
    parameters=AblationOptions, module_input=AblationInput, output=AblationReport,
    preflight=ablation_preflight, execute=execute_ablation,
    worker=True, timeout=4200, artifact_type='StageReport',
)
