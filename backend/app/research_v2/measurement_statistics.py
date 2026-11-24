"""Auditable summaries of cross-sectional measurements in natural signal units."""
from typing import Literal
from pathlib import Path
from uuid import UUID

from pydantic import Field, FiniteFloat

from app.contracts.base import Contract
from app.core.config import ARTIFACT_ROOT
from .contracts import Window


def measurement_daily_path(run_id: str) -> Path:
    return ARTIFACT_ROOT / 'measurements' / str(UUID(run_id)) / 'daily.json'


class MeasurementEstimate(Contract):
    metric: Literal['ic', 'rank_ic', 'high_minus_low', 'high_minus_rest']
    mean: FiniteFloat | None
    ci95_low: FiniteFloat | None
    ci95_high: FiniteFloat | None
    hac_lag: int | None
    days: int = Field(ge=0)
    rows: int = Field(ge=0)


class MeasurementGroup(Contract):
    group: int = Field(ge=1)
    mean_return: FiniteFloat | None
    days: int = Field(ge=0)
    rows: int = Field(ge=0)
    assigned_rows: int = Field(ge=0)


class MeasurementStatistics(Contract):
    signal_window: Window
    signal_days: int = Field(gt=0)
    universe_rows: int = Field(gt=0)
    signal_rows: int = Field(gt=0)
    paired_rows: int = Field(gt=0)
    instruments: int = Field(gt=0)
    sample_fingerprint: str
    estimates: list[MeasurementEstimate]
    groups: list[MeasurementGroup]
    limitations: list[str]
