"""Stage interface and implementations for validation."""

from app.modules.validation.contracts import ValidationInput, ValidationOutput
from app.contracts.base import ResearchModule, ExecutionContext, ArtifactReference

class ValidationModule(ResearchModule[ValidationInput, ValidationOutput]):
    pass
class MockValidation(ValidationModule):
    async def execute(self, input_data: ValidationInput, context: ExecutionContext) -> ValidationOutput:
        failed = input_data.force_failure
        return ValidationOutput(status="FAILED" if failed else "PASSED", qlib_compatibility="NOT_VERIFIED", schema_check_results={"mock": True}, data_check_results={"checked": False}, temporal_check_results={"checked": False}, warnings=["MOCK: no Qlib or temporal checks executed"], errors=["Simulated validation failure"] if failed else [], validated_artifact_refs=[] if failed else input_data.implementation.artifact_refs)
class FutureValidation(ValidationModule):
    async def execute(self, input_data: ValidationInput, context: ExecutionContext) -> ValidationOutput:
        raise NotImplementedError
