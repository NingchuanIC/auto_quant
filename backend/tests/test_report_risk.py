"""Cross-language report fixture from the registered report and reflection stages."""
import hashlib
import json
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

from app.modules.experiment.module import MockExperiment
from app.modules.hypothesis.llm import LLMHypothesis
from app.modules.hypothesis.module import HypothesisInput, MockHypothesis
from app.modules.preparation.contracts import PreparationSettings
from app.research_v2 import registered_stages as stages
from app.research_v2.basic_check import basic_check
from app.research_v2.block_bootstrap import BootstrapConfig
from app.research_v2.capabilities import Action
from app.research_v2.contracts import ResearchError
from app.research_v2.diagnosis import DiagnosisInput, diagnose
from app.research_v2.store import SessionStore, public_artifact


FIXTURE = Path(__file__).parent / 'fixtures' / 'report-risk.json'


@pytest.mark.asyncio
async def test_invalid_report_drafts_fall_back_to_approved_evidence():
    from app.research_v2.report import ReportInput, generate_report
    from app.llm.providers.deepseek import DeepSeekError

    requests = []
    class Model:
        async def generate(self, request):
            requests.append(request)
            if len(requests) == 1:
                return SimpleNamespace(response={'summary': '缺少字段'})
            return SimpleNamespace(response=dict(summary='无依据的分析', limitations=['样例'],
                findings=[dict(metric='mean_gain', interpretation='随意引用')]))

    inp = ReportInput(evaluation_id='current-eval', market='stock', test_window='2018-05-02 至 2018-06-27',
                      window_role='validation', control={'rank_ic': 0, 'ic': None, 'missing': None},
                      experiment={'rank_ic': -.01, 'ic': .03, 'missing': None}, warnings=['评估警告'])
    result = await generate_report(Model(), inp, SimpleNamespace(run_id='offline'))
    assert len(requests) == 2 and 'findings' in requests[1].system_prompt
    assert json.loads(requests[0].user_prompt)['allowed_metrics'] == ['ic', 'rank_ic']
    assert '模型解读未通过校验' in result.summary and '无依据的分析' not in result.model_dump_json()
    assert [(f.metric, f.control, f.experiment) for f in result.findings] == [('rank_ic', 0, -.01), ('ic', None, .03)]
    assert result.evaluation_id == inp.evaluation_id and result.evaluation_warnings == inp.warnings

    class Unavailable:
        async def generate(self, request):
            raise DeepSeekError('服务超时')
    with pytest.raises(DeepSeekError, match='超时'):
        await generate_report(Unavailable(), inp, SimpleNamespace(run_id='offline'))


def artifact(stage, content, lineage, inputs=()):
    return dict(id='sample-' + stage, type='Stage' + stage.title(), quality='verified',
                node_stage=stage, content=content, files=[], input_artifact_ids=list(inputs),
                metadata={'iteration': 1, 'stage_lineage': lineage})


