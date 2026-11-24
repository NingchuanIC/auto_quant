from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.core.config import CHARTS_ROOT
from app.main import app, research_runtimes
from app.modules.evaluation.contracts import EvaluationOutput
from app.research_v2.agent import AgentReply
from app.research_v2.contracts import ResearchError
from app.research_v2.stages.evaluation.stage import QlibEvaluationBackend
from app.research_v2.store import SessionStore
from test_research_v2_qlib import wait_until
from test_walk_forward_stage import development_calendar, paired_inputs, propose


ASSESSMENT = '排序能力有所提高，组合收益仍需进一步验证。'


def test_approved_stages_update_one_research_record_per_round(tmp_path, monkeypatch):
    dates, _ = development_calendar(tmp_path, monkeypatch)
    next_action = {}
    outputs = iter([
        {'rank_ic': .12, 'cumulative_return': 0, 'max_drawdown': -.08},
        {'rank_ic': .18, 'cumulative_return': .02},
        None,
        {'rank_ic': .19, 'cumulative_return': .04, 'max_drawdown': 0},
    ])

    async def agent(_runtime, _session, turn, _key):
        return AgentReply('请审批', next_action.pop('draft')) if turn['source'] == 'user' else AgentReply('已读取结果')

    async def evaluate(_self, frozen, context):
        assert frozen.experiment.training_metadata['settings']['test_start'] == '2021-01-01'
        experiment = next(outputs)
        groups = ([{'group': 'control', 'metrics': {'rank_ic': .02}},
                   {'group': 'experiment', 'metrics': experiment}] if experiment is not None else [])
        path = CHARTS_ROOT / context.run_id / f'{context.iteration_id}.json'
        path.parent.mkdir(parents=True)
        path.write_text('{}', encoding='utf-8')
        return EvaluationOutput(signal_analysis_results={}, portfolio_analysis_results={}, benchmark_comparison={},
                                evaluation_artifacts=[], warnings=[], metadata={}, groups=groups,
                                evaluation_status='COMPLETED')

    monkeypatch.setattr(QlibEvaluationBackend, 'execute', evaluate)
    with TestClient(app) as client:
        runtime = research_runtimes[None]
        runtime.agent = agent
        root = '/api/research/sessions'
        session_id = client.post(root, json={'title': '迭代汇总'}).raise_for_status().json()['id']
        base = f'{root}/{session_id}'
        catalog = {row['id']: row for row in client.get(root + '/stage-catalog').raise_for_status().json()}
        assert catalog['stage.evaluation']['artifact_type'] == 'StageEvaluation'
        assert catalog['stage.iteration']['artifact_type'] == 'StageIteration'
        assert isinstance(catalog['stage.iteration']['module_input_schema']['properties']['assessment'], dict)
        _, trained = paired_inputs(session_id, dates)
        factor = trained['metadata']['stage_input']['factor_specifications'][0]
        reflection = {
            **{field: trained[field] for field in ('market', 'session_id', 'quality', 'version', 'files')},
            'id': 'reflection', 'node_id': 'reflection-node', 'node_stage': 'reflection', 'type': 'StageReflection',
            'metadata': {'iteration': 2, 'stage_lineage': {'hypothesis': 'h2'}},
            'content': {'hypothesis_assessment': ASSESSMENT, 'evidence_summary': '', 'limitations': [],
                        'proposed_improvements': [], 'proposed_next_hypothesis': '检验不同的回看窗口',
                        'next_factor_specifications': [factor], 'decision': 'REVIEW', 'rationale': '继续验证'},
        }
        first_round = {**trained, 'id': 'first-fit', 'node_id': 'first-fit-node',
                       'metadata': {**trained['metadata'], 'iteration': 1, 'stage_lineage': {'hypothesis': 'h1'}}}
        with runtime.store.transaction(session_id) as records:
            for item in (first_round, trained, reflection):
                records.put('artifact', item)
                records.put('node', {'id': item['node_id'], 'status': 'completed', 'output_artifact_ids': [item['id']],
                                     'capability_id': 'stage.' + item['node_stage']})

        with pytest.raises(ResearchError, match='StageExperiment'):
            runtime.preview(session_id, propose('stage.evaluation', ['reflection']))
        with pytest.raises(ResearchError, match='StageReflection'):
            runtime.preview(session_id, propose('stage.iteration', ['reflection', trained['id']]))

        def state():
            return client.get(base).raise_for_status().json()

        def propose_action(draft):
            wait_until(state, lambda s: not s['session']['active_turn'], seconds=20)
            next_action['draft'] = draft
            client.post(base + '/messages', json={'message': draft.title, 'request_id': str(uuid4())}).raise_for_status()
            return wait_until(lambda: client.get(base + '/proposals').raise_for_status().json(), bool, seconds=20)[0]

        def approve(proposal, status='completed'):
            path = f"{base}/proposals/{proposal['id']}/approve"
            signature = {field: proposal[field] for field in ('version', 'digest')}
            run_id = client.post(path, json=signature).raise_for_status().json()['id']
            assert client.post(path, json=signature).raise_for_status().json()['id'] == run_id
            return wait_until(state, lambda s: any(run['id'] == run_id and run['status'] == status
                                                  for run in s['executions']), seconds=20)

        pending = propose_action(propose('stage.evaluation', [first_round['id']]))
        assert state()['session']['iteration_summaries'] == {}
        first = approve(pending)['session']['iteration_summaries']
        assert first == {'1': {'rank_ic': .12, 'cumulative_return': 0, 'max_drawdown': -.08, 'assessment': None}}

        pending = propose_action(propose('stage.iteration', ['reflection']))
        assert pending['preflight']['stage_input']['assessment'] == ASSESSMENT
        handoff = approve(pending)
        assert handoff['artifacts'][-1]['content']['assessment'] == ASSESSMENT
        assert handoff['session']['iteration_summaries']['2'] == {
            'rank_ic': None, 'cumulative_return': None, 'max_drawdown': None, 'assessment': ASSESSMENT,
        }
        next_hypothesis = runtime.preview(session_id, propose('stage.hypothesis', [handoff['artifacts'][-1]['id']]))
        assert next_hypothesis['preflight']['iteration'] == 3
        assert ASSESSMENT not in str(next_hypothesis['preflight']['stage_input'])

        evaluated = approve(propose_action(propose('stage.evaluation', [trained['id']])))
        expected = {**first, '2': {'rank_ic': .18, 'cumulative_return': .02, 'max_drawdown': None, 'assessment': ASSESSMENT}}
        assert evaluated['session']['iteration_summaries'] == expected
        evaluation_id = evaluated['artifacts'][-1]['id']
        failed = approve(propose_action(propose('stage.evaluation', [trained['id']])), status='failed')
        assert failed['session']['iteration_summaries'] == expected
        assert failed['artifacts'][-1]['id'] == evaluation_id

        repeated = approve(propose_action(propose('stage.evaluation', [trained['id']])))
        assert repeated['session']['iteration_summaries'] == {
            **first, '2': {'rank_ic': .19, 'cumulative_return': .04, 'max_drawdown': 0, 'assessment': ASSESSMENT},
        }
        other = client.post(root, json={'title': '另一项研究'}).raise_for_status().json()
        assert other['iteration_summaries'] == {}


