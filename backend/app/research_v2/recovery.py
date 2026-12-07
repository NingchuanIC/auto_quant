"""Failure classes for bounded headless planning recovery."""

OPTIONAL_DIAGNOSTICS = frozenset({
    'stage.factor_correlation', 'stage.marginal_contribution', 'stage.orthogonalization',
    'stage.neutralization', 'stage.risk_exposure', 'stage.statistical_significance',
    'stage.robustness', 'stage.parameter_sensitivity', 'stage.ablation', 'stage.walk_forward',
})

DIAGNOSTIC_PREFLIGHT_ERRORS = frozenset({
    'INVALID_PARAMETERS', 'INCOMPATIBLE_ARTIFACT', 'MISSING_ARTIFACT', 'NOT_FOUND',
    'MISSING_FACTOR_DIAGNOSTIC_INPUT', 'UNSUPPORTED_FIELD', 'INSUFFICIENT_COVERAGE',
    'INCOMPATIBLE_DATASET', 'DATA_LEAKAGE_RISK',
})

CORE_INTEGRITY_ERRORS = frozenset({'INCOMPATIBLE_DATASET', 'ARTIFACT_CHANGED', 'STALE_PROPOSAL'})
