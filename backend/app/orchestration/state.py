"""Serializable state shared by the research workflow nodes."""

from typing import Any, TypedDict


class ResearchState(TypedDict, total=False):
    asset_type: str
    run_id: str
    created_at: str
    thread_id: str
    user_request: str
    current_stage: str
    run_status: str
    iteration_number: int
    iteration_request: str
    experiment_settings_request: str
    iteration_settings_request: str
    iteration_factor_constraints: list[dict]
    iteration_history: list[dict]
    maximum_iterations: int
    approval_mode: str
    approval_stage: str
    revision_feedback: str
    preparation_settings: dict
    hypothesis_result: dict
    preparation_result: dict
    experiment_result: dict
    evaluation_result: dict
    reflection_result: dict
    pending_approval: bool
    require_preparation_confirmation: bool
    outcome: str | None
    error: str | None
    artifact_refs: list[dict]
    module_details: dict[str, Any]

