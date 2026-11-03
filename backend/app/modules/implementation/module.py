"""Stage interface and implementations for implementation."""

from app.modules.implementation.contracts import ImplementationInput, ImplementationOutput
from app.contracts.base import ResearchModule, ExecutionContext, ArtifactReference
from app.integrations.qlib.contracts import FactorSpecification, feature_config

class ImplementationModule(ResearchModule[ImplementationInput, ImplementationOutput]):
    pass
class MockImplementation(ImplementationModule):
    async def execute(self, input_data: ImplementationInput, context: ExecutionContext) -> ImplementationOutput:
        factors = input_data.factor_specifications
        native = [f for f in factors if f.implementation_type == "QLIB_EXPRESSION" and f.qlib_expression]
        return ImplementationOutput(qlib_feature_config=feature_config(native) if native else {}, expression_definitions=[f.qlib_expression for f in native if f.qlib_expression], required_data_config={"fields": input_data.available_data_fields}, artifact_refs=[ArtifactReference(uri="mock://feature-config", kind="feature_config")], factor_names=[f.factor_name for f in factors], implementation_metadata={"mode": "MOCK", "executed": False, "unmapped_factors": len(factors) - len(native)})
class FutureImplementation(ImplementationModule):
    async def execute(self, input_data: ImplementationInput, context: ExecutionContext) -> ImplementationOutput:
        raise NotImplementedError
