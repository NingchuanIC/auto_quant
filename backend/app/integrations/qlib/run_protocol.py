"""Process-local settings supplied by the headless launcher before workers start."""

import json
import os

from pydantic import BaseModel, ConfigDict, Field
from typing import Literal


class PortfolioSettings(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True, allow_inf_nan=False)

    topk: int = Field(default=50, ge=1)
    n_drop: int = Field(default=5, ge=0)
    account: float = Field(default=100000000, gt=0)
    benchmark: Literal['SH000300', 'SH000905'] | None = None
    deal_price: Literal['close', 'open'] = 'close'
    open_cost: float = Field(default=0.0005, ge=0)
    close_cost: float = Field(default=0.0015, ge=0)
    min_cost: float = Field(default=5, ge=0)
    limit_threshold: float = Field(default=0.095, gt=0, le=1)
    restrict_to_prediction_instruments: bool = True


class RunProtocol(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True, allow_inf_nan=False)

    seed: int = Field(default=42, ge=0, le=2147483647)
    rd_agent_template: bool = False
    native_label_boundaries: bool = False
    num_threads: int = Field(default=4, ge=1, le=128)
    data_workers: int = Field(default=1, ge=1, le=32)
    device_type: Literal['cpu', 'gpu'] = 'cpu'
    gpu_platform_id: int = Field(default=-1, ge=-1)
    gpu_device_id: int = Field(default=-1, ge=-1)
    gpu_use_dp: bool = False
    portfolio: PortfolioSettings = Field(default_factory=PortfolioSettings)


def current_protocol() -> RunProtocol | None:
    value = os.environ.get('AUTOQUANT_HEADLESS_PROTOCOL')
    return RunProtocol.model_validate(json.loads(value)) if value else None
