"""Numeric validity and equivalence on aligned raw factor columns."""
import numpy as np


class InvalidFactorValues(ValueError):
    pass


def numeric_values(values):
    return values.replace([np.inf, -np.inf], np.nan)


def value_relation(candidate, reference):
    if not candidate.index.equals(reference.index):
        return None
    left, right = (numeric_values(series).to_numpy(dtype=float) for series in (candidate, reference))
    shared = np.isfinite(left)
    if not np.array_equal(shared, np.isfinite(right)) or shared.sum() < 2:
        return None
    left, right = left[shared], right[shared]
    if np.array_equal(left, right):
        return {'kind': 'exact_values'}
    if np.ptp(right) == 0:
        return None
    anchor = np.abs(right).argmax()
    scale = left[anchor] / right[anchor]
    if scale != 0 and np.isfinite(scale) and np.allclose(left, scale * right, rtol=5e-7, atol=0):
        return {'kind': 'linear_scale', 'scale': float(scale)}
    return None


def candidate_relations(frame, baseline, candidates):
    findings = []
    # Compare only already aligned columns, including each preceding batch candidate.
    anchors = [(f'BASE_{i}', item['id']) for i, item in enumerate(baseline, 1)]
    for i, candidate in enumerate(candidates, 1):
        key = f'NEW_{i}'
        values = numeric_values(frame[key]).dropna()
        if len(values) >= 2 and values.nunique() == 1:
            findings.append({'kind': 'constant_values', 'factor_id': candidate.factor_id, 'value': float(values.iloc[0])})
        for column, reference_id in anchors:
            relation = value_relation(frame[key], frame[column])
            if relation:
                findings.append({**relation, 'factor_id': candidate.factor_id, 'reference_id': reference_id})
        anchors.append((key, candidate.factor_id))
    return findings
