import json
from copy import deepcopy
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from app.research_v2.basic_check import basic_check, CheckThresholds
from app.research_v2.block_bootstrap import BootstrapConfig, paired_gain_interval
from app.research_v2.contracts import ResearchError
from app.research_v2.diagnosis import DiagnosisInput, INSTRUCTIONS, diagnose


CONFIG = BootstrapConfig()
CTX = SimpleNamespace(run_id='offline-diagnosis')


def scenario(case):
    gains = {
        'positive': [.02, .03, .04, .05] * 6,
        'includes_zero': [-.05] * 12 + [.05] * 12,
        'negative': [-.01, -.03, -.02, -.04] * 6,
        'insufficient': [.03, None] * 24,
    }[case]
    rows = []
    for split, start, values in [('train', '2020-01-02', [.04] * 24), ('validation', '2020-06-01', gains)]:
        for day, value in zip(pd.bdate_range(start, periods=len(values)), values, strict=True):
            rows.append(dict(split=split, date=day.date().isoformat(), rank_ic_a=0., rank_ic_b=value,
                             delta_b_minus_a=value, valid_count=20, status='ok' if value is not None else 'unavailable',
                             reasons=[] if value is not None else ['constant_experiment']))
    daily = dict(rows=rows, status='available', experiment_artifact_id='exp-id', sha256='sample-hash')
    evaluation = SimpleNamespace(metadata={'evaluation_window': {'split': 'validation', 'start': '2020-06-01',
                                                                 'end': rows[-1]['date']}},
                                 groups=[{'group': group, 'metrics': {'cumulative_return': ret}}
                                         for group, ret in [('control', .1), ('experiment', .65)]])
    return DiagnosisInput(evaluation_id='eval-id', experiment_id='exp-id', basic_check=basic_check(daily, evaluation),
                          factor_ids=['momentum', 'volume'], config=CONFIG), daily


@pytest.mark.parametrize('case', ['positive', 'includes_zero', 'negative', 'insufficient'])
def test_interval_statistics_and_repeatability(case):
    inp, daily = scenario(case)
    thresholds = inp.basic_check['thresholds']
    interval = paired_gain_interval(daily['rows'], thresholds, CONFIG)
    assert interval == paired_gain_interval(list(reversed(daily['rows'])), thresholds, CONFIG)
    assert interval.valid_days == 24 and interval.config == CONFIG
    if case == 'insufficient':
        assert interval.lower is interval.upper is None
        assert interval.completed_draws == interval.candidate_blocks == 0
        assert interval.run_lengths == [1] * 24 and interval.reason
        return
    values = [r['delta_b_minus_a'] for r in daily['rows'] if r['split'] == 'validation']
    # Independently concatenate sampled windows and slice to n, including the partial last block.
    blocks = np.lib.stride_tricks.sliding_window_view(values, 5)
    selected = np.random.Generator(np.random.PCG64(42)).integers(len(blocks), size=(2000, 5))
    means = blocks[selected].reshape(2000, -1)[:, :24].mean(axis=1)
    assert (interval.lower, interval.upper) == pytest.approx(np.quantile(means, [.025, .975]))
    assert interval.mean_gain == pytest.approx(np.mean(values))
    assert (interval.candidate_blocks, interval.completed_draws) == (20, 2000)
    if case == 'positive':
        assert 0 < interval.lower < interval.upper
    elif case == 'negative':
        assert interval.lower < interval.upper < 0
    else:
        assert interval.lower < 0 < interval.upper


def test_bootstrap_cannot_bridge_invalid_sessions_or_drop_short_islands():
    inp, daily = scenario('positive')
    rows = [r for r in daily['rows'] if r['split'] == 'validation']
    rows[7]['valid_count'] = 1
    config = BootstrapConfig(block_length=4, draws=300, confidence=.90, seed=77)
    interval = paired_gain_interval(rows, inp.basic_check['thresholds'], config)
    assert interval.run_lengths == [7, 16] and interval.valid_days == 23
    assert interval.candidate_blocks == 4 + 13 and interval.completed_draws == 300
    blocks = [np.array([r['delta_b_minus_a'] for r in segment[i:i+4]])
              for segment in (rows[:7], rows[8:]) for i in range(len(segment)-3)]
    choices = np.random.default_rng(77).integers(len(blocks), size=(300, 6))
    means = np.array(blocks)[choices].reshape(300, -1)[:, :23].mean(axis=1)
    assert (interval.lower, interval.upper) == pytest.approx(np.quantile(means, [.05, .95]))
    rows[1]['valid_count'] = 0
    assert '短于块长度' in paired_gain_interval(rows, inp.basic_check['thresholds'], config).reason


@pytest.mark.parametrize('date_key,reason', [('2020-02-30', 'invalid_date'), ('2020-06-02', 'duplicate_date')])
def test_ambiguous_dates_fail_closed(date_key, reason):
    _, daily = scenario('positive')
    rows = [r for r in daily['rows'] if r['split'] == 'validation']
    rows[0]['date'] = date_key
    result = paired_gain_interval(rows, CheckThresholds().model_dump(), CONFIG)
    assert result.reason and result.excluded_rows[reason] >= 1 and result.lower is None
    assert result == paired_gain_interval(rows[::-1], CheckThresholds().model_dump(), CONFIG)


