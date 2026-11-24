"""Data contracts for the experiment stage."""

from pydantic import Field
from app.contracts.base import Contract, ArtifactReference
from app.integrations.qlib.contracts import FactorSpecification, QlibDataConfig, QlibExperimentConfig
from app.modules.preparation.contracts import PreparationOutput


class RankICSource(Contract):
    session_id: str
    evaluation_id: str | None = Field(default=None, exclude_if=lambda v: v is None)
    window_number: int | None = Field(default=None, ge=1, le=3, exclude_if=lambda v: v is None)
    # V2 identifies a branch by its lineage of committed stage artifacts.
    stage_lineage: dict[str, str]


class ExperimentInput(Contract):
    preparation: PreparationOutput
    factor_specifications: list[FactorSpecification]
    data_config: QlibDataConfig = Field(default_factory=QlibDataConfig)
    experiment_config: QlibExperimentConfig = Field(default_factory=QlibExperimentConfig)
    run_id: str
    iteration_id: str
    research_validation_only: bool = False
    rank_ic_source: RankICSource | None = None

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
