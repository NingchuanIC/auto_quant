"""Evaluation stage interface and implementations."""

from typing import Protocol

from app.contracts.base import ArtifactReference, ExecutionContext, ResearchModule
from .contracts import EvaluationInput, EvaluationOutput


class EvaluationModule(ResearchModule[EvaluationInput, EvaluationOutput]):
    pass


class EvaluationBackend(Protocol):
    async def execute(self, input_data: EvaluationInput, context: ExecutionContext) -> EvaluationOutput: ...


class MockEvaluation(EvaluationModule):
    async def execute(self, input_data: EvaluationInput, context: ExecutionContext) -> EvaluationOutput:
        return EvaluationOutput(
            signal_analysis_results={"IC": None, "ICIR": None, "RankIC": None, "RankICIR": None},
            portfolio_analysis_results={"annualized_return": None, "risk_adjusted_return": None, "max_drawdown": None},
            benchmark_comparison={},
            evaluation_artifacts=[ArtifactReference(uri=f"mock://{context.run_id}/{context.iteration_id}/analysis", kind="analysis")],
            metadata={"mode": "MOCK"},
            warnings=["No metrics calculated; all values are placeholders"],
            evaluation_status="SIMULATED",
        )


class FutureEvaluation(EvaluationModule):
    async def execute(self, input_data: EvaluationInput, context: ExecutionContext) -> EvaluationOutput:
        raise NotImplementedError


class RealEvaluation(EvaluationModule):
    def __init__(self, backend: EvaluationBackend):
        self.backend = backend

    async def execute(self, input_data: EvaluationInput, context: ExecutionContext) -> EvaluationOutput:
        return await self.backend.execute(input_data, context)
