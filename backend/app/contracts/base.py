from abc import ABC, abstractmethod
from typing import Generic, TypeVar
from pydantic import BaseModel, ConfigDict

class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid")

class ExecutionContext(Contract):
    run_id: str
    iteration_id: str
    correlation_id: str

I = TypeVar("I", bound=Contract)
O = TypeVar("O", bound=Contract)

class ResearchModule(ABC, Generic[I, O]):
    @abstractmethod
    async def execute(self, input_data: I, context: ExecutionContext) -> O: ...

class ArtifactReference(Contract):
    uri: str
    kind: str
    availability: str = "mock_placeholder"
