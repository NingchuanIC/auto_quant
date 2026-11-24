from datetime import date

import pytest
from fastapi.testclient import TestClient

from app.main import app, research_runtimes
from app.modules.hypothesis.llm import LLMHypothesis
from app.modules.hypothesis.module import MockHypothesis
from app.research_v2 import measurement, runtime as runtime_module
from app.research_v2.agent import AgentReply
from app.research_v2.contracts import ProposalDraft, ResearchError
from app.modules.hypothesis.contracts import MeasurementRequest
from app.research_v2.measurement import MeasurementOptions, check_measurement_request
from test_research_v2_qlib import wait_until


def draft(stage, inputs=(), **params):
    return ProposalDraft(capability_id='stage.' + stage, title=stage, research_question='近期动量的秩相关',
                         rationale='观察未来收益', skill='model-and-signal-analysis',
                         input_artifact_ids=[item['id'] for item in inputs], parameters=params,
                         success_criteria=['可核查样本与指标'], failure_criteria=['缺少样本'])


def test_explicit_observational_request_is_checked_at_measurement_preflight():
    request = MeasurementRequest(sample='validation', metrics=['rank_ic', 'low_minus_rest'], quantiles=5, return_basis='gross')
    options = MeasurementOptions(sample='validation', metrics=['ic', 'rank_ic', 'quantile_returns', 'low_minus_rest'], quantiles=5)
    check_measurement_request(request, options)
    for change in ({'sample': 'test'}, {'metrics': ['ic', 'quantile_returns']}, {'quantiles': 4}):
        with pytest.raises(ResearchError, match='登记'):
            check_measurement_request(request, options.model_copy(update=change))


