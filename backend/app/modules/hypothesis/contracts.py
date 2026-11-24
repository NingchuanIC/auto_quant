"""Data contracts for the hypothesis stage."""

from pydantic import Field, model_validator
from app.contracts.base import Contract
from app.integrations.qlib.contracts import FactorSpecification


class HypothesisInput(Contract):
    research_request: str
    experiment_settings_request: str = ""
    context: dict = Field(default_factory=dict)
    constraints: list[str] = Field(default_factory=list)
    available_data: list[str] = Field(default_factory=list)
    iteration_id: str

class DataRequirement(Contract):
    name: str = Field(min_length=1)
    description: str = Field(min_length=1)
    frequency: str = Field(min_length=1)
    source: str = Field(min_length=1)

class FormulaDescription(Contract):
    expression: str = Field(min_length=1)
    variables: dict[str, str]
    explanation: str = Field(min_length=1)
    factor_id: str | None = None


class HypothesisOutput(Contract):
    hypothesis_id: str
    hypothesis_description: str
    factor_specifications: list[FactorSpecification]
    required_variables: list[str]
    expected_effect: str
    assumptions: list[str]
    rationale: str
    detailed_explanation: str = ""
    data_requirements: list[DataRequirement] = Field(default_factory=list)
    formulas: list[FormulaDescription] = Field(default_factory=list)
    source: str = "MOCK"
    experiment_settings: dict = Field(default_factory=dict)
    model_interpretation: str = ""
    data_interpretation: str = ""

    @model_validator(mode='before')
    @classmethod
    def read_legacy_hypothesis(cls, value):
        if isinstance(value, dict) and 'measurement_request' in value:
            return {key: item for key, item in value.items() if key != 'measurement_request'}
        return value
