"""Default HTTP workbench and Qlib workers, with synthetic prices and offline model replies."""
import asyncio
import json
from threading import Event
from copy import deepcopy
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage

from app.main import app, research_runtimes
from app.llm.providers.deepseek import DeepSeekError
from app.modules.hypothesis.module import MockHypothesis
from app.research_v2 import registered_stages as stages
from app.research_v2.agent import AgentReply, STAGE_SKILLS, run_agent
from app.research_v2.basic_check import CheckThresholds, basic_check
from app.research_v2.capabilities import Action
from app.research_v2.contracts import ResearchError
from test_registered_development_window import legacy_evaluation_registry, local_prices
from test_research_v2 import RecordingModel, action, call
from test_research_v2_qlib import wait_until


def draft(stage, *sources, **params):
    capability = 'stage.' + stage
    return action(capability_id=capability, skill=STAGE_SKILLS[capability], parameters=params,
                  input_artifact_ids=[s['id'] for s in sources])


@pytest.mark.parametrize('case,mode', [('routine', 'auto'), ('flagged', 'manual'),
                                       ('basic_gap', 'auto'), ('interval_gap', 'auto')])
def test_workbench_diagnosis_flow(tmp_path, monkeypatch, case, mode):
    local_prices(tmp_path, 'future', 'main_dev')
    monkeypatch.setenv('QUANT_FUTURE_DATA_ROOT', str(tmp_path))
    monkeypatch.setattr(stages, 'FUTURE_DATA_ROOT', tmp_path)
    flags = case in ('flagged', 'interval_gap')
    limits = CheckThresholds(min_shared_instruments=5 if case == 'basic_gap' else 2, min_valid_days=2,
                             positive_train_gain=2, high_validation_gain=2,
                             high_cumulative_return=0.000001 if flags else 10)
    monkeypatch.setattr(stages, 'basic_check', lambda daily, output: basic_check(daily, output, limits))
    monkeypatch.setattr(stages.LLMHypothesis, 'execute', MockHypothesis.execute)
    settings = dict(asset_type='future', market='main_dev', model='LinearModel', baseline_factor_ids=['base:ROC5'],
                    train_start='2020-01-02', train_end='2020-01-31', valid_start='2020-02-01', valid_end='2020-02-28',
                    test_start='2022-05-02', test_end='2022-09-30')
    attempts = []
    release_diagnosis = Event()
    explicit_requests = {}

    class OfflineGateway:
        async def generate(self, request):
            data = json.loads(request.user_prompt)
            if request.module_name == 'diagnosis':
                attempts.append(request.run_id)
                if case == 'flagged' and len(attempts) == 1:
                    assert await asyncio.to_thread(release_diagnosis.wait, 10)
                    raise DeepSeekError('模拟服务暂时不可用')
                response = dict(reading=data['reading'], risk_interpretation='排名证据有限，收益原因仍待核验。',
                                next_step='复核验证期持仓收益。')
            elif request.module_name == 'report':
                response = dict(summary='本轮验证期比较', findings=[dict(metric='days', interpretation='覆盖天数')],
                                limitations=['合成行情'])
            elif 'metadata' in data:
                assert data['metadata']['analysis_report']['summary'] == '本轮验证期比较'
                assert data['metadata']['analysis_report']['risk_evidence']['periods']
                response = dict(hypothesis_assessment='本轮验证期观察需要复核。', decision='NEW_FACTOR',
                                rationale='两期排名增益提示应验证窗口敏感性。', evidence_field='periods',
                                validation_target='缩短动量周期后复核验证期增益方向。')
            else:
                factor, = data['factors']
                response = dict(original_factor_id=factor['factor_id'], rationale='复核窗口敏感性。',
                                factor_prompt=dict(factor_name='短期动量', description='缩短回看周期。',
                                                   qlib_expression=factor['qlib_expression'].replace('10', '9'),
                                                   required_fields=factor['required_fields']))
            return SimpleNamespace(response=response)

    monkeypatch.setattr(stages, 'gateway', lambda _: OfflineGateway())

    async def offline_agent(runtime, sid, turn, key):
        if turn['message'] in explicit_requests:
            # A planner that bypasses the tool preview must still fail at submission.
            return AgentReply('请求阶段', explicit_requests[turn['message']])
        state = runtime.store.snapshot(sid)
        outputs = {a['node_stage']: a for a in state['artifacts']}
        if turn['source'] == 'user':
            proposal = draft('hypothesis')
        elif state['executions'][-1]['status'] == 'failed':
            return AgentReply('可重试失败阶段')
        else:
            last = state['nodes'][-1]['capability_id'].removeprefix('stage.')
            if last == 'hypothesis':
                proposal = draft('preparation', outputs[last], settings=settings)
            elif last == 'preparation':
                proposal = draft('experiment', outputs[last])
            elif last == 'experiment':
                proposal = draft('evaluation', outputs[last])
            elif last == 'evaluation':
                check = outputs[last]['content']['metadata']['basic_check']
                if check['status'] == 'needs_diagnosis':
                    assert 'needs_diagnosis' in turn['message']
                    options = {'block_length': 50} if case == 'interval_gap' else {}
                    proposal = draft('diagnosis', outputs[last], outputs['experiment'], **options)
                else:
                    proposal = draft('report', outputs[last])
            elif last == 'diagnosis':
                proposal = draft('report', outputs['evaluation'], outputs[last])
            elif last == 'report':
                from app.research_v2.store import encode
                assert encode(outputs['report']['content']['risk_evidence']) in turn['message']
                proposal = draft('reflection', outputs['hypothesis'], outputs['evaluation'], outputs[last])
            else:
                return AgentReply('已完成本轮反思')
        model = RecordingModel(responses=[call('propose_research_action', {'action': proposal.model_dump()}),
                                          AIMessage(content='已提交阶段提案')])
        return await run_agent(runtime, sid, turn, key, model_override=model)

    with TestClient(app) as client:
        runtime = research_runtimes[None]
        monkeypatch.setattr(runtime, 'agent', offline_agent)
        assert 'model.overfitting_diagnostics' not in runtime.registry.entries
        body = dict(title='离线工作台集成测试', market='future', approval_mode=mode, deepseek_api_key='offline')
        if mode == 'auto':
            body['maximum_iterations'] = 2
        sid = client.post('/api/research/sessions', json=body).raise_for_status().json()['id']
        # Replay an existing pre-walk-forward session, which retains the old diagnosis contract.
        legacy_evaluation_registry(runtime.registry, monkeypatch)
        base = '/api/research/sessions/' + sid
        def state():
            return client.get(base).raise_for_status().json()

        def approve(p):
            decision = {k: p[k] for k in ('version', 'digest')}
            return client.post(f'{base}/proposals/{p["id"]}/approve', json=decision).raise_for_status().json()

        client.post(base + '/messages', json=dict(request_id=str(uuid4()), message='检验动量',
                                                   deepseek_api_key='offline')).raise_for_status()
        while True:
            # Auto approval may run preparation, Qlib training and evaluation in one wait.
            # Use the shared Qlib integration timeout even when no manual prompt intervenes.
            snapshot = wait_until(state, lambda s: not s['session']['active_turn'] and (
                any(p['status'] == 'pending' for p in s['proposals']) or
                any(e['status'] == 'failed' and not e.get('retry_proposal_id') for e in s['executions']) or
                any(n.get('round_completed') for n in s['nodes']) or s['agent_error']))
            assert not snapshot['agent_error'], snapshot['agent_error']
            failed = next((e for e in snapshot['executions'] if e['status'] == 'failed' and not e.get('retry_proposal_id')), None)
            if failed:
                assert case == 'flagged' and failed['error']['code'] == 'MODEL_STAGE_FAILED', failed
                assert not any(a['type'] == 'StageDiagnosis' for a in snapshot['artifacts'])
                evaluation = next(a for a in snapshot['artifacts'] if a['type'] == 'StageEvaluation')
                with pytest.raises(ResearchError, match='先完成.*诊断'):
                    runtime.preview(sid, draft('report', evaluation))
                retry = client.post(f'{base}/executions/{failed["id"]}/retry').raise_for_status().json()
                retry_url = f'{base}/executions/{failed["id"]}/retry'
                assert client.post(retry_url).json()['id'] == retry['id']
                client.post(f'{base}/proposals/{retry["id"]}/reject',
                            json={k: retry[k] for k in ('digest', 'version')}).raise_for_status()
                renewed = client.post(retry_url).raise_for_status().json()
                assert renewed['id'] != retry['id'] and renewed['status'] == 'pending'
                approve(renewed)
                continue
            pending = [p for p in snapshot['proposals'] if p['status'] == 'pending']
            if not pending:
                break
            assert mode == 'manual', pending[0].get('review_reason')
            if case == 'flagged' and pending[0]['capability_id'] == 'stage.diagnosis' and not attempts:
                duplicate = runtime.preview(sid, runtime._proposal_draft(pending[0]))
                with runtime.store.transaction(sid) as records:
                    records.put('proposal', duplicate)
                try:
                    original = approve(pending[0])
                    assert approve(duplicate)['id'] == original['id']
                finally:
                    release_diagnosis.set()
            else:
                approve(pending[0])

        outputs = {a['node_stage']: a for a in snapshot['artifacts']}
        ev, rep, ref = [outputs[k] for k in ('evaluation', 'report', 'reflection')]
        check = ev['content']['metadata']['basic_check']
        assert check['status'] == ('needs_diagnosis' if flags else 'insufficient_evidence' if case == 'basic_gap' else 'routine'), check
        assert rep['content']['basic_check'] == check
        assert ref['metadata']['stage_lineage']['report'] == rep['id']
        assert set(rep['content']['limitations']) <= set(ref['content']['limitations'])
        assert ('diagnosis' in outputs) == flags
        assert {a['source'] for a in snapshot['approvals']} == {mode}
        if case == 'basic_gap':
            assert all(gap['message'] in rep['content']['limitations'] for gap in check['evidence_gaps'])
            no_metrics = deepcopy(ev)
            for group in no_metrics['content']['groups']:
                group['metrics'] = {'cumulative_return': None}
            report_action = Action(snapshot['session'], [no_metrics], [], None)
            stages.report_preflight(report_action, None)
            report_input = stages.ReportInput.model_validate(report_action.metadata['stage_input'])
            limited = asyncio.run(stages.generate_report(None, report_input, None))
            assert limited.findings == [] and '证据不足' in limited.summary
        if flags:
            diagnosis = outputs['diagnosis']
            assert rep['content']['diagnosis']['artifact_id'] == diagnosis['id']
            assert ref['metadata']['stage_input']['evaluation']['metadata']['overfitting_diagnosis']['artifact_id'] == diagnosis['id']
            if case == 'interval_gap':
                assert diagnosis['content']['reading'] == 'insufficient'
                assert diagnosis['content']['interval']['reason'] in rep['content']['limitations']
            with pytest.raises(ResearchError, match='先完成.*诊断'):
                runtime.preview(sid, draft('report', ev))
        with pytest.raises(ResearchError, match='报告'):
            runtime.preview(sid, draft('reflection', outputs['hypothesis'], ev))
        assert runtime.preview(sid, draft('hypothesis', ref))['preflight']['iteration'] == 2
        assert runtime.preview(sid, draft('iteration', ref))['preflight']['stage_input']['reflection_id'] == ref['id']

        # Fresh proposals with the same committed inputs share the completed execution and evidence.
        repeats = [draft('evaluation', outputs['experiment'])]
        if case == 'flagged':
            repeats.append(draft('diagnosis', outputs['experiment'], ev))
        for repeated in repeats:
            p = runtime.preview(sid, repeated)
            with runtime.store.transaction(sid) as records:
                records.put('proposal', p)
            previous = outputs[repeated.capability_id.removeprefix('stage.')]['execution_id']
            assert approve(p)['id'] == previous
        assert len(state()['evidence']) == len(snapshot['evidence'])
        assert len(state()['nodes']) == len(snapshot['nodes'])

        if case == 'flagged':
            def rejected(proposal, code):
                request = str(uuid4())
                explicit_requests[request] = proposal
                client.post(base + '/messages', json=dict(request_id=request, message=request,
                                                          deepseek_api_key='offline')).raise_for_status()
                rejected_state = wait_until(state, lambda s: not s['session']['active_turn'], seconds=5)
                assert rejected_state['agent_error']['code'] == code
                assert len(rejected_state['nodes']) == len(snapshot['nodes'])

            rejected(draft('report', ev), 'DIAGNOSIS_REQUIRED')
            rejected(draft('reflection', outputs['hypothesis'], ev, diagnosis), 'REPORT_REQUIRED')
            rejected(draft('hypothesis', ev), 'INCOMPATIBLE_ARTIFACT')
            rejected(draft('iteration', ev), 'INCOMPATIBLE_ARTIFACT')
            with runtime.store.transaction(sid) as records:
                # Historical fixtures keep the apparent evaluation ID, isolating the lineage checks.
                other_round = deepcopy(records.get('artifact', diagnosis['id']))
                other_round['id'] = str(uuid4())
                other_round['metadata']['iteration'] += 1
                records.put('artifact', other_round)
                other_branch = deepcopy(records.get('artifact', diagnosis['id']))
                other_branch['id'] = str(uuid4())
                other_branch['metadata']['stage_lineage']['hypothesis'] = 'sibling-hypothesis'
                records.put('artifact', other_branch)
                legacy = records.get('artifact', ref['id'])
                legacy['id'] = str(uuid4())
                legacy['input_artifact_ids'].remove(rep['id'])
                del legacy['metadata']['stage_lineage']['report']
                records.put('artifact', legacy)
                legacy_handoff = {**legacy, 'id': str(uuid4()), 'node_stage': 'iteration', 'type': 'StageIteration',
                                  'input_artifact_ids': [legacy['id']],
                                  'metadata': {'iteration': 1, 'stage_lineage': {
                                      **legacy['metadata']['stage_lineage'], 'reflection': legacy['id']}}}
                records.put('artifact', legacy_handoff)
            for other in (other_round, other_branch):
                rejected(draft('report', ev, other), 'INCOMPATIBLE_ARTIFACT')
            rejected(draft('iteration', legacy), 'INCOMPATIBLE_ARTIFACT')
            for parent in (legacy, legacy_handoff):
                rejected(draft('hypothesis', parent), 'INCOMPATIBLE_ARTIFACT')
            foreign_sid = client.post('/api/research/sessions', json=body).raise_for_status().json()['id']
            with pytest.raises(ResearchError) as missing:
                runtime.preview(foreign_sid, draft('report', ev, diagnosis))
            assert missing.value.code == 'NOT_FOUND'

            # The same previous reflection opens round two either directly or via a committed handoff.
            request = str(uuid4())
            explicit_requests[request] = draft('iteration', ref)
            client.post(base + '/messages', json=dict(request_id=request, message=request,
                                                      deepseek_api_key='offline')).raise_for_status()
            pending = wait_until(lambda: client.get(base + '/proposals').json(), bool, seconds=5)
            approve(pending[0])
            handoff = wait_until(lambda: next((a for a in state()['artifacts'] if a['node_stage'] == 'iteration'
                                               and a['id'] != legacy_handoff['id']), None), bool, seconds=5)
            for parent in (ref, handoff):
                prepared = runtime.preview(sid, draft('hypothesis', parent))['preflight']
                assert prepared['iteration'] == 2
                assert prepared['stage_input']['context']['factor_constraints'] == handoff['content']['factors']