def test_measurement_is_an_independent_branch_with_split_bound_evidence(monkeypatch):
    def dataset(market, pool, fields):
        dates = [date.fromisoformat('2018-07-02'), date.fromisoformat('2018-07-03'),
                 date.fromisoformat('2018-09-28'), date.fromisoformat('2018-10-08'),
                 date.fromisoformat('2018-10-09'), date.fromisoformat('2019-04-26')]
        return {'market': market, 'pool': pool, 'fields': sorted(fields), 'fingerprint': 'test'}, dates

    async def worker(op, action, params):
        assert op == 'factor_outcomes'
        assert params['expression'] == '$close / Ref($close, 10) - 1'
        assert params['label_expression'] == 'Ref($close, -2)/Ref($close, -1)-1'
        path = measurement.measurement_daily_path(params['daily_output_id'])
        path.parent.mkdir(parents=True)
        path.write_text('[]')
        return {'signal_window': params['window'], 'signal_days': 2, 'universe_rows': 8, 'signal_rows': 8,
                'paired_rows': 8, 'instruments': 4, 'sample_fingerprint': 'test', 'groups': [],
                'estimates': [{'metric': params['metrics'][0], 'mean': .1, 'ci95_low': None, 'ci95_high': None,
                               'hac_lag': None, 'days': 2, 'rows': 8}], 'limitations': []}

    async def director(runtime, session_id, turn, key):
        arts = runtime.store.snapshot(session_id)['artifacts']
        if not arts:
            return AgentReply('生成假设', draft('hypothesis'))
        if len(arts) <= 3:
            sample = 'validation' if len(arts) == 1 else 'test'
            metric = 'rank_ic' if len(arts) <= 2 else 'ic'
            return AgentReply('测量原始因子', draft('measurement', arts[:1], metrics=[metric], sample=sample))
        return AgentReply('完成。')

    monkeypatch.setattr(LLMHypothesis, 'execute', MockHypothesis.execute)
    monkeypatch.setattr(measurement, 'dataset', dataset)
    monkeypatch.setattr(runtime_module, 'dataset', dataset)
    monkeypatch.setattr(measurement, 'run_worker', worker)
    with TestClient(app) as client:
        runtime = research_runtimes[None]
        runtime.agent = director
        session = client.post('/api/research/sessions', json={'hypothesis': '近期动量与未来收益有关吗',
                              'approval_mode': 'auto', 'deepseek_api_key': 'test-key'}).raise_for_status().json()
        sid = session['id']
        snapshot = wait_until(lambda: runtime.store.snapshot(sid),
                              lambda s: (len(s['artifacts']) == 4 and not s['session']['active_turn'])
                              or s['agent_error'] or any(j['status'] == 'failed' for j in s['executions']), seconds=8)
        assert [a['type'] for a in snapshot['artifacts']] == ['StageHypothesis'] + ['StageMeasurement'] * 3
        assert snapshot['session']['holdout_used'] and snapshot['session']['holdout_start'] == '2018-10-08'
        hypothesis, validation, test, repeat = snapshot['artifacts']
        assert validation['content']['sample'] == 'validation' and test['content']['sample'] == 'test'
        assert {a['content']['hypothesis_id'] for a in (validation, test)} == {hypothesis['id']}
        assert all(a['evidence_ids'] and a['metadata']['dataset']['fingerprint'] == 'test' for a in (validation, test))
        assert all(a['iteration'] == 1 for a in snapshot['nodes'])
        revised = draft('hypothesis', [validation, hypothesis]).model_copy(update={'research_question': '动量强弱的关系是否随波动率而改变'})
        revised_preview = runtime.preview(sid, revised)
        preflight = revised_preview['preflight']
        context = preflight['stage_input']['context']
        assert preflight['iteration'] == 2 and preflight['stage_input']['research_request'] == revised.research_question
        assert preflight['stage_lineage'] == {'previous_hypothesis': hypothesis['id'], 'previous_measurement': validation['id']}
        assert context['validation_measurement']['statistics'] == validation['content']['statistics']
        assert context['previous_settings']['market'] == 'test250' and context['user_input']['original_question'] == session['brief']
        assert 'factor_constraints' not in context
        with pytest.raises(ResearchError, match='新的研究问题或明确修订'):
            runtime.preview(sid, revised.model_copy(update={'research_question': session['brief']}))
        with pytest.raises(ResearchError, match='验证期测量'):
            runtime.preview(sid, revised.model_copy(update={'input_artifact_ids': [hypothesis['id'], test['id']]}))
        with runtime.store.transaction(sid) as records:
            records.put('artifact', {**records.get('artifact', hypothesis['id']), 'id': 'another-hypothesis'})
        with pytest.raises(ResearchError, match='原假设在该轮'):
            runtime.preview(sid, revised.model_copy(update={'input_artifact_ids': ['another-hypothesis', validation['id']]}))
        assert test['metadata']['test_exposure']['status'] == 'first_observation'
        assert repeat['metadata']['test_exposure'] == {'window': test['content']['window'], 'status': 'overlapping_window',
                                                       'prior_artifact_ids': [test['id']]}
        with runtime.store.transaction(sid) as records:
            records.put('artifact', {'id': 'legacy-eval', 'quality': 'verified', 'type': 'StageEvaluation',
                                     'metadata': {'stage_input': {'experiment': {'training_metadata': {'settings':
                                         {'test_start': '2018-07-03', 'test_end': '2018-07-30'}}}}}})
            assert records.overlapping_tests({'start': '2018-07-10', 'end': '2018-07-31'}) == ['legacy-eval']
        with pytest.raises(ResearchError, match='已观察'):
            runtime.preview(sid, draft('measurement', [hypothesis], sample='validation', metrics=['rank_ic']))
        followup = runtime.preview(sid, draft('reflection', [hypothesis, validation]))
        history = followup['preflight']['stage_input']['experiment_history']
        assert history[0]['artifact_id'] == validation['id'] and history[0]['sample'] == 'validation'
        with pytest.raises(ResearchError, match='验证期'):
            runtime.preview(sid, draft('reflection', [hypothesis, test]))
        review = runtime.preview(sid, draft('reflection', [hypothesis, test], mode='assessment_only'))
        assert review['preflight']['stage_input']['experiment_history'] == []
        assert review['preflight']['stage_input']['test_measurements'][0]['artifact_id'] == test['id']
        with pytest.raises(ResearchError, match='quantiles'):
            runtime.preview(sid, draft('measurement', [hypothesis], sample='test', metrics=['quantile_returns']))
