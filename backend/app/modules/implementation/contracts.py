"""Data contracts for the implementation stage."""

from pydantic import Field
from app.contracts.base import Contract, ArtifactReference
from app.integrations.qlib.contracts import FactorSpecification
from app.modules.hypothesis.contracts import HypothesisOutput
from app.modules.preparation.contracts import PreparationOutput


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
