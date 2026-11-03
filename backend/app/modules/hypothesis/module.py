"""Hypothesis stage interface and deterministic offline implementation."""

from app.contracts.base import ExecutionContext, ResearchModule
from app.integrations.qlib.contracts import FactorSpecification
from .contracts import FormulaDescription, HypothesisInput, HypothesisOutput


class HypothesisModule(ResearchModule[HypothesisInput, HypothesisOutput]):
    pass


class MockHypothesis(HypothesisModule):
    async def execute(self, input_data: HypothesisInput, context: ExecutionContext) -> HypothesisOutput:
        factor = FactorSpecification(
            factor_id="momentum10", factor_name="Momentum10",
            description="Illustrative 10-period momentum", hypothesis=input_data.research_request,
            qlib_expression="$close / Ref($close, 10) - 1", required_fields=["$close"],
            lookback_window=10, implementation_type="QLIB_EXPRESSION",
        )
        return HypothesisOutput(
            hypothesis_id=context.iteration_id,
            hypothesis_description="MOCK: " + input_data.research_request,
            factor_specifications=[factor],
            required_variables=["$close"],
            expected_effect="Illustrative only",
            assumptions=["Data availability is not verified"],
            rationale="Deterministic placeholder; no reasoning performed",
            formulas=[FormulaDescription(
                factor_id="momentum10", expression=r"M_t = \frac{P_t}{P_{t-10}} - 1",
                variables={"P_t": "当日收盘价", "P_{t-10}": "10 期前的收盘价"},
                explanation="使用当前及历史收盘价计算示例动量。",
            )],
        )


class FutureHypothesis(HypothesisModule):
    async def execute(self, input_data: HypothesisInput, context: ExecutionContext) -> HypothesisOutput:
        raise NotImplementedError
