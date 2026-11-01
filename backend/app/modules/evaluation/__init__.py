from app.contracts.research import *
from app.contracts.base import Contract, ResearchModule, ExecutionContext, ArtifactReference
from pydantic import Field

class EvaluationModule(ResearchModule[EvaluationInput, EvaluationOutput]): pass
class MockEvaluation(EvaluationModule):
    async def execute(self, input_data: EvaluationInput, context: ExecutionContext) -> EvaluationOutput:
        return EvaluationOutput(signal_analysis_results={"IC": None, "ICIR": None, "RankIC": None, "RankICIR": None}, portfolio_analysis_results={"annualized_return": None, "risk_adjusted_return": None, "max_drawdown": None}, benchmark_comparison={}, evaluation_artifacts=[ArtifactReference(uri=f"mock://{context.run_id}/{context.iteration_id}/analysis", kind="analysis")], metadata={"mode": "MOCK"}, warnings=["No metrics calculated; all values are placeholders"], evaluation_status="SIMULATED")
class FutureEvaluation(EvaluationModule):
    async def execute(self, input_data: EvaluationInput, context: ExecutionContext) -> EvaluationOutput: raise NotImplementedError

class RealEvaluation(EvaluationModule):
    def __init__(self, backend): self.backend = backend
    async def execute(self, input_data: EvaluationInput, context: ExecutionContext) -> EvaluationOutput: return await self.backend.execute(input_data, context)
