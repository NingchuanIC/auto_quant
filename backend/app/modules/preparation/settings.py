"""Merge model-suggested settings into the current preparation settings."""
import json
from .contracts import PreparationSettings
from app.core.config import STOCK_DATA_ROOT


def default_preparation_settings(asset_type: str = 'stock', market: str | None = None) -> PreparationSettings:
    native = (STOCK_DATA_ROOT / 'qlib_cn/dataset_manifest.json').is_file()
    stock_default = 'csi300' if native else 'test250'
    pool = market or ('main_dev' if asset_type == 'future' else stock_default)
    if asset_type == 'future':
        return PreparationSettings(asset_type='future', market=pool)

    manifest_path = STOCK_DATA_ROOT / 'qlib_cn' / 'instruments' / 'test250_manifest.json'
    if manifest_path.is_file():
        try:
            manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
            dates = manifest.get('defaults') or {}
            if all(k in dates for k in ('train_start', 'train_end', 'valid_start', 'valid_end', 'test_start', 'test_end')):
                return PreparationSettings.model_validate({'asset_type': 'stock', 'market': pool, **dates})
        except (OSError, ValueError, TypeError):
            pass

    cal_path = STOCK_DATA_ROOT / 'qlib_cn' / 'calendars' / 'day.txt'
    if cal_path.is_file():
        try:
            days = [line.strip() for line in cal_path.read_text(encoding='utf-8').splitlines() if line.strip()]
            default_obj = PreparationSettings(asset_type='stock', market=pool)
            if days and (days[0] > str(default_obj.train_start) or days[-1] < str(default_obj.test_end)) and len(days) >= 90:
                warmup = min(60, len(days) // 5)
                active = days[warmup:]
                t_end = max(0, int(len(active) * 0.60) - 1)
                v_end = max(t_end + 2, int(len(active) * 0.82) - 1)
                return PreparationSettings.model_validate({
                    'asset_type': 'stock', 'market': pool,
                    'train_start': active[0], 'train_end': active[t_end],
                    'valid_start': active[t_end + 1], 'valid_end': active[v_end],
                    'test_start': active[v_end + 1], 'test_end': active[-1],
                })
        except (OSError, ValueError, TypeError, IndexError):
            pass

    return PreparationSettings(asset_type='stock', market=pool)


def merge_experiment_settings(current: dict | None, proposed: dict | None) -> dict:
    settings = dict(current or default_preparation_settings().model_dump(mode="json"))
    proposed = proposed or {}
    # The estimator must be applied before its alpha, which it constrains.
    for key, value in sorted(proposed.items(), key=lambda item: item[0] != "linear_estimator"):
        if key not in PreparationSettings.model_fields or key in ('asset_type', 'baseline_factor_ids', 'baseline_factors') or (key == 'market' and settings.get('asset_type') == 'future') or value is None or key.endswith(("_start", "_end")):
            continue
        if key == 'label_horizon_days':
            settings = PreparationSettings.model_validate({**settings, key: value}).model_dump(mode='json')
            continue
        try:
            settings = PreparationSettings.model_validate({**settings, key: value}).model_dump(mode="json")
        except (ValueError, TypeError):
            pass
    # Validate dates together: changing one at a time can temporarily overlap splits.
    dates = {
        key: value for key, value in proposed.items()
        if key.endswith(("_start", "_end")) and key in PreparationSettings.model_fields and value is not None
    }
    try:
        settings = PreparationSettings.model_validate({**settings, **dates}).model_dump(mode="json")
    except (ValueError, TypeError):
        pass
    return settings
