"""Data contracts for the evaluation stage."""

from pydantic import Field
from app.contracts.base import Contract, ArtifactReference
from app.modules.experiment.contracts import ExperimentOutput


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
