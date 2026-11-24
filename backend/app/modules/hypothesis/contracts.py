"""Data contracts for the hypothesis stage."""

from typing import Literal

from pydantic import Field, model_serializer, model_validator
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


MeasurementMetric = Literal['ic', 'rank_ic', 'quantile_returns', 'low_minus_rest']


class MeasurementRequest(Contract):
    """Explicit observational settings carried forward to the registered measurement stage."""
    sample: Literal['validation', 'test'] | None = None
    metrics: list[MeasurementMetric] = Field(default_factory=list, max_length=4)
    quantiles: int | None = Field(default=None, ge=2, le=10, strict=True)
    return_basis: Literal['gross'] | None = None

    @model_validator(mode='after')
    def unique_metrics(self):
        if len(set(self.metrics)) != len(self.metrics):
            raise ValueError('重复的实测指标')
        return self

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
    measurement_request: MeasurementRequest | None = None
    model_interpretation: str = ""
    data_interpretation: str = ""

    @model_serializer(mode='wrap')
    def preserve_approved_artifact(self, handler):
        data = handler(self)
        if self.measurement_request is None:
            data.pop('measurement_request', None)
        return data
