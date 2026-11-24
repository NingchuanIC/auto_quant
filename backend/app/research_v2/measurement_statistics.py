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
    metric: Literal['ic', 'rank_ic', 'high_minus_low', 'high_minus_rest', 'low_minus_rest']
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


def reporting_values(statistics: dict) -> dict:
    """Derived display units and tied extrema for the same recorded sample."""
    def units(value):
        if value is None:
            return None
        return {'return_fraction': value, 'percentage_points': value * 100, 'basis_points': value * 10000}

    spreads = {e['metric']: {k: units(e.get(k)) for k in ('mean', 'ci95_low', 'ci95_high')}
               for e in statistics.get('estimates', [])
               if e.get('metric') in ('high_minus_low', 'high_minus_rest', 'low_minus_rest')}
    groups = [g for g in statistics.get('groups', []) if g.get('mean_return') is not None]
    extrema = {}
    if groups:
        for key, operation in [('minimum', min), ('maximum', max)]:
            value = operation(g['mean_return'] for g in groups)
            extrema[key] = {'groups': [g['group'] for g in groups if g['mean_return'] == value], **units(value)}
    return {'return_spreads': spreads, 'observed_group_return_extrema': extrema}
