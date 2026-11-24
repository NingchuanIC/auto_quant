"""Data contracts for the reflection stage."""

from pydantic import Field, model_validator
from app.contracts.base import Contract, ArtifactReference
from app.integrations.qlib.contracts import FactorSpecification
from app.modules.evaluation.contracts import EvaluationOutput
from app.modules.hypothesis.contracts import HypothesisOutput


class ReflectionInput(Contract):
    evaluation: EvaluationOutput | None = None
    factors: list[FactorSpecification]
    artifact_refs: list[ArtifactReference] = Field(default_factory=list)
    experiment_history: list[dict] = Field(default_factory=list)
    experiment_settings: dict = Field(default_factory=dict)
    hypothesis: HypothesisOutput | None = None

    @model_validator(mode='after')
    def has_observations(self):
        if self.evaluation is None and not self.experiment_history:
            raise ValueError('研究反思需要已有评估或验证期诊断。')
        return self


class ReflectionOutput(Contract):
    evidence_summary: str
    hypothesis_assessment: str
    limitations: list[str]
    proposed_improvements: list[str]
    proposed_next_hypothesis: str
    proposed_next_experiment_settings: str = ""
    next_factor_specifications: list[FactorSpecification]
    decision: str
    rationale: str
