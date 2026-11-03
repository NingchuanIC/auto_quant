"""Data contracts for the validation stage."""

from pydantic import Field
from app.contracts.base import Contract, ArtifactReference
from app.modules.implementation.contracts import ImplementationOutput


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
