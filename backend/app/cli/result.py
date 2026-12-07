"""Derive headless outcomes from committed stages, with one experiment per score."""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

from app.integrations.qlib.expressions import expression_key
from .metrics import APP_KEYS, normalize, read_rd_metrics


@dataclass
class ResearchResult:
    run_id: str
    session_id: str | None
    status: Literal['COMPLETED', 'AUTONOMOUS_STOP', 'BLOCKED', 'ERROR', 'CANCELLED', 'BUDGET_EXHAUSTED',
                    'INSUFFICIENT_REMAINING_BUDGET', 'CORRECT_REJECTION', 'UNRECOVERABLE_FAILURE']
    decision_reason: str
    factor_decision: Literal['ACCEPTED', 'REJECTED', 'UNDETERMINED'] = 'UNDETERMINED'
    research_outcome: str | None = None
    original_conclusions: list = field(default_factory=list)
    accepted_factors: list = field(default_factory=list)
    rejected_factors: list = field(default_factory=list)
    selected_experiment_id: str | None = None
    selected_evaluation_id: str | None = None
    evidence_refs: list = field(default_factory=list)
    elapsed_seconds: float = 0


class Results:
    def __init__(self, frozen, output):
        self.frozen, self.output = frozen, output
        self.batches = {}
        self.best = None
        self.initial = None
        self.progress = []

    def ingest(self, records, deadline):
        artifacts = {item['id']: item for item in records.items('artifact')}
        executions = {item['id']: item for item in records.items('execution')}
        new = []
        for evaluation in artifacts.values():
            if (evaluation['type'] != 'StageEvaluation' or evaluation['id'] in self.batches
                    or evaluation['quality'] != 'verified' or evaluation['content']['evaluation_status'] != 'COMPLETED'):
                continue
            parents = evaluation['input_artifact_ids']
            if len(parents) != 1:
                continue
            trained = artifacts.get(parents[0])
            if (not trained or trained['type'] != 'StageExperiment' or trained['quality'] != 'verified'
                    or trained['content']['execution_status'] != 'COMPLETED'):
                continue
            source = trained['metadata']['stage_input']
            baseline = source['preparation']['settings']['baseline_factors']
            candidates = source['factor_specifications']
            if not candidates or not baseline:
                continue
            ended = executions.get(evaluation['execution_id'], {}).get('finished_at')
            if not ended:
                continue
            within_budget = datetime.fromisoformat(ended) <= deadline
            batch = self.score(evaluation, trained, baseline, candidates, ended, within_budget)
            hypothesis = artifacts.get(trained['metadata'].get('stage_lineage', {}).get('hypothesis'), {})
            batch['factor_lineage'] = hypothesis.get('metadata', {}).get('factor_lineage', {})
            self.batches[evaluation['id']] = batch
            new.append(batch)
            initial_ids = [f['id'] for f in self.frozen['initial_factors']]
            if self.initial is None and within_budget and [f['id'] for f in baseline] == initial_ids:
                self.initial = batch
            if batch['decision'] == 'ACCEPTED' and (self.best is None or batch['score'] > self.best['score']):
                self.best = batch
            self.progress.append({
                'session_id': batch['session_id'], 'iteration': batch['iteration'], 'evaluation_id': evaluation['id'],
                'experiment_id': trained['id'], 'finished_at': ended, 'in_budget': within_budget,
                'decision': batch['decision'], 'score': batch['score'],
                'best_experiment_id': self.best['experiment_id'] if self.best else None,
                'best_score': self.best['score'] if self.best else None,
            })
        return new

    def score(self, evaluation, experiment, baseline, factors, ended, in_budget):
        content = evaluation['content']
        meta = content['metadata']
        version = evaluation.get('provenance', {}).get('qlib_version')
        benchmark = {}
        application = {group['group']: group['metrics'] for group in content['groups']}
        source = 'application'
        issue = None
        if self.frozen['profile']:
            source = 'rd_agent_recorder'
            try:
                for group in content['groups']:
                    benchmark[group['group']] = read_rd_metrics(
                        self.output, group, qlib_version=version,
                        evaluation_window=group.get('evaluation_window'),
                        signal_window=experiment['content']['training_metadata'].get('segments', {}).get('test'),
                    )
                comparable = {name: entry['values'] for name, entry in benchmark.items()}
            except (ValueError, OSError, KeyError) as exc:
                comparable, issue = {}, str(exc)
        else:
            comparable = {name: normalize(values, APP_KEYS) for name, values in application.items()}
        policy = self.frozen['acceptance']
        metric = policy['metric']
        control = comparable.get('control', {}).get(metric)
        treatment = comparable.get('experiment', {}).get(metric)
        delta = treatment - control if treatment is not None and control is not None else None
        decision = 'UNDETERMINED'
        known = {expression_key(f['expression']): f['id'] for f in baseline}
        relations = list(experiment['content'].get('training_metadata', {}).get('candidate_relations', []))
        for factor in factors:
            key = expression_key(factor['qlib_expression'])
            if key in known:
                relations.append({'kind': 'exact_expression', 'factor_id': factor['factor_id'], 'reference_id': known[key]})
            known.setdefault(key, factor['factor_id'])
        duplicate = any(relation['kind'] in ('exact_expression', 'exact_values') for relation in relations)
        constant = all(any(relation['kind'] == 'constant_values' and relation['factor_id'] == factor['factor_id']
                           for relation in relations) for factor in factors)
        if not in_budget:
            reason = '评估在预算截止之后提交。'
        elif duplicate:
            reason, decision = '候选批次含与已冻结因子完全相同的表达式或数值。', 'REJECTED'
        elif constant and self.frozen.get('research_mode') == 'budget_driven':
            reason, decision = '全部候选在验证期有效样本中为常数。', 'REJECTED'
        elif issue:
            reason = f'指数记录无法复核：{issue}'
        elif delta is None:
            reason = f'缺少配对 {metric}。'
        elif treatment >= policy['minimum'] and delta > policy['min_delta']:
            reason, decision = f'{metric} 达到最低绝对值，且 B−A 严格超过已冻结增量门槛。', 'ACCEPTED'
        else:
            reason, decision = f'{metric} 未达到已冻结的绝对值或增量门槛。', 'REJECTED'
        return {
            'decision': decision, 'reason': reason, 'score': treatment, 'delta': delta, 'metric': metric,
            'factors': factors, 'baseline': baseline, 'session_id': evaluation['session_id'],
            'experiment_id': experiment['id'], 'evaluation_id': evaluation['id'],
            'recorder_groups': content['groups'], 'evidence_refs': evaluation['evidence_ids'],
            'iteration': evaluation['metadata'].get('iteration', 1), 'finished_at': ended,
            'in_budget': in_budget, 'scope': 'candidate_batch',
            'candidate_relations': relations,
            'metric_source': source, 'comparable': comparable, 'application_metrics': application,
            'benchmark_metrics': benchmark, 'test_window': [meta.get('test_start'), meta.get('test_end')],
        }

    def result(self, run_id, sessions, status, reason, elapsed):
        conclusions = [s['conclusion'] for s in sessions if s.get('conclusion')]
        rejects = [b for b in self.batches.values() if b['decision'] == 'REJECTED']
        result = ResearchResult(run_id, sessions[-1]['id'] if sessions else None, status, reason,
                                original_conclusions=conclusions, elapsed_seconds=elapsed,
                                research_outcome=conclusions[-1]['outcome'] if conclusions else None,
                                rejected_factors=[{'experiment_id': b['experiment_id'], 'factors': b['factors'],
                                                   'reason': b['reason']} for b in rejects])
        if self.best:
            result.factor_decision = 'ACCEPTED'
            result.accepted_factors = self.best['factors']
            result.selected_experiment_id = self.best['experiment_id']
            result.selected_evaluation_id = self.best['evaluation_id']
            result.evidence_refs = self.best['evidence_refs']
            if status == 'COMPLETED':
                result.decision_reason = self.best['reason']
        elif (status in ('COMPLETED', 'BUDGET_EXHAUSTED', 'INSUFFICIENT_REMAINING_BUDGET') and rejects
              and not any(b['decision'] == 'UNDETERMINED' for b in self.batches.values())):
            result.factor_decision = 'REJECTED'
            result.decision_reason = '已核验候选均未满足冻结接受策略。'
        return result
