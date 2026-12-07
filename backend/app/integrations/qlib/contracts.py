from typing import Any, Literal
from pydantic import Field
from app.contracts.base import Contract, ArtifactReference

class NativeConfig(Contract):
    class_: str = Field(alias="class")
    module_path: str
    kwargs: dict[str, Any] = Field(default_factory=dict)

class FactorSpecification(Contract):
    factor_id: str
    factor_name: str
    description: str
    hypothesis: str
    expression_type: str = "qlib"
    qlib_expression: str | None = None
    required_fields: list[str]
    lookback_window: int = Field(ge=0)
    frequency: str = "day"
    expected_direction: str = "positive"
    implementation_type: Literal["QLIB_EXPRESSION", "QLIB_CUSTOM_OPERATOR", "CUSTOM_PYTHON"]
    submission_role: Literal['original_seed', 'seed_revision', 'derived_candidate'] | None = Field(
        default=None, exclude_if=lambda value: value is None,
    )

class QlibDataConfig(Contract):
    provider_uri: str | None = None
    region: str = "cn"
    instruments: str | list[str] | None = None
    market: str | None = None
    frequency: str = "day"
    data_start_time: str | None = None
    data_end_time: str | None = None
    fit_start_time: str | None = None
    fit_end_time: str | None = None
    handler: NativeConfig | None = None
    feature_expressions: list[str] = Field(default_factory=list)
    feature_names: list[str] = Field(default_factory=list)
    label_expressions: list[str] = Field(default_factory=list)
    label_names: list[str] = Field(default_factory=list)
    processors: list[NativeConfig] = Field(default_factory=list)
    train_segment: tuple[str, str] | None = None
    validation_segment: tuple[str, str] | None = None
    test_segment: tuple[str, str] | None = None
    dataset_version: str | None = None

class QlibTask(Contract):
    model: NativeConfig | None = None
    dataset: NativeConfig | None = None
    record: list[NativeConfig] = Field(default_factory=list)

class QlibExperimentConfig(Contract):
    qlib_init: dict[str, Any] = Field(default_factory=dict)
    task: QlibTask = Field(default_factory=QlibTask)
    portfolio_analysis: dict[str, Any] = Field(default_factory=dict)
    config_version: str = "1"

class PortfolioAnalysisConfig(Contract):
    strategy: NativeConfig | None = None
    executor: NativeConfig | None = None
    backtest: dict[str, Any] = Field(default_factory=dict)

class RecorderAssociation(Contract):
    run_id: str
    iteration_id: str
    experiment_ref: ArtifactReference
    recorder_ref: ArtifactReference

def feature_config(factors: list[FactorSpecification]) -> dict[str, list[list[str]]]:
    if any(f.implementation_type != "QLIB_EXPRESSION" or not f.qlib_expression for f in factors):
        raise ValueError("Only native expressions can be mapped; custom code requires a trusted adapter")
    return {"feature": [[f.qlib_expression for f in factors], [f.factor_name for f in factors]]}

def compose_task(model: NativeConfig, dataset: NativeConfig, records: list[NativeConfig]) -> dict[str, Any]:
    """Compose native-shaped task dictionaries without resolving or importing classes."""
    return QlibTask(model=model, dataset=dataset, record=records).model_dump(mode="json", by_alias=True)
