"""Data contracts for the preparation stage."""

from datetime import date
from typing import Literal
from pydantic import Field, field_validator, model_serializer, model_validator
from app.integrations.qlib.labels import LabelHorizon
from app.contracts.base import Contract
from app.modules.hypothesis.contracts import HypothesisOutput


class PreparationSettings(Contract):
    asset_type: Literal['stock', 'future'] = 'stock'
    label_horizon_days: LabelHorizon = 1
    baseline_factor_ids: list[str] | None = None
    baseline_factors: list[dict] | None = None
    model: Literal["LightGBM", "XGBoost", "LinearModel", "MLP"] = "LightGBM"
    market: Literal["test250", "csi300", "csi500", "all", "main_dev"] = "test250"
    instrument_limit: int | None = Field(default=None, ge=1, le=3000)
    max_depth: int = Field(default=8, ge=1, le=32)
    num_leaves: int = Field(default=210, ge=2, le=2048)
    learning_rate: float = Field(default=0.2, gt=0, le=1)
    num_boost_round: int = Field(default=1000, ge=1, le=100000)
    early_stopping_rounds: int = Field(default=50, ge=1, le=10000)
    linear_estimator: Literal['ols', 'nnls', 'ridge', 'lasso'] = 'ols'
    linear_alpha: float = Field(default=0.0, ge=0)
    linear_fit_intercept: bool = False
    mlp_learning_rate: float = Field(default=0.001, gt=0, le=1)
    mlp_max_steps: int = Field(default=300, ge=1, le=100000)
    mlp_batch_size: int = Field(default=2000, ge=2, le=100000)
    mlp_hidden_size: int = Field(default=256, ge=1, le=4096)
    mlp_early_stop_rounds: int = Field(default=50, ge=1, le=10000)
    mlp_eval_steps: int = Field(default=20, ge=1, le=10000)
    mlp_optimizer: Literal['gd', 'adam'] = 'gd'
    mlp_weight_decay: float = Field(default=0.0, ge=0)
    train_start: date = date(2017, 9, 25)
    train_end: date = date(2018, 6, 29)
    valid_start: date = date(2018, 7, 2)
    valid_end: date = date(2018, 9, 28)
    test_start: date = date(2018, 10, 8)
    test_end: date = date(2019, 4, 26)
    @field_validator('label_horizon_days', mode='before')
    @classmethod
    def valid_horizon(cls, value):
        if type(value) is not int or value not in (1, 5):
            raise ValueError('预测目标仅支持 1 或 5 个交易日')
        return value

    @model_serializer(mode='wrap')
    def preserve_legacy_defaults(self, serialize):
        result = serialize(self)
        # Frozen preflight payloads from earlier versions omitted the implicit one-day target.
        if 'label_horizon_days' not in self.model_fields_set:
            result.pop('label_horizon_days', None)
        return result

    @model_validator(mode="before")
    @classmethod
    def future_date_defaults(cls, values):
        if isinstance(values, dict) and values.get('asset_type') == 'future':
            original = {'train_start':date(2008,1,1), 'train_end':date(2014,12,31), 'valid_start':date(2015,1,1),
                        'valid_end':date(2016,12,31), 'test_start':date(2017,1,1), 'test_end':date(2020,8,1)}
            return {**original, **values}
        return values
    @model_validator(mode="after")
    def chronological(self):
        if (self.asset_type == 'future') != (self.market == 'main_dev'):
            raise ValueError('研究类型与股票池或期货池不匹配')
        if self.asset_type == 'future' and self.label_horizon_days != 1:
            raise ValueError('目前期货模拟仅支持一日标签，五日标签可用于股票研究')
        if self.asset_type == 'future' and self.instrument_limit is not None:
            raise ValueError('期货动态主力池不支持固定标的数量上限')
        if self.linear_estimator in ('ols', 'nnls') and self.linear_alpha != 0:
            raise ValueError('OLS 和 NNLS 不支持非零正则强度')
        if not self.train_start <= self.train_end < self.valid_start <= self.valid_end < self.test_start <= self.test_end:
            raise ValueError("训练、验证、测试区间必须按顺序且不能重叠")
        return self

class PreparationInput(Contract):
    hypothesis: HypothesisOutput
    settings: PreparationSettings = Field(default_factory=PreparationSettings)
    research_validation_only: bool = False

class PreparedFactor(Contract):
    name: str
    category: str
    required_fields: list[str]
    status: str
    detail: str
    expression: str | None = None

class PreparedRequirement(Contract):
    name: str
    kind: Literal["field", "instruments", "calendar", "instruments_and_calendar", "label", "benchmark", "unknown"]
    status: Literal["READY", "MISSING"]
    detail: str

class PreparationOutput(Contract):
    factor_names: list[str]
    required_data: list[str]
    notes: list[str]
    status: str
    model_status: str = "MOCK"
    model_detail: str = ""
    data_status: str = "MOCK"
    data_detail: str = ""
    factors: list[PreparedFactor] = Field(default_factory=list)
    requirements: list[PreparedRequirement] = Field(default_factory=list)
    settings: PreparationSettings = Field(default_factory=PreparationSettings)