def test_zero_endpoint_and_too_few_days():
    _, daily = scenario('positive')
    rows = [r for r in daily['rows'] if r['split'] == 'validation']
    for row in rows:
        row.update(rank_ic_b=0., delta_b_minus_a=0.)
    limits = CheckThresholds().model_dump()
    interval = paired_gain_interval(rows, limits, CONFIG)
    assert interval.lower == interval.upper == 0.
    short = paired_gain_interval(rows[:8], limits, CONFIG)
    assert short.valid_days == 8 and short.completed_draws == 0
    assert short.lower is short.upper is None and '天数' in short.reason


class OfflineModel:
    def __init__(self, case, **changes):
        self.case = case
        self.changes = changes
        self.calls = 0

    async def generate(self, request):
        self.calls += 1
        assert INSTRUCTIONS in request.system_prompt
        facts = json.loads(request.user_prompt)
        assert facts['interval']['config']['seed'] == 42
        assert facts['reading'] == self.case
        return SimpleNamespace(response=dict({
            'reading': self.case,
            'risk_interpretation': {
                'positive': '本轮组合的排名改善得到验证期样本支持，收益归因仍需单独核验。',
                'includes_zero': '样本允许不同方向的效果，不能据此确认验证期有正向增益。',
                'negative': '训练期改善在验证期转为负向，应复核组合对训练样本的依赖。',
                'insufficient': '有效观测被分隔，连续样本不足，暂时无法判断增益方向。',
            }[self.case],
            'next_step': {
                'positive': '核对验证期的持仓贡献，检验异常收益是否集中在少数标的。',
                'includes_zero': '固定组合，在独立开发窗口复核排名增益的方向。',
                'negative': '冻结组合设置，在另一段开发窗口检验增益反转是否重现。',
                'insufficient': '补齐连续交易日的共同样本后重算区间。',
            }[self.case],
        }, **self.changes))


@pytest.mark.asyncio
@pytest.mark.parametrize('case', ['positive', 'includes_zero', 'negative', 'insufficient'])
async def test_interpretation_rules(case):
    inp, daily = scenario(case)
    out = await diagnose(inp, daily, OfflineModel(case), CTX)
    assert out.reading == case and out.evaluation_id == 'eval-id'
    assert out.factor_ids == inp.factor_ids and out.triggers == inp.basic_check['triggers']
    assert out.evidence_sufficient_for_interval == (case != 'insufficient')
    assert out.possible_overfitting == (case in ('negative', 'includes_zero'))
    assert out.periods == inp.basic_check['periods']
    facts = ''.join(out.findings)
    assert out.return_anomaly_unverified and '收益异常的原因仍待核验' in facts
    assert '单个因子的贡献待单独验证' in facts and out.next_step
    assert {'positive': '区间整体高于零', 'includes_zero': '不足以确认验证期有正向增益',
            'negative': '区间整体低于零', 'insufficient': '证据不足'}[case] in facts


@pytest.mark.asyncio
@pytest.mark.parametrize('changes', [
    {'reading': 'positive'}, {'risk_interpretation': '稳定提升了30%。'},
    {'risk_interpretation': '区间证明验证期增益为正。'},
    {'risk_interpretation': '异常收益来自因子排名改善。'},
    {'risk_interpretation': '已证实过拟合。'}, {'risk_interpretation': '排名改善完全由momentum贡献。'}, {'lower': .99},
])
async def test_incompatible_narratives_or_model_numbers_are_not_committed(changes):
    inp, daily = scenario('includes_zero')
    model = OfflineModel('includes_zero', **changes)
    with pytest.raises(ResearchError, match='证据校验'):
        await diagnose(inp, daily, model, CTX)
    assert model.calls == 2


@pytest.mark.asyncio
async def test_training_context_required_and_source_hash_bound():
    inp, daily = scenario('negative')
    inp.basic_check['periods']['train']['mean_gain'] = -.04
    with pytest.raises(ResearchError, match='证据校验'):
        await diagnose(inp, daily, OfflineModel('negative', risk_interpretation='存在过拟合迹象。'), CTX)
    model = OfflineModel('negative')
    with pytest.raises(ResearchError, match='来源或摘要'):
        await diagnose(inp, {**daily, 'sha256': 'wrong'}, model, CTX)
    assert model.calls == 0