async def sample(monkeypatch, decision):
    seen = {}
    class Model:
        async def generate(self, request):
            data = json.loads(request.user_prompt)
            if request.module_name == 'diagnosis':
                response = dict(reading='includes_zero', risk_interpretation='训练期的改善在验证期衰减，区间仍包含零。',
                                next_step='固定动量公式，换一个开发窗口检验增益能否复现。')
            elif request.module_name == 'report':
                response = dict(summary='本轮检验加入动量因子后，两组在验证期的排名与收益表现。',
                                findings=[dict(metric='cumulative_return', interpretation='两组累计收益相同。')],
                                limitations=['验证期已用于开发，结论仅适用于本轮因子组合。'])
            elif 'metadata' in data:
                seen['reflection_evidence'] = data['metadata']['analysis_report']['risk_evidence']
                response = dict(decision=decision, hypothesis_assessment=seen['reflection_evidence']['conclusion'],
                                rationale='验证期增益区间包含零，尚无依据把训练期改善解释为稳定效果。',
                                evidence_field='interval', validation_target={
                                    'RECHECK_WINDOW': '冻结动量公式，检验另一开发窗口中的平均排名增益能否稳定为正。',
                                    'NEW_FACTOR': '验证缩短动量回看周期能否改善验证期排名。', 'END': ''}[decision])
            else:
                assert data['risk_evidence'] == seen['reflection_evidence']
                response = dict(original_factor_id='momentum10', rationale='检验较短动量周期。',
                                factor_prompt=dict(factor_name='短期动量', description='九日动量',
                                                   qlib_expression='$close / Ref($close, 9) - 1', required_fields=['$close']))
            return SimpleNamespace(response=response)
    model = Model()
    monkeypatch.setattr(stages, 'gateway', lambda _: model)
    ctx = SimpleNamespace(run_id='risk-demo', iteration_id='iteration-1')
    hyp = await MockHypothesis().execute(HypothesisInput(research_request='验证动量增益', iteration_id='iteration-1'), ctx)
    hypothesis = artifact('hypothesis', hyp.model_dump(), {})
    experiment = await MockExperiment().execute(None, ctx)
    experiment.training_metadata['settings'] = PreparationSettings(
        train_start='2020-01-02', train_end='2020-02-07', valid_start='2020-06-01', valid_end='2020-06-29',
        test_start='2021-01-04', test_end='2021-06-30', baseline_factor_ids=[], baseline_factors=[]).model_dump(mode='json')
    rows = []
    for split, date, a, gains in [('train', '2020-01-02', 0., [.06]*20),
                                  ('validation', '2020-06-01', .02, [-.008]*10+[None]+[.012]*10)]:
        for day, gain in zip(pd.bdate_range(date, periods=len(gains)), gains, strict=True):
            rows.append(dict(split=split, date=str(day.date()), valid_count=12, rank_ic_a=a,
                             rank_ic_b=None if gain is None else a + gain, delta_b_minus_a=gain,
                             status='unavailable' if gain is None else 'ok', reasons=['constant_experiment'] if gain is None else []))
    daily = dict(rows=rows, status='available', experiment_artifact_id='sample-experiment',
                 sha256=hashlib.sha256(json.dumps(rows).encode()).hexdigest())
    window = dict(split='validation', start='2020-06-01', end=rows[-1]['date'])
    groups = [dict(group=g, metrics=dict(cumulative_return=.01)) for g in ('control', 'experiment')]
    check = basic_check(daily, SimpleNamespace(metadata={'evaluation_window': window}, groups=groups))
    evaluated = artifact('evaluation', dict(signal_analysis_results={}, portfolio_analysis_results={}, benchmark_comparison={},
                         evaluation_artifacts=[], evaluation_status='COMPLETED', warnings=[], groups=groups,
                         metadata={'basic_check': check, 'evaluation_window': window}),
                         {'hypothesis': hypothesis['id'], 'experiment': daily['experiment_artifact_id']})
    evaluated['metadata']['stage_input'] = {'experiment': experiment.model_dump()}
    inp = DiagnosisInput(evaluation_id=evaluated['id'], experiment_id=daily['experiment_artifact_id'], basic_check=check,
                         factor_ids=['momentum10'], config=BootstrapConfig(block_length=10))
    diagnosis = artifact('diagnosis', (await diagnose(inp, daily, model, ctx)).model_dump(mode='json'), stages.inherited(evaluated)[0])
    action = Action({'market': 'stock'}, [evaluated, diagnosis], [], None, context=ctx)
    stages.report_preflight(action, None)
    output = (await stages.run_report(action, None)).content
    report = artifact('report', output.model_dump(mode='json'), action.metadata['stage_lineage'], [evaluated['id'], diagnosis['id']])
    action.artifacts = [hypothesis, evaluated, report]
    action.lookup_artifact = {diagnosis['id']: diagnosis}.__getitem__
    stages.reflection_preflight(action, None)
    reflected = (await stages.run_reflection(action, None)).content
    reflection = artifact('reflection', reflected.model_dump(mode='json'), action.metadata['stage_lineage'])
    reflection['input_artifact_ids'] = [a['id'] for a in action.artifacts]
    reflection['metadata']['stage_input'] = action.metadata['stage_input']
    return dict(report=public_artifact(report)['content'], **seen, reflection=reflection['content']), action, reflection


