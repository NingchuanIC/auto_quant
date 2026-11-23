"""Merge model-suggested settings into the current preparation settings."""

from .contracts import PreparationSettings


def merge_experiment_settings(current: dict | None, proposed: dict | None) -> dict:
    settings = dict(current or PreparationSettings().model_dump(mode="json"))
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