def test_existing_research_projects_committed_artifacts_before_its_first_update(tmp_path):
    from app.research_v2.iteration_summary import assessment_summary

    store = SessionStore(tmp_path / 'sessions.sqlite3')
    session_id = store.create('已有研究', 'stock')['id']
    evaluation = {'type': 'StageEvaluation', 'quality': 'verified', 'files': [], 'metadata': {'iteration': 1},
                  'content': {'evaluation_status': 'COMPLETED', 'groups': [
                      {'group': 'experiment', 'metrics': {'rank_ic': .3, 'max_drawdown': -.2}},
                  ]}}
    with store.transaction(session_id) as records:
        session = records.session()
        session.pop('iteration_summaries')
        records.put('session', session, update=True)
        records.put('artifact', {**evaluation, 'id': 'evaluation'})
        records.put('artifact', {**evaluation, 'id': 'failed', 'quality': 'failed'})
        records.put('artifact', {'id': 'reflection', 'type': 'StageReflection', 'quality': 'verified', 'files': [],
                                 'content': {'hypothesis_assessment': ASSESSMENT}})
        records.put('artifact', {'id': 'handoff', 'type': 'StageIteration', 'quality': 'verified', 'files': [],
                                 'content': {'completed_iteration': 1, 'reflection_id': 'reflection'}})
    expected = {'1': {'rank_ic': .3, 'max_drawdown': -.2, 'cumulative_return': None, 'assessment': ASSESSMENT}}
    assert store.snapshot(session_id)['session']['iteration_summaries'] == expected
    with store.transaction(session_id) as records:
        records.update_iteration_summary(2, assessment_summary('下一轮评价。'))
        assert records.session()['iteration_summaries']['1'] == expected['1']
    assert store.snapshot(session_id)['session']['iteration_summaries']['2']['assessment'] == '下一轮评价。'
