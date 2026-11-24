"""Match a director's final inference to the actual statistical comparison it cites."""
from math import isfinite
from typing import Literal

from pydantic import Field

from app.contracts.base import Contract


class MeasurementComparison(Contract):
    evidence_id: str = Field(min_length=1, max_length=100)
    metric: str = Field(min_length=1, max_length=100, description="Metric key in that measurement's estimates.")


class MeasurementContext(Contract):
    claim: str = Field(min_length=1, max_length=500, description="The narrower claim tested by the cited measurements.")
    outcome: Literal['supported', 'contradicted', 'mixed', 'inconclusive']
    primary_evidence_refs: list[str] = Field(min_length=1, max_length=20, description=(
        "Cited non-measurement result IDs directly testing the overall conclusion."))


class DirectMeasurementBasis(Contract):
    expected_direction: Literal['positive', 'negative'] = Field(
        description="Expected direction of the outcome as the raw signal increases. A lowest-minus-rest spread "
                    "has the opposite orientation to the raw signal.")
    inference: Literal['directional_association', 'equivalence', 'mechanism_exclusion']
    comparisons: list[MeasurementComparison] = Field(min_length=1, max_length=80)


class MeasurementBasis(DirectMeasurementBasis):
    context: MeasurementContext | None = Field(default=None, description=(
        "Use only if these measurements test a component of the answer and distinct outcome evidence tests "
        "the main claim. Otherwise the intervals are evaluated against the overall conclusion."))


# These records preserve definitions, operational readiness or interpretations rather than observed outcomes.
NON_OUTCOME_KINDS = {'FactorSpec', 'StageHypothesis', 'StagePreparation', 'StageReflection', 'StageReport',
                     'StageIteration', 'ResearchReport', 'BranchRecord', 'SavedFactor'}

# The output kinds whose contracts record measured performance, returns or diagnostics.
RESULT_KINDS = {'StageExperiment', 'StageEvaluation', 'StageDiagnostic', 'SignalEvaluation', 'BacktestResult',
                'FitDiagnostics', 'RegimeResult', 'RobustnessResult'}


def is_direct_measurement(evidence):
    return evidence.get('kind') == 'StageMeasurement' and evidence.get('quality') == 'verified'


def measurement_catalog(records):
    """Return observations and their design, without assigning a scientific verdict."""
    catalog = []
    for evidence in records.items('evidence'):
        if not is_direct_measurement(evidence):
            continue
        observed = evidence['observations']
        statistics = observed['statistics']
        hypothesis = records.get('artifact', observed['hypothesis_id'])['content']
        factor = next((f for f in hypothesis['factor_specifications'] if f['factor_id'] == observed['factor_id']), {})
        catalog.append({
            'evidence_id': evidence['id'], 'artifact_id': evidence['artifact_id'],
            'hypothesis_id': observed['hypothesis_id'], 'hypothesis': hypothesis.get('hypothesis_description'),
            'registered_expectation': factor.get('expected_direction'),
            **{key: observed.get(key) for key in ('expression', 'factor_id', 'market', 'pool', 'window', 'sample',
                                                   'label_expression', 'label_horizon_days', 'metrics', 'quantiles')},
            'design': 'observational_cross_section',
            **{key: statistics.get(key) for key in ('signal_window', 'signal_days', 'instruments', 'paired_rows',
                                                     'sample_fingerprint', 'estimates', 'groups', 'limitations')},
        })
    return catalog


def interval_relation(estimate):
    """A missing interval or one touching the null cannot separate either direction."""
    bounds = [estimate.get(key) for key in ('ci95_low', 'mean', 'ci95_high')]
    if (not all(isinstance(v, (float, int)) and not isinstance(v, bool) and isfinite(v) for v in bounds)
            or not bounds[0] <= bounds[1] <= bounds[2]
            or not estimate.get('days') or not estimate.get('rows')):
        return 'unavailable'
    if bounds[0] > 0:
        return 'above_zero'
    if bounds[2] < 0:
        return 'below_zero'
    return 'contains_zero'


def has_numeric_observation(value):
    if isinstance(value, dict):
        return any(has_numeric_observation(item) for item in value.values())
    if isinstance(value, list):
        return any(has_numeric_observation(item) for item in value)
    return isinstance(value, (float, int)) and not isinstance(value, bool) and isfinite(value)


def has_result(record, *, allow_other_measurements=False):
    observations = record.get('observations') or {}
    kind = record.get('kind')
    if record.get('quality') != 'verified' or kind in NON_OUTCOME_KINDS:
        return False
    if kind not in RESULT_KINDS and not allow_other_measurements:
        return False
    if kind == 'StageExperiment':
        # Recorder IDs and iteration counts do not measure a model's performance.
        return any(has_numeric_observation(group.get('best_metrics')) for group in observations.get('groups', []))
    return has_numeric_observation(observations)


