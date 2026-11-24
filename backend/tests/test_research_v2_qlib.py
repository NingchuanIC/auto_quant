"""Opt-in smoke tests with workstation data and the production Qlib subprocesses."""
import os
import time
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.main import app, research_runtimes
from app.research_v2.agent import AgentReply
from app.research_v2.contracts import ProposalDraft


def wait_until(read, predicate, seconds=180):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        result = read()
        if predicate(result):
            return result
        time.sleep(.12)
    raise AssertionError(f'Expired waiting for {result}')


@pytest.mark.parametrize('market', ['stock', 'future'])
def test_real_qlib_worker_chain(market, monkeypatch):
    path = os.environ.get('QUANT_V2_SMOKE_DATASET')
    if not path:
        pytest.skip('Set QUANT_V2_SMOKE_DATASET for local Qlib smoke tests')
    from app.integrations.qlib import feature_catalog
    from app.research_v2 import capabilities

    root = Path(path) / ('stock' if market == 'stock' else 'futures')
    env = 'QUANT_STOCK_DATA_ROOT' if market == 'stock' else 'QUANT_FUTURE_DATA_ROOT'
    monkeypatch.setenv(env, str(root))
    monkeypatch.setattr(capabilities, 'STOCK_DATA_ROOT' if market == 'stock' else 'FUTURE_DATA_ROOT', root)
    if market == 'stock':
        monkeypatch.setattr(feature_catalog, 'CATALOG', root / 'features' / 'catalog.json')
    else:
        monkeypatch.setattr(feature_catalog, 'FUTURE_FEATURE_ROOT', root / 'features')
    pool = 'test250' if market == 'stock' else 'main_dev'
    windows = dict(train_start='2018-01-02', train_end='2018-04-28',
                   valid_start='2018-05-02', valid_end='2018-06-29',
                   test_start='2018-07-02', test_end='2018-08-31')
    factor = {'name': 'Change over three days', 'expression': '$close/Ref($close, 3)-1',
              'description': 'Trailing three-session return', 'hypothesis': 'Short-run reversal'}

    def draft(capability, parameters, inputs=()):
        return ProposalDraft(capability_id=capability, title=capability, research_question='Short-run reversal',
                             rationale='Test on aligned market observations', skill='factor-research',
                             input_artifact_ids=list(inputs), parameters=parameters,
                             success_criteria=['Finite result'], failure_criteria=['Missing sample'])

    actions = {}

    async def mock_agent(runtime, session_id, turn, key):
        return AgentReply('查看提案', actions[turn['message']]) if turn['source'] == 'user' else AgentReply('已观察真实结果')

    with TestClient(app) as client:
        research_runtimes[None].agent = mock_agent
        research_runtimes[None].registry = capabilities.default_registry()
        created = client.post('/api/research/sessions', json={'title': f'Qlib {market}', 'market': market}).json()
        base = f'/api/research/sessions/{created["id"]}'

        def state():
            return client.get(base).json()

        def propose(action):
            request = str(uuid4())
            actions[request] = action
            wait_until(state, lambda snapshot: not snapshot['session']['active_turn'])
            assert client.post(base + '/messages', json={'request_id': request, 'message': request}).status_code == 202
            return wait_until(lambda: client.get(base + '/proposals').json(), bool)[0]

        def approve_action(proposal):
            approve = f'{base}/proposals/{proposal["id"]}/approve'
            decision = {key: proposal[key] for key in ('digest', 'version')}
            response = client.post(approve, json=decision)
            assert response.status_code == 202, response.json()
            execution_id = response.json()['id']
            assert client.post(approve, json=decision).json()['id'] == execution_id
            return execution_id

        def terminal(execution_id):
            return wait_until(lambda: client.get(f'{base}/executions/{execution_id}').json(),
                              lambda result: result['status'] not in ('queued', 'running'))

        def output(execution_id):
            execution = terminal(execution_id)
            assert execution['status'] == 'completed', execution
            return next(item for item in state()['artifacts'] if item['execution_id'] == execution_id)

        def execute(action):
            return output(approve_action(propose(action)))

        first = execute(draft('factor.validate', {'factor': factor, 'pool': pool,
                                                  'window': {'start': windows['valid_start'], 'end': windows['valid_end']}}))
        assert first['content']['finite_rows'] > 0
        if market == 'stock':
            rejected = propose(draft('factor.validate', {'factor': {**factor, 'expression': '$close/Ref($close, 4)-1'},
                                                         'pool': pool, 'window': first['content']['window']}))
            assert client.post(f'{base}/proposals/{rejected["id"]}/reject',
                               json={'version': rejected['version'], 'digest': rejected['digest']}).status_code == 200
            revised = execute(draft('factor.validate', {'pool': pool, 'window': {'start': '2018-05-15', 'end': '2018-06-15'}},
                                   [first['id']]))
            assert revised['content']['factor']['expression'] == first['content']['factor']['expression']
            assert revised['content']['window'] != first['content']['window']
            first = revised
        settings = {**windows, 'market': pool, 'asset_type': market, 'model': 'LightGBM',
                    'baseline_factor_ids': ['base:ROC5', 'base:MA5'], 'num_boost_round': 8,
                    'early_stopping_rounds': 4}
        prediction = execute(draft('model.train', {'settings': settings}, [first['id']]))
        assert prediction['content']['window']['end'] < windows['test_start']
        diagnostics = execute(draft('model.overfitting_diagnostics', {}, [prediction['id']]))
        assert diagnostics['content']['groups']
        day = prediction['content']['window']['start']
        narrow_window = {'window': {'start': day, 'end': day}}
        independent_failure = approve_action(propose(draft('signal.robustness', narrow_window, [prediction['id']])))
        independent_signal = approve_action(propose(draft('signal.evaluate', {}, [prediction['id']])))
        snapshot = state()
        branch_nodes = [node for node in snapshot['nodes'] if node['execution_id'] in (independent_failure, independent_signal)]
        assert len(branch_nodes) == 2
        assert all(node['parent_node_ids'] == [prediction['node_id']] for node in branch_nodes)
        assert terminal(independent_failure)['status'] == 'failed'
        result = output(independent_signal)
        assert result['content']['overall']['days'] > 2
        robustness = execute(draft('signal.robustness', {}, [prediction['id']]))
        assert len(robustness['content']['subperiods']) == 2
        regime = execute(draft('signal.regime_analysis', {'lookback': 10}, [prediction['id']]))
        assert set(regime['content']['regimes']) == {'low_volatility', 'high_volatility'}
        portfolio = execute(draft('portfolio.backtest', {}, [prediction['id']]))
        assert client.get(f'{base}/artifacts/{portfolio["id"]}/series').json()['control']
        summary = execute(draft('research.generate_report', {'question': 'Does the factor add value?'},
                                [result['id'], portfolio['id']]))
        assert [finding['artifact_id'] for finding in summary['content']['findings']] == [result['id'], portfolio['id']]


