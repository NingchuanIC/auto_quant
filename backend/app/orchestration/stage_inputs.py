"""Translate workflow state into each stage's explicit input contract."""

from app.contracts.base import ExecutionContext
from app.modules.hypothesis.contracts import HypothesisInput, HypothesisOutput
from app.modules.preparation.contracts import PreparationInput, PreparationOutput, PreparationSettings
from app.modules.experiment.contracts import ExperimentInput, ExperimentOutput
from app.modules.evaluation.contracts import EvaluationInput, EvaluationOutput
from app.modules.reflection.contracts import ReflectionInput
from app.orchestration.state import ResearchState


def build_stage_input(stage: str, state: ResearchState, context: ExecutionContext):
    """Keep state-to-contract mapping separate from execution and routing."""
    if stage == "hypothesis":
        feedback = {"review_feedback": state["revision_feedback"]} if state.get("revision_feedback") else {}
        constraints = state.get("iteration_factor_constraints") or []
        if constraints:
            feedback["factor_constraints"] = constraints
        return HypothesisInput(
            research_request=state.get("iteration_request") or state["user_request"],
            experiment_settings_request=("" if state["iteration_number"] > 1 else state.get("experiment_settings_request", "")),
            context={**feedback, "asset_type": state.get('asset_type', 'stock'), "require_executable_factors": state["iteration_number"] > 1},
            iteration_id=context.iteration_id,
        )
    if stage == "preparation":
        return PreparationInput(
            hypothesis=HypothesisOutput.model_validate(state["hypothesis_result"]),
            settings=PreparationSettings.model_validate(state.get("preparation_settings", {})),
        )
    if stage == "experiment":
        return ExperimentInput(
            preparation=PreparationOutput.model_validate(state["preparation_result"]),
            factor_specifications=HypothesisOutput.model_validate(state["hypothesis_result"]).factor_specifications,
            run_id=state["run_id"],
            iteration_id=context.iteration_id,
        )
    if stage == "evaluation":
        return EvaluationInput(experiment=ExperimentOutput.model_validate(state["experiment_result"]))
    hypothesis = HypothesisOutput.model_validate(state["hypothesis_result"])
    return ReflectionInput(
        evaluation=EvaluationOutput.model_validate(state["evaluation_result"]),
        factors=hypothesis.factor_specifications,
        hypothesis=hypothesis,
        experiment_settings=state.get("preparation_settings") or {},
    )