def audit_measurement_basis(records, outcome, evidence_refs, basis):
    """Validate a submitted label; never supply a replacement label to the director."""
    from .contracts import ResearchError

    catalog = {m['evidence_id']: m for m in measurement_catalog(records)}
    cited = {records.reference_id('evidence', ref, 'evidence_refs') for ref in evidence_refs}
    measured = cited.intersection(catalog)
    if not measured:
        if basis is not None:
            raise ResearchError('CONCLUSION_EVIDENCE_MISMATCH', '测量依据没有引用相应的已核实测量记录')
        sources = [records.get('evidence', ref) for ref in cited]
        if (catalog or outcome != 'inconclusive') and not any(
                has_result(source, allow_other_measurements=not catalog) for source in sources):
            raise ResearchError('CONCLUSION_EVIDENCE_MISSING', '所引记录缺少可用于判断的实测结果')
        return None
    if basis is None:
        raise ResearchError('CONCLUSION_EVIDENCE_MISSING', '已引用直接测量，缺少所检验方向、推断类型与具体指标引用')
    if basis.inference != 'directional_association':
        raise ResearchError('CONCLUSION_DESIGN_MISMATCH',
                            f'提交的推断为 {basis.inference}。引用的设计为观察性截面测量，'
                            '未登记等效界值、等效检验或可识别机制的干预对照。')

    measured_outcome = outcome
    context = None
    if basis.context is not None:
        primary = list(dict.fromkeys(records.reference_id('evidence', ref, 'measurement_basis.context.primary_evidence_refs')
                                     for ref in basis.context.primary_evidence_refs))
        for ref in primary:
            source = records.get('evidence', ref)
            if ref not in cited or not has_result(source):
                raise ResearchError('CONCLUSION_EVIDENCE_MISMATCH', '主判断须绑定已引用且含观测值的其他实测结果')
        context = {**basis.context.model_dump(), 'primary_evidence_refs': primary}
        measured_outcome = basis.context.outcome

    comparisons = []
    selected = set()
    for comparison in basis.comparisons:
        ref = records.reference_id('evidence', comparison.evidence_id, 'measurement_basis.comparisons.evidence_id')
        key = (ref, comparison.metric)
        if ref not in measured or key in selected:
            raise ResearchError('CONCLUSION_EVIDENCE_MISMATCH', '指标引用须来自所引测量，且每项只能计一次')
        data = catalog[ref]
        registered = data['registered_expectation']
        if registered in ('positive', 'negative') and registered != basis.expected_direction:
            raise ResearchError('CONCLUSION_DIRECTION_MISMATCH', f'已登记的方向为 {registered}，与提交的所检验方向不一致')
        estimate = next((e for e in data['estimates'] if e['metric'] == comparison.metric), None)
        if estimate is None:
            raise ResearchError('CONCLUSION_EVIDENCE_MISMATCH', f'证据 {ref} 未测量指标 {comparison.metric!r}')
        selected.add(key)
        comparisons.append({'evidence_id': ref, 'artifact_id': data['artifact_id'], **estimate,
                            'interval_relation': interval_relation(estimate)})
    if {ref for ref, _ in selected} != measured:
        raise ResearchError('CONCLUSION_EVIDENCE_MISSING', '有引用的测量缺少对应的比较指标')

    # A positive lowest-minus-rest spread supports a negative relationship with the raw factor.
    reverse = {'above_zero': 'below_zero', 'below_zero': 'above_zero'}
    relations = {reverse.get(comp['interval_relation'], comp['interval_relation'])
                 if comp['metric'] == 'low_minus_rest' else comp['interval_relation'] for comp in comparisons}
    expected, opposite = ('above_zero', 'below_zero') if basis.expected_direction == 'positive' else ('below_zero', 'above_zero')
    supports, contradicts = expected in relations, opposite in relations
    if (measured_outcome == 'supported' and (not supports or contradicts)
            or measured_outcome == 'contradicted' and (not contradicts or supports)
            or measured_outcome == 'mixed' and not (supports and contradicts)):
        raise ResearchError('CONCLUSION_INTERVAL_MISMATCH',
                            f'提交的测量判断 {measured_outcome} 与所引比较的 95% 区间约束不一致。'
                            f'实际区间相对零的位置为 {", ".join(sorted(relations))}。')
    return {'expected_direction': basis.expected_direction, 'inference': basis.inference,
            'design': 'observational_cross_section', 'null_value': 0, 'comparisons': comparisons,
            'measured_outcome': measured_outcome, 'context': context}
