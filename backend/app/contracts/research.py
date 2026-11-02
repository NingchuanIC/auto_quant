from app.contracts.base import Contract, ArtifactReference
from app.integrations.qlib.contracts import FactorSpecification, QlibDataConfig, QlibExperimentConfig
from pydantic import Field
from pydantic import model_validator
from datetime import date
from typing import Literal

class HypothesisInput(Contract):
    research_request: str
    context: dict = Field(default_factory=dict)
    constraints: list[str] = Field(default_factory=list)
    available_data: list[str] = Field(default_factory=list)
    iteration_id: str


class DataRequirement(Contract):
    name: str = Field(min_length=1)
    description: str = Field(min_length=1)
    frequency: str = Field(min_length=1)
    source: str = Field(min_length=1)

class FormulaDescription(Contract):
    expression: str = Field(min_length=1)
    variables: dict[str, str]
    explanation: str = Field(min_length=1)
    factor_id: str | None = None

class HypothesisOutput(Contract):
    hypothesis_id: str
    hypothesis_description: str
    factor_specifications: list[FactorSpecification]
    required_variables: list[str]
    expected_effect: str
    assumptions: list[str]
    rationale: str
    detailed_explanation: str = ""
    data_requirements: list[DataRequirement] = Field(default_factory=list)
    formulas: list[FormulaDescription] = Field(default_factory=list)
    source: str = "MOCK"
    experiment_settings: dict = Field(default_factory=dict)
    model_interpretation: str = ""
    data_interpretation: str = ""


class PreparationSettings(Contract):
    model: Literal["LightGBM", "XGBoost", "LinearModel", "MLP"] = "LightGBM"
    market: Literal["csi300", "csi500", "all"] = "csi300"
    instrument_limit: int | None = Field(default=None, ge=1, le=3000)
    max_depth: int = Field(default=8, ge=1, le=32)
    num_leaves: int = Field(default=210, ge=2, le=2048)
    learning_rate: float = Field(default=0.2, gt=0, le=1)
    num_boost_round: int = Field(default=1000, ge=1, le=100000)
    early_stopping_rounds: int = Field(default=50, ge=1, le=10000)
    linear_estimator: Literal['ols', 'nnls', 'ridge', 'lasso'] = 'ols'
    linear_alpha: float = Field(default=0.0, ge=0)
    linear_fit_intercept: bool = False
    mlp_learning_rate: float = Field(default=0.001, gt=0, le=1)
    mlp_max_steps: int = Field(default=300, ge=1, le=100000)
    mlp_batch_size: int = Field(default=2000, ge=2, le=100000)
    mlp_hidden_size: int = Field(default=256, ge=1, le=4096)
    mlp_early_stop_rounds: int = Field(default=50, ge=1, le=10000)
    mlp_eval_steps: int = Field(default=20, ge=1, le=10000)
    mlp_optimizer: Literal['gd', 'adam'] = 'gd'
    mlp_weight_decay: float = Field(default=0.0, ge=0)
    train_start: date = date(2008, 1, 1)
    train_end: date = date(2014, 12, 31)
    valid_start: date = date(2015, 1, 1)
    valid_end: date = date(2016, 12, 31)
    test_start: date = date(2017, 1, 1)
    test_end: date = date(2020, 8, 1)
    @model_validator(mode="after")
    def chronological(self):
        if self.linear_estimator in ('ols', 'nnls') and self.linear_alpha != 0:
            raise ValueError('OLS 和 NNLS 不支持非零正则强度')
        if not self.train_start <= self.train_end < self.valid_start <= self.valid_end < self.test_start <= self.test_end:
            raise ValueError("训练、验证、测试区间必须按顺序且不能重叠")
        return self

class PreparationInput(Contract):
    hypothesis: HypothesisOutput
    settings: PreparationSettings = Field(default_factory=PreparationSettings)

class PreparedFactor(Contract):
    name: str
    category: str
    required_fields: list[str]
    status: str
    detail: str
    expression: str | None = None

class PreparedRequirement(Contract):
    name: str
    kind: Literal["field", "instruments", "calendar", "instruments_and_calendar", "label", "unknown"]
    status: Literal["READY", "MISSING"]
    detail: str

class PreparationOutput(Contract):
    factor_names: list[str]
    required_data: list[str]
    notes: list[str]
    status: str
    model_status: str = "MOCK"
    model_detail: str = ""
    data_status: str = "MOCK"
    data_detail: str = ""
    factors: list[PreparedFactor] = Field(default_factory=list)
    requirements: list[PreparedRequirement] = Field(default_factory=list)
    settings: PreparationSettings = Field(default_factory=PreparationSettings)

class ImplementationInput(Contract):
    hypothesis: HypothesisOutput
    preparation: PreparationOutput
    factor_specifications: list[FactorSpecification]
    available_data_fields: list[str]
    qlib_compatibility_context: dict = Field(default_factory=dict)

class ImplementationOutput(Contract):
    qlib_feature_config: dict
    expression_definitions: list[str]
    custom_operator_refs: list[ArtifactReference] = Field(default_factory=list)
    required_data_config: dict
    artifact_refs: list[ArtifactReference]
    language: str = "Qlib expression"
    required_dependencies: list[str] = Field(default_factory=lambda: ["qlib (future only)"])
    factor_names: list[str]
    implementation_metadata: dict

class ValidationInput(Contract):
    implementation: ImplementationOutput
    force_failure: bool = False

class ValidationOutput(Contract):
    status: str
    qlib_compatibility: str
    schema_check_results: dict
    data_check_results: dict
    temporal_check_results: dict
    warnings: list[str]
    errors: list[str]
    validated_artifact_refs: list[ArtifactReference] = Field(default_factory=list)

class ExperimentInput(Contract):
    preparation: PreparationOutput
    factor_specifications: list[FactorSpecification]
    data_config: QlibDataConfig = Field(default_factory=QlibDataConfig)
    experiment_config: QlibExperimentConfig = Field(default_factory=QlibExperimentConfig)
    run_id: str
    iteration_id: str

class ExperimentOutput(Contract):
    experiment_ref: ArtifactReference
    recorder_ref: ArtifactReference
    model_artifact: ArtifactReference
    dataset_config_artifact: ArtifactReference
    prediction_artifact: ArtifactReference
    label_artifact: ArtifactReference
    training_metadata: dict
    execution_status: str
    group_results: list[dict] = Field(default_factory=list)

class EvaluationInput(Contract):
    experiment: ExperimentOutput
    strategy_config: dict = Field(default_factory=dict)
    backtest_config: dict = Field(default_factory=dict)
    benchmark: str | None = None
    evaluation_criteria: dict = Field(default_factory=dict)

class EvaluationOutput(Contract):
    signal_analysis_results: dict
    portfolio_analysis_results: dict
    benchmark_comparison: dict
    evaluation_artifacts: list[ArtifactReference]
    metadata: dict
    warnings: list[str]
    evaluation_status: str
    groups: list[dict] = Field(default_factory=list)

class ReflectionInput(Contract):
    evaluation: EvaluationOutput
    factors: list[FactorSpecification]
    artifact_refs: list[ArtifactReference] = Field(default_factory=list)
    experiment_history: list[dict] = Field(default_factory=list)
    experiment_settings: dict = Field(default_factory=dict)
    hypothesis: HypothesisOutput | None = None

class ReflectionOutput(Contract):
    evidence_summary: str
    hypothesis_assessment: str
    limitations: list[str]
    proposed_improvements: list[str]
    proposed_next_hypothesis: str
    next_factor_specifications: list[FactorSpecification]
    decision: str
    rationale: str

