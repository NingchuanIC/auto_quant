"""Policy and durable evidence summaries for the budget-driven headless loop."""

import re
from datetime import datetime
from statistics import median

from app.integrations.qlib.expressions import expression_key
from app.research_v2.recovery import CORE_INTEGRITY_ERRORS, OPTIONAL_DIAGNOSTICS

# A required arithmetic operand is different from a prediction target or a
# future return used as a supervised label.
REQUIRED_FUTURE_OPERAND = re.compile(
    r'(?:计算|取用|直接使用|以)\s*(?:该股|每只股票的|其)?\s*'
    r'(?:下一(?:个)?交易日|未来\s*\d+\s*(?:个)?(?:交易日|日)|次日)'
    r'(?:的)?(?:收盘价|开盘价|最高价|最低价|成交量|成交额)'
    r'\s*(?:除以|乘以|减去|加上|作为(?:因子|信号|分母|分子))'
)
NONTRANSIENT_MODEL_ERRORS = {'MODEL_AUTH_FAILED', 'HTTP_400', 'HTTP_401', 'HTTP_402', 'HTTP_403', 'HTTP_404'}
ESTIMATES = {'stage.hypothesis': 22, 'stage.preparation': 20, 'stage.experiment': 90,
             'stage.evaluation': 35, 'stage.reflection': 22, 'stage.iteration': 4}
RECORDER_DIAGNOSTICS = ('stage.marginal_contribution', 'stage.robustness', 'stage.statistical_significance',
                        'stage.factor_correlation', 'stage.orthogonalization', 'stage.risk_exposure')


def original_causality_issue(request):
    for clause in re.split(r'[。；;\n]', request):
        found = REQUIRED_FUTURE_OPERAND.search(clause)
        if found and not re.search(r'预测|目标|标签|禁止|避免|不要|不能|不得|验证是否|若', clause):
            return f'原任务把「{found.group()}」作为因子计算的一部分，决策时点无法取得该数据。'
    return None


def experiment_key(offer):
    source = offer.get('preflight', {}).get('stage_input', {})
    if offer['capability_id'] != 'stage.experiment' or 'preparation' not in source:
        return None
    return (source['preparation']['settings'],
            sorted(expression_key(f['qlib_expression']) for f in source['factor_specifications']))


def failed_permanently(error):
    codes = {error.get('code'), error.get('reason')}
    return bool(codes & (CORE_INTEGRITY_ERRORS - {'STALE_PROPOSAL'} | NONTRANSIENT_MODEL_ERRORS))


def stage_seconds(snapshot, stage):
    nodes = {node['id'] for node in snapshot['nodes'] if node['capability_id'] == stage}
    samples = [(datetime.fromisoformat(e['finished_at']) - datetime.fromisoformat(e['started_at'])).total_seconds()
               for e in snapshot['executions'] if e['node_id'] in nodes and e['status'] == 'completed'
               and e.get('started_at') and e.get('finished_at')]
    return max(2, median(samples[-5:]) * 1.1) if samples else ESTIMATES.get(stage, 20)


def operation_seconds(snapshot, stage):
    retrains = {'stage.ablation': 1, 'stage.walk_forward': 3}
    if stage in retrains:
        return max(stage_seconds(snapshot, stage), retrains[stage] * stage_seconds(snapshot, 'stage.experiment')) + 5
    chain = list(ESTIMATES)[:4]
    stages = chain[chain.index(stage):] if stage in chain else [stage]
    return sum(stage_seconds(snapshot, name) for name in stages) + 5


def affordable_diagnostics(snapshot, remaining):
    verified = {item['id']: item for item in snapshot['artifacts'] if item['quality'] == 'verified'}
    latest = next((item for item in reversed(verified.values()) if item['type'] == 'StageEvaluation'), None)
    experiment_id = latest['metadata']['stage_lineage'].get('experiment') if latest else None
    if not experiment_id or verified.get(experiment_id, {}).get('type') != 'StageExperiment':
        return
    used = {item['capability_id'] for item in snapshot['proposals'] if experiment_id in item['input_artifact_ids']}
    for stage in RECORDER_DIAGNOSTICS:
        if stage not in used and operation_seconds(snapshot, stage) <= remaining:
            yield stage, [experiment_id], {'split': 'validation'}


def recovery_actions(snapshot):
    """Propose only contract-valid continuations from actual verified artifacts."""
    verified = [item for item in snapshot['artifacts'] if item['quality'] == 'verified']
    proposals = snapshot['proposals']
    nodes = {node['id']: node for node in snapshot['nodes']}
    by_id = {item['id']: item for item in verified}
    for item in reversed(verified):
        stage, parents, parameters = None, [item['id']], {}
        match item['type']:
            case 'StageIteration':
                stage = 'stage.hypothesis'
            case 'StageReflection':
                if not item['content'].get('next_factor_specifications'):
                    continue
                stage = 'stage.iteration'
            case 'StageEvaluation':
                hypothesis = item['metadata']['stage_lineage'].get('hypothesis')
                if hypothesis not in by_id:
                    continue
                stage = 'stage.reflection'
                parents.insert(0, hypothesis)
                experiment = item['metadata']['stage_lineage'].get('experiment')
                if experiment in by_id and not any(p['capability_id'] == 'stage.marginal_contribution'
                                                   and experiment in p['input_artifact_ids'] for p in proposals):
                    yield 'stage.marginal_contribution', [experiment], {'split': 'validation'}
                reports = [
                    report['id'] for report in verified if report['type'] == 'StageReport'
                    and nodes.get(report['node_id'], {}).get('capability_id') in OPTIONAL_DIAGNOSTICS
                    and report['metadata'].get('stage_lineage', {}).get('experiment') == experiment
                    and report['content'].get('split') != 'test'
                ]
                parents.extend(reports[-10:])
                parameters = {'mode': 'propose_followup'}
            case 'StageExperiment':
                stage = 'stage.evaluation'
            case 'StagePreparation':
                stage = 'stage.experiment'
            case 'StageHypothesis':
                stage = 'stage.preparation'
        if stage:
            yield stage, parents, parameters
    if not any(item['type'] == 'StageHypothesis' for item in verified):
        yield 'stage.hypothesis', [], {}


def recover_reflection(snapshot, refs, parameters):
    matching = [p for p in snapshot['proposals'] if p['capability_id'] == 'stage.reflection'
                and p['input_artifact_ids'] == refs]
    alternatives = ('根据稳健性证据改为其他回看期限和非线性变换。',
                    '分解信号，选择通过验证的单一子项并重新组合。')
    if 0 < len(matching) <= len(alternatives):
        return {**parameters, 'research_direction': alternatives[len(matching) - 1]}
