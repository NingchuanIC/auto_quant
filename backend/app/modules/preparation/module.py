"""Stage interface and implementations for preparation."""

from app.contracts.base import ResearchModule, ExecutionContext
from app.modules.preparation.contracts import PreparationInput, PreparationOutput
from typing import Protocol

class PreparationModule(ResearchModule[PreparationInput, PreparationOutput]):
    pass

class MockPreparation(PreparationModule):
    async def execute(self, input_data: PreparationInput, context: ExecutionContext) -> PreparationOutput:
        return PreparationOutput(
            factor_names=[factor.factor_name for factor in input_data.hypothesis.factor_specifications],
            required_data=input_data.hypothesis.required_variables,
            notes=["模拟准备：尚未检查数据、配置实验或执行验证。"],
            status="SIMULATED",
        )

class FuturePreparation(PreparationModule):
    async def execute(self, input_data: PreparationInput, context: ExecutionContext) -> PreparationOutput:
        raise NotImplementedError

class PreparationBackend(Protocol):
    async def prepare(self, input_data: PreparationInput, context: ExecutionContext) -> PreparationOutput: ...

class RealPreparation(PreparationModule):
    def __init__(self, backend: PreparationBackend):
        self.backend = backend

    async def execute(self, input_data: PreparationInput, context: ExecutionContext) -> PreparationOutput:
        return await self.backend.prepare(input_data, context)
