"""Data contracts for the reflection stage."""

from typing import Literal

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


ReflectionMode = Literal['assessment_only', 'propose_followup']


class RegisteredReflectionInput(ReflectionInput):
    review_request: str = ''
    mode: ReflectionMode | None = None
    aggregate_sections: list[dict] = Field(default_factory=list)
    test_measurements: list[dict] = Field(default_factory=list)
    prior_expressions: list[str] = Field(default_factory=list)

    @model_validator(mode='after')
    def has_observations(self):
        if self.test_measurements:
            if self.mode != 'assessment_only':
                raise ValueError('测试期测量仅用于评议')
            return self
        if self.aggregate_sections:
            return self
        return super().has_observations()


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