def test_registered_validation_diagnostics_use_real_validation_recorders(monkeypatch):
    """Exercise optional diagnostics through the same approval and recorder paths as the workbench."""
    from app.modules.hypothesis import MockHypothesis
    from app.modules.hypothesis.llm import LLMHypothesis
    from app.research_v2 import registered_stages
    from app.integrations.qlib import feature_catalog

    path = os.environ.get('QUANT_V2_SMOKE_DATASET')
    if not path:
        pytest.skip('Set QUANT_V2_SMOKE_DATASET for local Qlib smoke tests')
    root = Path(path) / 'stock'
    monkeypatch.setenv('QUANT_STOCK_DATA_ROOT', str(root))
    monkeypatch.setattr(registered_stages, 'STOCK_DATA_ROOT', root)
    monkeypatch.setattr(feature_catalog, 'CATALOG', root / 'features' / 'catalog.json')
    monkeypatch.setattr(LLMHypothesis, 'execute', MockHypothesis.execute)

    async def select(runtime, session_id, turn, key):
        snapshot = runtime.store.snapshot(session_id)
        artifacts = snapshot['artifacts']
        by_kind = {a['type']: a for a in artifacts}
        analysis = [a for a in artifacts if a['type'] == 'StageDiagnostic']
        if not artifacts:
            stage, inputs, params = 'hypothesis', [], {}
        elif 'StagePreparation' not in by_kind:
            stage, inputs, params = 'preparation', [by_kind['StageHypothesis']], {'settings': {
                'instrument_limit': 70, 'num_boost_round': 6, 'early_stopping_rounds': 3,
                'train_start': '2018-01-02', 'train_end': '2018-04-27', 'valid_start': '2018-05-02',
                'valid_end': '2018-06-29', 'test_start': '2018-07-02', 'test_end': '2018-08-31',
            }}
        elif 'StageExperiment' not in by_kind:
            stage, inputs, params = 'experiment', [by_kind['StagePreparation']], {}
        elif 'StageEvaluation' not in by_kind:
            stage, inputs, params = 'evaluation', [by_kind['StageExperiment']], {}
        elif len(analysis) < 2:
            method = 'fit_gap' if not analysis else 'validation_stability'
            stage, inputs, params = 'diagnostic', [by_kind['StageExperiment'], by_kind['StageEvaluation']], {'method': method}
        else:
            return AgentReply('验证期证据已提交，研究收束。')
        draft = ProposalDraft(capability_id=f'stage.{stage}', title=stage, research_question='动量信号是否稳定',
                              rationale='根据现有证据选择下一步', skill='factor-research',
                              input_artifact_ids=[a['id'] for a in inputs], parameters=params,
                              success_criteria=['共同样本可核验'], failure_criteria=['缺少有效样本'])
        return AgentReply('已选择下一项分析', draft)

    with TestClient(app) as client:
        runtime = research_runtimes[None]
        runtime.agent = select
        session = client.post('/api/research/sessions', json={
            'hypothesis': '十日动量能否解释后续收益', 'deepseek_api_key': 'test-key', 'approval_mode': 'auto',
            'maximum_iterations': 1,
        }).raise_for_status().json()
        base = '/api/research/sessions/' + session['id']

        def terminal(state):
            return (state['agent_error'] or any(r['status'] == 'failed' for r in state['executions'])
                    or any(p['status'] == 'pending' for p in state['proposals'])
                    or (len(state['artifacts']) == 6 and not state['session']['active_turn']))

        state = wait_until(lambda: client.get(base).raise_for_status().json(), terminal, seconds=300)
        assert not state['agent_error'], state['agent_error']
        assert all(r['status'] == 'completed' for r in state['executions']), state['executions'][-1]['error']
        assert len(state['approvals']) == 6 and all(a['source'] == 'auto' for a in state['approvals'])
        fit, stability = [a['content'] for a in state['artifacts'] if a['type'] == 'StageDiagnostic']
        assert fit['method'] == 'fit_gap' and any('验证损失 −' in m['name'] for m in fit['metrics'])
        assert stability['method'] == 'validation_stability' and len(stability['metrics']) == 15
        assert fit['experiment_id'] == stability['experiment_id']
        assert fit['window'] == stability['window']
        assert '2018-05-02' <= stability['window']['start'] < stability['window']['end'] <= '2018-06-29'
        for artifact in state['artifacts']:
            if artifact['type'] == 'StageDiagnostic':
                assert artifact['evidence_ids'] and len(artifact['input_artifact_ids']) == 2

        hypothesis, experiment, diagnostic = [next(a for a in state['artifacts'] if a['type'] == kind)
                                              for kind in ('StageHypothesis', 'StageExperiment', 'StageDiagnostic')]
        reflection = ProposalDraft(capability_id='stage.reflection', title='验证期证据反思', research_question='是否值得迭代',
                                   rationale='使用验证诊断提出新假设', skill='evidence-based-reflection',
                                   input_artifact_ids=[hypothesis['id'], experiment['id'], diagnostic['id']], parameters={},
                                   success_criteria=['使用验证证据'], failure_criteria=['缺少诊断'])
        # A reflection can be proposed before the test evaluation exists.
        preview = runtime.preview(session['id'], reflection)
        inp = preview['preflight']['stage_input']
        assert inp['evaluation'] is None and inp['experiment_history'][0]['artifact_id'] == diagnostic['id']
        assert diagnostic['evidence_ids'][0] in preview['evidence_refs']
