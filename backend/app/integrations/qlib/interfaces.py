from typing import Protocol
from app.contracts.base import ArtifactReference
from app.integrations.qlib.contracts import QlibDataConfig, QlibExperimentConfig

class DataService(Protocol):
    async def inspect(self, config: QlibDataConfig) -> dict: ...

class ExperimentService(Protocol):
    async def execute(self, config: QlibExperimentConfig, run_id: str, iteration_id: str) -> dict: ...

class EvaluationService(Protocol):
    async def evaluate(self, recorder: ArtifactReference, config: dict) -> dict: ...

class RecorderArtifactReader(Protocol):
    async def retrieve(self, reference: ArtifactReference) -> bytes: ...

class FutureQlibAdapter:
    async def execute(self, *args, **kwargs):
        raise NotImplementedError("Qlib execution is deliberately not implemented")