@pytest.mark.asyncio
async def test_registered_diagnosis_and_downstream_lineage(monkeypatch, tmp_path):
    from app.research_v2 import registered_stages as stages
    import hashlib
    from app.research_v2 import rank_ic_artifact
    from app.research_v2.capabilities import Action
    from app.modules.experiment.module import MockExperiment
    from app.modules.hypothesis.module import HypothesisInput, MockHypothesis
    inp, daily = scenario('negative')
    experiment = {'id': 'exp-id', 'type': 'StageExperiment', 'node_stage': 'experiment',
                  'metadata': {'iteration': 2, 'stage_lineage': {'hypothesis': 'hyp-id'}, 'stage_input': {
        'factor_specifications': [{'factor_id': f} for f in inp.factor_ids]}}}
    path = tmp_path / 'daily_rank_ic.json'
    payload = json.dumps({'rows': daily['rows']}).encode()
    path.write_bytes(payload)
    digest = hashlib.sha256(payload).hexdigest()
    inp.basic_check['daily_rank_ic_sha256'] = digest
    experiment['files'] = [{'path': path.name, 'size': len(payload), 'sha256': digest}]
    experiment['content'] = {'training_metadata': {'daily_rank_ic': {'status': 'available'}}}
    monkeypatch.setattr(rank_ic_artifact, 'ARTIFACT_ROOT', tmp_path)
    evaluated = {'id': 'eval-id', 'type': 'StageEvaluation', 'node_stage': 'evaluation',
                 'metadata': {'stage_lineage': {'experiment': experiment['id'], 'hypothesis': 'hyp-id'}, 'iteration': 2},
                 'content': {'metadata': {'basic_check': inp.basic_check, 'evaluation_window': inp.basic_check['evaluation_window']},
                             'signal_analysis_results': {}, 'portfolio_analysis_results': {}, 'benchmark_comparison': {},
                             'evaluation_artifacts': [], 'warnings': [], 'evaluation_status': 'COMPLETED',
                             'groups': [{'group': g, 'metrics': {'ic': .04}} for g in ('control', 'experiment')]}}
    action = Action({'market': 'stock'}, [evaluated, experiment], [], None, context=CTX)
    stage = stages.registered_stage_registry().get('stage.diagnosis')
    stage.preconditions(action, CONFIG)
    monkeypatch.setattr(stages, 'gateway', lambda _: OfflineModel('negative'))
    result = await stage.executor(action, CONFIG)
    diag = dict(id='diag-id', type='StageDiagnosis', node_stage='diagnosis', quality='verified', metadata=deepcopy(action.metadata), content=result.content.model_dump(mode='json'))
    action.artifacts = [diag, evaluated]
    stages.report_preflight(action, None)
    reference = action.metadata['stage_input']['diagnosis']
    assert reference['artifact_id'] == 'diag-id' and reference['interval'] == diag['content']['interval']
    assert action.metadata['stage_lineage']['diagnosis'] == 'diag-id'
    class ReportModel:
        async def generate(self, request):
            assert json.loads(request.user_prompt)['diagnosis'] == reference
            return SimpleNamespace(response={'summary': '验证排名增益转负。', 'limitations': ['仅限开发期'],
                                             'findings': [{'metric': 'ic', 'interpretation': '比较两组信号。'}]})

    monkeypatch.setattr(stages, 'gateway', lambda _: ReportModel())
    report = (await stages.run_report(action, None)).content
    assert report.diagnosis == reference
    mock_ctx = SimpleNamespace(run_id='exp-id', iteration_id='iteration-2')
    exp = await MockExperiment().execute(None, mock_ctx)
    exp.training_metadata['settings'] = {}
    evaluated['metadata']['stage_input'] = {'experiment': exp.model_dump()}
    hypothesis = await MockHypothesis().execute(HypothesisInput(research_request='组合增益', iteration_id='iteration-2'), mock_ctx)
    hyp = {'type': 'StageHypothesis', 'id': 'hyp-id', 'node_stage': 'hypothesis',
           'metadata': {'iteration': 2, 'stage_lineage': {}}, 'content': hypothesis.model_dump()}
    report_artifact = {'type': 'StageReport', 'id': 'report-id', 'content': report.model_dump(),
                       'metadata': deepcopy(action.metadata)}
    report_artifact['input_artifact_ids'] = [evaluated['id'], diag['id']]
    action.lookup_artifact = {diag['id']: diag}.__getitem__
    for extra in ([], [diag]):
        action.artifacts = [hyp, evaluated, report_artifact, *extra]
        stages.reflection_preflight(action, None)
        assert action.metadata['stage_input']['evaluation']['metadata']['overfitting_diagnosis'] == reference
        assert action.metadata['stage_lineage']['diagnosis'] == diag['id']
    wrong = deepcopy(diag)
    wrong['content']['evaluation_id'] = 'another-evaluation'
    action.artifacts = [evaluated, wrong]
    with pytest.raises(ResearchError, match='不匹配'):
        stages.report_preflight(action, None)
    action.artifacts = [evaluated, {**experiment, 'id': 'other-experiment'}]
    with pytest.raises(ResearchError, match='不同实验'):
        stage.preconditions(action, CONFIG)
    evaluated['content']['metadata']['basic_check']['status'] = 'routine'
    action.artifacts = [evaluated, experiment]
    with pytest.raises(ResearchError, match='没有触发'):
        stage.preconditions(action, CONFIG)