@pytest.mark.asyncio
@pytest.mark.parametrize('decision', ['END', 'RECHECK_WINDOW', 'NEW_FACTOR'])
async def test_report_evidence_reaches_decision(monkeypatch, decision, tmp_path):
    result, action, reflection = await sample(monkeypatch, decision)
    risk = result['report']['risk_evidence']
    assert risk == result['reflection_evidence']
    assert [risk['periods'][s]['mean_gain'] for s in ('train', 'validation')] == pytest.approx([.060, .002])
    assert (risk['interval']['lower'], risk['interval']['upper']) == pytest.approx((-.008, .012))
    assert risk['conclusion'] == '训练期改善明显，验证期尚未确认有正向增益。'
    out = reflection['content']
    assert out['decision'] == decision and out['rationale']
    if decision == 'END':
        assert out['next_factor_specifications'] == [] and not out['proposed_next_hypothesis']
        with pytest.raises(ResearchError, match='结束'):
            stages.handoff_from_reflection(reflection)
    else:
        handoff = stages.handoff_from_reflection(reflection)
        assert out['validation_target'] in handoff.next_hypothesis
        assert handoff.recheck_window == (decision == 'RECHECK_WINDOW')
        if handoff.recheck_window:
            assert out['next_factor_specifications'] == action.metadata['stage_input']['factors']
            assert result == json.loads(FIXTURE.read_text(encoding='utf-8'))
            # Open the next hypothesis through the same chain used by the workbench.
            ancestors = {a['id']: a for a in action.artifacts}
            ancestors['sample-diagnosis'] = action.lookup_artifact('sample-diagnosis')
            next_action = Action({'market': 'stock'}, [reflection], [], None, lookup_artifact=ancestors.__getitem__)
            stages.hypothesis_preflight(next_action, stages.HypothesisOptions())
            inp = HypothesisInput.model_validate(next_action.metadata['stage_input'])
            ctx = SimpleNamespace(iteration_id='iteration-2')
            next_hyp = await LLMHypothesis(None).execute(inp, ctx)
            assert [f.model_dump(mode='json') for f in next_hyp.factor_specifications] == out['next_factor_specifications']
            next_action.artifacts = [dict(artifact('hypothesis', next_hyp.model_dump(), {}), metadata=deepcopy(next_action.metadata))]
            with pytest.raises(ResearchError, match='不同的开发验证窗口'):
                stages.preparation_preflight(next_action, stages.PreparationOptions())
            monkeypatch.setattr(stages, 'STOCK_DATA_ROOT', tmp_path)
            calendar = tmp_path / 'qlib_cn/calendars/day.txt'
            calendar.parent.mkdir(parents=True)
            calendar.write_text('2020-07-01')
            changed = {**inp.context['previous_settings'], 'valid_start': '2020-07-01', 'valid_end': '2020-07-31'}
            del changed['baseline_factors']
            stages.preparation_preflight(next_action, stages.PreparationOptions(settings=changed))
            assert next_action.metadata['window'] == {'start': '2020-07-01', 'end': '2020-07-31'}
        else:
            assert 'Ref($close, 9)' in handoff.factors[0].qlib_expression
    # Simulate divergence between what the report displays and its source artifacts.
    action.artifacts = deepcopy(action.artifacts)
    action.artifacts[-1]['content']['risk_evidence']['interval']['lower'] = 0
    with pytest.raises(ResearchError, match='证据.*不一致'):
        stages.reflection_preflight(action, None)


def test_historical_reports_recover_only_recorded_evidence(tmp_path):
    saved = json.loads(FIXTURE.read_text(encoding='utf-8'))['report']
    legacy = {k: v for k, v in saved.items() if k not in ('risk_evidence', 'diagnosis', 'basic_check')}
    evaluation = artifact('evaluation', {'metadata': {'basic_check': saved['basic_check']}}, {})
    report = artifact('report', legacy, {'evaluation': evaluation['id']}, [evaluation['id']])
    store = SessionStore(tmp_path / 'old.sqlite')
    sid = store.create('历史报告', 'stock')['id']
    with store.transaction(sid) as records:
        assert public_artifact(report, records)['content']['risk_evidence']['status'] == 'unrecorded'
        records.put('artifact', evaluation)
        risk = public_artifact(report, records)['content']['risk_evidence']
        assert risk['periods'] == saved['basic_check']['periods']
        assert risk['diagnosis_id'] is None and risk['status'] == 'insufficient'
        evaluation['content']['metadata']['basic_check']['evidence_gaps'] = [
            {'code': 'missing_daily_rank_ic', 'message': '缺少逐日数据'}]
        records.put('artifact', evaluation, update=True)
        assert public_artifact(report, records)['content']['risk_evidence']['status'] == 'unrecorded'
    assert 'risk_evidence' not in legacy
