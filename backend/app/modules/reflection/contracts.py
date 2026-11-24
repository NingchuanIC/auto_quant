"""Data contracts for the reflection stage."""

from pydantic import Field
from app.contracts.base import Contract, ArtifactReference
from app.integrations.qlib.contracts import FactorSpecification
from app.modules.evaluation.contracts import EvaluationOutput
from app.modules.hypothesis.contracts import HypothesisOutput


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
    proposed_next_experiment_settings: str = ""
    next_factor_specifications: list[FactorSpecification]
    evidence_field: str = Field(default='', exclude_if=lambda value: not value)
    validation_target: str = Field(default='', exclude_if=lambda value: not value)
    decision: str
    rationale: str
