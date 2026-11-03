"""Experiment stage interface and implementations."""

from typing import Protocol

from app.contracts.base import ArtifactReference, ExecutionContext, ResearchModule
from .contracts import ExperimentInput, ExperimentOutput


class ExperimentModule(ResearchModule[ExperimentInput, ExperimentOutput]):
    pass


class ExperimentBackend(Protocol):
    async def execute(self, input_data: ExperimentInput, context: ExecutionContext) -> ExperimentOutput: ...


class MockExperiment(ExperimentModule):
    async def execute(self, input_data: ExperimentInput, context: ExecutionContext) -> ExperimentOutput:
        def ref(kind: str) -> ArtifactReference:
            return ArtifactReference(uri=f"mock://{context.run_id}/{context.iteration_id}/{kind}", kind=kind)

        return ExperimentOutput(
            experiment_ref=ref("experiment"),
            recorder_ref=ref("recorder"),
            model_artifact=ref("model"),
            dataset_config_artifact=ref("dataset_config"),
            prediction_artifact=ref("predictions"),
            label_artifact=ref("labels"),
            training_metadata={"mode": "MOCK", "trained": False},
            execution_status="SIMULATED",
        )


class FutureExperiment(ExperimentModule):
    async def execute(self, input_data: ExperimentInput, context: ExecutionContext) -> ExperimentOutput:
        raise NotImplementedError


class RealExperiment(ExperimentModule):
    def __init__(self, backend: ExperimentBackend):
        self.backend = backend

    async def execute(self, input_data: ExperimentInput, context: ExecutionContext) -> ExperimentOutput:
        return await self.backend.execute(input_data, context)
