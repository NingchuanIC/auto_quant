"""Reflection stage interface and offline implementations."""

from app.contracts.base import ExecutionContext, ResearchModule
from .contracts import ReflectionInput, ReflectionOutput


class ReflectionModule(ResearchModule[ReflectionInput, ReflectionOutput]):
    pass


class MockReflection(ReflectionModule):
    async def execute(self, input_data: ReflectionInput, context: ExecutionContext) -> ReflectionOutput:
        return ReflectionOutput(
            evidence_summary="MOCK: no real evidence was generated.",
            hypothesis_assessment="Not assessed",
            limitations=["No data, training, or backtest"],
            proposed_improvements=["Review data and temporal validity"],
            proposed_next_hypothesis="Review 10-day momentum with additional temporal checks",
            next_factor_specifications=input_data.factors,
            decision="REVISE",
            rationale="Placeholder recommendation for human review",
        )


class FutureReflection(ReflectionModule):
    async def execute(self, input_data: ReflectionInput, context: ExecutionContext) -> ReflectionOutput:
        raise NotImplementedError
