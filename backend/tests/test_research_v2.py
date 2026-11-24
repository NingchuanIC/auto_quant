import asyncio
import json
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from starlette.requests import Request

from app.main import app, research_runtimes
from app.research_v2.agent import AgentReply, run_agent
from app.research_v2.api import router_for
from app.research_v2.capabilities import default_registry
from app.research_v2.contracts import Decision, Message, ProposalDraft, ResearchError, ResearchTitle, StageDecision, StageProposalDraft
from app.research_v2.runtime import ResearchRuntime
from app.research_v2.store import SessionStore
from app.services.factor_library import FactorLibrary
from test_research_v2_qlib import wait_until


FACTOR = {'name': 'Reversal', 'expression': '$close/Ref($close, 3)-1',
          'hypothesis': 'Short-run reversal', 'description': 'Trailing three-session return'}


def action(**changes):
    return ProposalDraft.model_validate({
        'capability_id': 'factor.construct', 'title': '验证反转构造', 'research_question': '反转假设',
        'rationale': '固定公式以便验证', 'skill': 'factor-research', 'parameters': FACTOR,
        'success_criteria': ['定义通过校验'], 'failure_criteria': ['公式不可执行'], **changes,
    })


def call(name, args):
    return AIMessage(content='', tool_calls=[{'name': name, 'args': args, 'id': uuid4().hex, 'type': 'tool_call'}])


class RecordingModel(FakeMessagesListChatModel):
    seen: list = []
    advertised: list = []

    def bind_tools(self, tools, **kwargs):
        self.advertised.append([getattr(tool, 'name', tool) for tool in tools])
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        self.seen.append(messages)
        return super()._generate(messages, stop, run_manager, **kwargs)


def test_agent_sdk_api_approval_edit_dag_and_session_isolation():
    brief = '  先研究三日反转。\n暂时保持收盘价公式。  '
    model = RecordingModel(responses=[
        call('read_file', {'file_path': '/factor-research/SKILL.md'}),
        *(call('get_session_state', {}) for _ in range(6)),
        call('propose_research_action', {'action': action().model_dump(mode='json')}),
        AIMessage(content=[{'type': 'thinking', 'thinking': 'private'},
                           {'type': 'text', 'text': '待审批'}]),
    ])

    async def mocked_deepseek(runtime, session_id, turn, key):
        if turn['source'] == 'event':
            return AgentReply('已收到结果')
        return await run_agent(runtime, session_id, turn, key, model_override=model)

    with TestClient(app) as client:
        research_runtimes[None].agent = mocked_deepseek
        research_runtimes[None].registry = default_registry()
        session = client.post('/api/research/sessions', json={'title': '反转研究'}).json()
        base = f'/api/research/sessions/{session["id"]}'
        assert client.get(base + '/graph').json()['nodes'] == []
        assert client.post(base + '/messages', json={'message': brief, 'request_id': 'first-request'}).status_code == 202
        snapshot = wait_until(lambda: client.get(base).json(), lambda state: not state['session']['active_turn'], seconds=20)
        assert snapshot['session']['brief'] == brief
        assert snapshot['nodes'] == snapshot['executions'] == []
        assert snapshot['evidence'] == []
        assert isinstance(model.seen[0][-1], HumanMessage) and model.seen[0][-1].content == brief
        assert 'execute' not in model.advertised[0] and 'task' not in model.advertised[0]
        assert any(isinstance(msg, ToolMessage) and 'Negative Ref' in str(msg.content)
                   for msg in model.seen[1])
        assert len(model.seen) == 9
        assert all('private' not in item['content'] for item in snapshot['messages'])
        assert len(snapshot['proposals']) == 1, snapshot.get('agent_error')
        proposal = snapshot['proposals'][0]
        path = f'{base}/proposals/{proposal["id"]}'
        old_signature = {key: proposal[key] for key in ('version', 'digest')}
        changed = client.put(path, json={**old_signature, 'parameters': {**FACTOR, 'name': 'Edited reversal'}}).json()
        assert changed['version'] == 2
        assert client.post(path + '/approve', json=old_signature).status_code == 409
        binding = {key: changed[key] for key in ('version', 'digest')}
        approved = client.post(path + '/approve', json=binding)
        assert approved.status_code == 202
        assert client.post(path + '/approve', json=binding).json()['id'] == approved.json()['id']
        snapshot = wait_until(lambda: client.get(base).json(), lambda state: bool(state['artifacts']), seconds=20)
        assert len(snapshot['nodes']) == len(snapshot['executions']) == len(snapshot['approvals']) == 1
        assert [(p['version'], p['status']) for p in snapshot['proposal_history']] == [(1, 'revised')]
        artifact = snapshot['artifacts'][0]
        assert artifact['content']['name'] == 'Edited reversal'
        another = client.post('/api/research/sessions', json={'title': '其他研究'}).json()
        assert client.get(f'/api/research/sessions/{another["id"]}/artifacts/{artifact["id"]}').status_code == 404
        events = client.get(base + '/events?after=' + str(proposal_event(client, base))).json()
        assert [event['sequence'] for event in events] == sorted({event['sequence'] for event in events})
        assert {'proposal.updated', 'proposal.approved', 'node.created', 'artifact.committed'} <= {item['type'] for item in events}


def proposal_event(client, base):
    return next(item['sequence'] for item in client.get(base + '/events').json() if item['type'] == 'proposal.created')


def test_create_from_hypothesis_names_session_and_turns_plain_reply_into_proposal():
    class NamingModel(RecordingModel):
        def with_structured_output(self, schema, **kwargs):
            from langchain_core.runnables import RunnableLambda

            if schema is StageDecision:
                draft = StageProposalDraft.model_validate(action(capability_id='stage.hypothesis', parameters={})
                                                          .model_dump(exclude={'skill'}))
                return RunnableLambda(lambda _: StageDecision(action=draft, message='已提出研究假设阶段。'))

            assert schema is ResearchTitle
            async def title(messages):
                assert messages[-1].content == brief
                return schema(title='三日反转假设')

            return RunnableLambda(title)

    brief = '  检验三日反转。\n保持原始假设格式。  '
    model = NamingModel(responses=[AIMessage(content='收到研究假设。')])

    async def mocked_deepseek(runtime, session_id, turn, key):
        return await run_agent(runtime, session_id, turn, key, model_override=model)

    with TestClient(app) as client:
        research_runtimes[None].agent = mocked_deepseek
        root = '/api/research/sessions'
        data = {'hypothesis': brief, 'market': 'stock', 'approval_mode': 'manual', 'request_id': str(uuid4())}
        created = client.post(root, json=data)
        assert created.status_code == 201
        session = created.json()
        assert session['brief'] == brief
        base = root + '/' + session['id']
        assert client.post(root, json=data).json()['id'] == session['id']
        assert client.post(root, json={**data, 'hypothesis': '不同的假设'}).status_code == 409
        state = wait_until(lambda: client.get(base).json(), lambda state: not state['session']['active_turn'], seconds=20)
        assert state['session']['title'] == '三日反转假设'
        assert [msg['content'] for msg in state['messages'] if msg['role'] == 'user'] == [brief]
        assert model.seen[0][-1].content == brief
        assert not state['agent_error']
        assert state['nodes'] == state['executions'] == []
        proposal, = state['proposals']
        assert proposal['capability_id'] == 'stage.hypothesis'
        assert proposal['status'] == 'pending'
        assert proposal['preflight']['stage_input']['research_request'] == brief
        assert any(event['payload'].get('title') == '三日反转假设' for event in client.get(base + '/events').json())
        entry = next(item for item in client.get(root).json() if item['id'] == session['id'])
        assert entry['brief'] == brief and entry['activity_status'] == 'pending_review'
        assert entry['latest_stage_title'] == proposal['title']


def test_one_line_research_policy_can_be_changed_and_replayed(monkeypatch):
    async def quiet_agent(*_):
        return AgentReply('已记录研究要求。')

    root = '/api/research/sessions'
    with TestClient(app) as client:
        research_runtimes[None].agent = quiet_agent
        data = {'hypothesis': '检验三日反转', 'request_id': str(uuid4()), 'research_preferences': '使用线性模型'}
        created = client.post(root, json=data).raise_for_status().json()
        assert (created['approval_mode'], created['maximum_iterations']) == ('auto', 3)
        assert created['research_preferences'] == '使用线性模型'
        endpoint = f'{root}/{created["id"]}/policy'
        manual = client.patch(endpoint, json={'approval_mode': 'manual'}).raise_for_status().json()
        assert manual['maximum_iterations'] is None
        assert client.post(root, json=data).json()['approval_mode'] == 'manual'
        assert client.post(root, json={**data, 'research_preferences': '优先树模型'}).status_code == 409
        unbounded = client.patch(endpoint, json={'approval_mode': 'auto'}).raise_for_status().json()
        assert unbounded['maximum_iterations'] is None
        events = client.get(f'{root}/{created["id"]}/events').json()
        prior = [event['payload']['previous_policy'] for event in events if 'previous_policy' in event['payload']]
        assert prior == [{'approval_mode': 'auto', 'maximum_iterations': 3},
                         {'approval_mode': 'manual', 'maximum_iterations': None}]
        monkeypatch.setenv('QUANT_TRIAL_MODE', '1')
        assert client.patch(endpoint, json={'approval_mode': 'auto'}).json()['maximum_iterations'] == 5
        assert client.patch(endpoint, json={'approval_mode': 'auto', 'maximum_iterations': 6}).status_code == 422


def test_registered_runtime_requires_stage_inputs_and_rejects_undeclared_actions(tmp_path):
    store = SessionStore(tmp_path / 'sessions.sqlite3')
    runtime = ResearchRuntime(store, FactorLibrary(tmp_path / 'factors.sqlite3'))
    assert set(runtime.registry.entries) == {'stage.hypothesis', 'stage.preparation', 'stage.experiment',
                                            'stage.evaluation', 'stage.diagnostic', 'stage.report', 'stage.reflection',
                                            'stage.measurement', 'stage.iteration'}
    session_id = store.create('校验权限', 'stock')['id']
    for unknown in ('factor.construct', 'python.execute'):
        with pytest.raises(ResearchError) as rejected:
            runtime.preview(session_id, action(capability_id=unknown))
        assert rejected.value.code == 'UNSUPPORTED_CAPABILITY'
    for stage in ('preparation', 'experiment', 'evaluation', 'diagnostic', 'report', 'reflection', 'iteration'):
        with pytest.raises(ResearchError) as rejected:
            runtime.preview(session_id, action(capability_id=f'stage.{stage}', parameters={'method': 'fit_gap'} if stage == 'diagnostic' else {}))
        assert rejected.value.code == 'INCOMPATIBLE_ARTIFACT'
    snapshot = store.snapshot(session_id)
    assert snapshot['proposals'] == snapshot['nodes'] == snapshot['executions'] == []


def test_auto_approval_uses_audited_execution_after_natural_language_confirmation(monkeypatch):
    from app.modules.hypothesis.llm import LLMHypothesis
    from app.modules.hypothesis.module import MockHypothesis

    async def agent(runtime, session_id, turn, key):
        if turn['source'] == 'event':
            return AgentReply('已得到研究假设。')
        reason = None if turn['message'] == '用日频收盘价' else '使用哪种价格口径？'
        return AgentReply('准备假设', action(capability_id='stage.hypothesis', parameters={}, confirmation_reason=reason))

    monkeypatch.setattr(LLMHypothesis, 'execute', MockHypothesis.execute)
    with TestClient(app) as client:
        research_runtimes[None].agent = agent
        body = {'hypothesis': '研究近期反转', 'approval_mode': 'auto', 'deepseek_api_key': 'test-key'}
        root = '/api/research/sessions'
        assert client.post(root, json={**body, 'maximum_iterations': 0}).status_code == 422
        session = client.post(root, json={**body, 'maximum_iterations': 1}).raise_for_status().json()
        base = f'{root}/{session["id"]}'

        def snapshot():
            return client.get(base).raise_for_status().json()

        waiting = wait_until(snapshot, lambda s: bool(s['proposals']), seconds=10)
        assert waiting['proposals'][0]['review_reason'] == '使用哪种价格口径？'
        assert waiting['approvals'] == waiting['nodes'] == []
        assert '使用哪种价格口径？' in waiting['messages'][-1]['content']
        client.post(base + '/messages', json={'request_id': 'answer-price', 'message': '用日频收盘价',
                                              'deepseek_api_key': 'test-key'}).raise_for_status()
        ended = wait_until(snapshot, lambda s: bool(s['artifacts']), seconds=10)
        assert [item['status'] for item in ended['proposals']] == ['superseded', 'approved']
        approval, = ended['approvals']
        assert approval['source'] == 'auto' and approval['decision'] == 'approved'
        node, = ended['nodes']
        assert node['status'] == 'completed' and node['iteration'] == 1


@pytest.mark.asyncio
async def test_iteration_handoff_is_optional_and_passes_through_the_qlib_expression(tmp_path):
    from app.contracts.base import ExecutionContext
    from app.modules.hypothesis import HypothesisInput, MockHypothesis
    from app.research_v2.registered_stages import IterationHandoff

    context = ExecutionContext(run_id='reflection', iteration_id='iteration-1', correlation_id='test')
    original = await MockHypothesis().execute(HypothesisInput(research_request='初始想法', iteration_id='iteration-1'), context)
    factor = original.factor_specifications[0].model_copy(update={'qlib_expression': 'Ref($close,3)/$close-1'})
    store = SessionStore(tmp_path / 'sessions.sqlite3')
    runtime = ResearchRuntime(store, FactorLibrary(tmp_path / 'factors.sqlite3'))
    session_id = store.create('迭代测试', 'stock', approval_mode='auto', maximum_iterations=2)['id']
    with store.transaction(session_id) as records:
        records.put('node', {'id': 'reflection-node', 'status': 'completed'})
        records.put('artifact', {'id': 'reflection', 'type': 'StageReflection', 'market': 'stock', 'quality': 'verified',
                                 'node_id': 'reflection-node', 'node_stage': 'reflection', 'version': 1,
                                 'metadata': {'iteration': 1, 'stage_lineage': {}}, 'content': {
                                     'proposed_next_hypothesis': '使用三日反转', 'next_factor_specifications': [factor.model_dump()],
                                     'evidence_summary': '', 'hypothesis_assessment': '观察结果', 'limitations': [],
                                     'proposed_improvements': [], 'decision': 'REVIEW', 'rationale': '改用三日',
                                 }})
    handoff = runtime.preview(session_id, action(capability_id='stage.iteration', parameters={}, input_artifact_ids=['reflection']))
    payload = IterationHandoff.model_validate(handoff['preflight']['stage_input'])
    assert payload.factors[0].qlib_expression == factor.qlib_expression
    with store.transaction(session_id) as records:
        records.put('node', {'id': 'handoff-node', 'status': 'completed'})
        records.put('artifact', {'id': 'handoff', 'type': 'StageIteration', 'market': 'stock', 'quality': 'verified',
                                 'node_id': 'handoff-node', 'node_stage': 'iteration', 'version': 1,
                                 'metadata': {'iteration': 1, 'stage_lineage': {'reflection': 'reflection'}},
                                 'content': payload.model_dump(mode='json')})
    for input_id in ('reflection', 'handoff'):
        begin = action(capability_id='stage.hypothesis', parameters={}, input_artifact_ids=[input_id])
        proposal = runtime.preview(session_id, begin)
        checked = proposal['preflight']
        assert checked['iteration'] == 2
        assert checked['stage_input']['context']['factor_constraints'][0]['qlib_expression'] == factor.qlib_expression
    with store.transaction(session_id) as records:
        records.put('proposal', proposal)
        records.update_session(maximum_iterations=1)
    with pytest.raises(ResearchError) as reached:
        runtime.preview(session_id, begin)
    assert reached.value.code == 'MAX_ITERATIONS_REACHED'
    approved = runtime.approve(session_id, proposal['id'], Decision(version=proposal['version'],
                               digest=proposal['digest'], deepseek_api_key='test-key'))
    assert approved['status'] == 'queued'
    await runtime.close()


@pytest.mark.asyncio
async def test_analysis_report_uses_only_the_evaluation_numbers():
    from types import SimpleNamespace
    from app.contracts.base import ExecutionContext
    from app.research_v2.report import ReportInput, generate_report

    seen = []

    class Gateway:
        async def generate(self, request):
            seen.append(request.system_prompt)
            key = 'fabricated' if len(seen) == 1 else 'rank_ic'
            return SimpleNamespace(response={'summary': '两组信号方向不同。', 'limitations': ['单次回测'],
                                             'findings': [{'metric': key, 'interpretation': '实验组较高。'}]})

    inp = ReportInput(evaluation_id='evaluation', market='stock', test_window='2018-07-02 至 2018-08-31',
                      control={'rank_ic': -0.02}, experiment={'rank_ic': 0.01}, warnings=['示例行情'])
    output = await generate_report(Gateway(), inp, ExecutionContext(run_id='report', iteration_id='iteration-1', correlation_id='test'))
    assert len(seen) == 2 and 'rank_ic' in seen[0] and 'findings.metric' in seen[1]
    assert output.evaluation_id == 'evaluation' and output.evaluation_warnings == ['示例行情']
    finding, = output.findings
    assert (finding.metric, finding.control, finding.experiment) == ('rank_ic', -0.02, 0.01)


def test_blocked_hypothesis_publishes_the_reason_to_chat(monkeypatch):
    from app.modules.hypothesis.llm import HypothesisBlockedError, LLMHypothesis

    async def blocked(*args):
        raise HypothesisBlockedError('当前缺少逐笔委托数据，无法计算买单失衡。')

    async def select_stage(runtime, session_id, turn, key):
        draft = action(capability_id='stage.hypothesis', parameters={}) if turn['source'] == 'user' else None
        return AgentReply('正在检查假设。', draft)

    monkeypatch.setattr(LLMHypothesis, 'execute', blocked)
    with TestClient(app) as client:
        research_runtimes[None].agent = select_stage
        response = client.post('/api/research/sessions', json={'hypothesis': '研究逐笔委托买单失衡', 'approval_mode': 'manual',
                                                              'deepseek_api_key': 'test-key'})
        base = f'/api/research/sessions/{response.json()["id"]}'
        snapshot = lambda: client.get(base).json()
        pending, = wait_until(snapshot, lambda state: bool(state['proposals']), seconds=10)['proposals']
        approval = client.post(base + f'/proposals/{pending["id"]}/approve', json={
            'digest': pending['digest'], 'version': pending['version'], 'deepseek_api_key': 'test-key',
        })
        assert approval.status_code == 202
        ended = wait_until(snapshot, lambda state: bool(state['executions']) and state['executions'][0]['status'] == 'failed', seconds=10)
        assert ended['executions'][0]['error']['code'] == 'HYPOTHESIS_BLOCKED'
        assert ended['executions'][0]['stage_notice']
        entry = next(item for item in client.get('/api/research/sessions').json() if item['id'] == response.json()['id'])
        assert entry['activity_status'] == 'blocked'
        assert any('研究假设无法继续。当前缺少逐笔委托数据' in item['content'] for item in ended['messages'])
        assert not ended['artifacts']
        assert len(ended['proposals']) == 1
        with research_runtimes[None].store.transaction(response.json()['id'], write=False) as records:
            assert records.items('observation') == []
            assert len(records.items('turn')) == 1


def test_production_research_requires_configured_key(monkeypatch):
    monkeypatch.delenv('DEEPSEEK_API_KEY', raising=False)
    root = '/api/research/sessions'
    with TestClient(app) as client:
        assert client.get(root + '/model-access').json()['server_key_configured'] is False
        before = client.get(root).json()
        rejected = client.post(root, json={'title': '需要配置 API', 'deepseek_api_key': '   '})
        assert rejected.status_code == 428
        assert rejected.json()['error']['code'] == 'MISSING_MODEL_KEY'
        assert client.get(root).json() == before
        created = client.post(root, json={'title': '已配置 API', 'deepseek_api_key': 'test-key'})
        assert created.status_code == 201
        base = root + '/' + created.json()['id']
        rejected = client.post(base + '/messages', json={'request_id': 'without-key', 'message': '未授权调用'})
        assert rejected.status_code == 428
        snapshot = client.get(base).json()
        assert snapshot['messages'] == []
        assert snapshot['session']['brief'] is None
        assert snapshot['session']['active_turn'] is None
        assert 'test-key' not in json.dumps(snapshot)
        research_runtimes[None].server_key = 'server-test-key'
        assert client.get(root + '/model-access').json()['server_key_configured'] is True
        assert client.post(root, json={'title': '使用服务端配置'}).status_code == 201


@pytest.mark.asyncio
async def test_graph_step_limit_reports_planning_error(tmp_path, monkeypatch):
    monkeypatch.setattr('app.research_v2.agent.GRAPH_STEP_LIMIT', 1)
    model = RecordingModel(responses=[call('get_session_state', {})])

    async def mock(runtime, session_id, turn, key):
        return await run_agent(runtime, session_id, turn, key, model_override=model)

    store = SessionStore(tmp_path / 'sessions.sqlite3')
    runtime = ResearchRuntime(store, FactorLibrary(tmp_path / 'factors.sqlite3'), registry=default_registry(), agent=mock)
    session_id = store.create('步数限制', 'stock')['id']
    message = Message(request_id='steps-run', message='检查研究状态')
    runtime.send(session_id, message)
    await runtime.turns[message.request_id]
    snapshot = store.snapshot(session_id)
    assert snapshot['agent_error']['code'] == 'AGENT_STEP_LIMIT'
    assert snapshot['proposals'] == snapshot['nodes'] == []


@pytest.mark.asyncio
async def test_model_receives_structured_failure_and_cannot_bypass_approval(tmp_path):
    invalid = action(parameters={**FACTOR, 'expression': '$field_does_not_exist'})
    model = RecordingModel(responses=[
        call('propose_research_action', {'action': invalid.model_dump(mode='json')}),
        AIMessage(content='字段不存在，请改用已登记字段。'),
    ])

    async def mock(runtime, session_id, turn, key):
        return await run_agent(runtime, session_id, turn, key, model_override=model)

    store = SessionStore(tmp_path / 'sessions.sqlite3')
    runtime = ResearchRuntime(store, FactorLibrary(tmp_path / 'factors.sqlite3'), registry=default_registry(), agent=mock)
    session_id = store.create('数据契约', 'stock')['id']
    message = Message(request_id='invalid-field', message='检查不存在字段')
    runtime.send(session_id, message)
    await runtime.turns[message.request_id]
    seen = next(msg for msg in model.seen[-1] if isinstance(msg, ToolMessage))
    assert json.loads(seen.content)['error']['code'] == 'UNSUPPORTED_FIELD'
    snapshot = store.snapshot(session_id)
    assert not snapshot['proposals'] and not snapshot['nodes']
    assert snapshot['messages'][-1]['content'].startswith('字段不存在')


@pytest.mark.asyncio
async def test_queued_execution_restores_and_rejected_proposal_never_executes(tmp_path):
    store = SessionStore(tmp_path / 'sessions.sqlite3')
    library = FactorLibrary(tmp_path / 'factors.sqlite3')
    pending_action = action()

    async def mock(runtime, session_id, turn, key):
        return AgentReply('继续', pending_action if turn['source'] == 'user' else None)

    runtime = ResearchRuntime(store, library, registry=default_registry(), agent=mock)
    session_id = store.create('恢复', 'stock')['id']
    first = Message(request_id='first-turn', message='提出初始方案')
    runtime.send(session_id, first)
    await runtime.turns[first.request_id]
    proposal = store.snapshot(session_id)['proposals'][0]
    assert runtime.send(session_id, first)['status'] == 'completed'
    runtime.reject(session_id, proposal['id'], Decision(version=1, digest=proposal['digest']))
    assert store.snapshot(session_id)['nodes'] == []
    pending_action = action(parameters={**FACTOR, 'lookback_window': 3})
    second = Message(request_id='second-turn', message='保留公式并说明回看长度')
    runtime.send(session_id, second)
    await runtime.turns[second.request_id]
    proposal = store.snapshot(session_id)['proposals'][-1]
    # Process stopped after SQL commit and before dispatch.
    runtime._schedule = lambda *args: None
    decision = Decision(version=1, digest=proposal['digest'])
    approved = runtime.approve(session_id, proposal['id'], decision)
    assert approved['status'] == 'queued'
    recovered = ResearchRuntime(store, library, registry=default_registry(), agent=mock)
    recovered.resume()
    assert recovered.approve(session_id, proposal['id'], decision)['id'] == approved['id']
    await recovered.jobs[approved['id']]
    await asyncio.gather(*recovered.turns.values())
    artifact = store.snapshot(session_id)['artifacts'][0]
    assert artifact['content']['expression'] == FACTOR['expression']
    assert store.snapshot(session_id)['nodes'][0]['status'] == 'completed'
    other = store.create('另一项研究', 'stock')['id']
    model = RecordingModel(responses=[
        call('get_artifact', {'artifact_id': artifact['id']}),
        AIMessage(content='已检查历史公式。'),
        call('get_artifact', {'artifact_id': artifact['id']}),
        AIMessage(content='当前研究无此产物。'),
    ])

    async def inspect(runtime, selected, turn, key):
        return await run_agent(runtime, selected, turn, key, model_override=model)

    restored = ResearchRuntime(store, library, registry=default_registry(), agent=inspect)
    for selected in (session_id, other):
        lookup = Message(request_id='lookup-history', message='查看历史产物')
        restored.send(selected, lookup)
        await restored.turns[lookup.request_id]
    found = next(msg for msg in model.seen[1] if isinstance(msg, ToolMessage))
    missing = next(msg for msg in model.seen[3] if isinstance(msg, ToolMessage))
    assert json.loads(found.content)['content']['expression'] == FACTOR['expression']
    assert json.loads(missing.content)['error']['code'] == 'NOT_FOUND'


@pytest.mark.asyncio
async def test_event_stream_resumes_after_cursor_without_replaying_execution(tmp_path):
    async def mock(runtime, session_id, turn, key):
        return AgentReply('等待用户审批', action() if turn['source'] == 'user' else None)

    store = SessionStore(tmp_path / 'sessions.sqlite3')
    runtime = ResearchRuntime(store, FactorLibrary(tmp_path / 'factors.sqlite3'), registry=default_registry(), agent=mock)
    session_id = store.create('事件恢复', 'stock')['id']
    sent = Message(request_id='stream-test', message='验证回放')
    runtime.send(session_id, sent)
    await runtime.turns[sent.request_id]
    before = store.snapshot(session_id)
    proposal = before['proposals'][0]
    runtime._schedule = lambda *args: None
    decision = Decision(version=proposal['version'], digest=proposal['digest'])
    execution = runtime.approve(session_id, proposal['id'], decision)
    runtime.cancel(session_id, execution['id'])
    await asyncio.gather(*runtime.turns.values())
    after = store.snapshot(session_id)
    assert not after['artifacts'] and after['nodes'][0]['status'] == 'canceled'

    api = router_for(lambda request: runtime, lambda request: lambda: True)
    endpoint = next(route.endpoint for route in api.routes if route.path.endswith('/stream'))

    async def receive():
        return {'type': 'http.request'}

    async def replay(cursor):
        request = Request({'type': 'http', 'headers': [(b'last-event-id', str(cursor).encode())]}, receive)
        response = await endpoint(request, session_id, 0)
        stream = response.body_iterator
        assert await anext(stream) == ': connected\n\n'
        try:
            return json.loads((await anext(stream)).splitlines()[1].removeprefix('data: '))
        finally:
            await stream.aclose()

    first = await replay(before['cursor'])
    assert first['type'] == 'proposal.approved'
    second = await replay(first['sequence'])
    assert second['type'] == 'node.created'
    assert runtime.approve(session_id, proposal['id'], decision)['id'] == execution['id']
    assert len(store.snapshot(session_id)['executions']) == 1


@pytest.mark.asyncio
async def test_report_schema_retry_identifies_the_invalid_field_and_keeps_raw_values_private():
    from types import SimpleNamespace
    from app.contracts.base import ExecutionContext
    from app.research_v2.contracts import ResearchError
    from app.research_v2.report import ReportInput, generate_report

    seen = []

    class Gateway:
        async def generate(self, request):
            seen.append(request.system_prompt)
            return SimpleNamespace(response={'summary': 'x' * 501, 'limitations': ['单次回测'],
                                             'findings': [{'metric': 'ic', 'interpretation': '方向一致。'}]})

    inp = ReportInput(evaluation_id='e', market='stock', test_window='2018', control={'ic': 0.1},
                      experiment={'ic': 0.2}, warnings=[])
    with pytest.raises(ResearchError, match='summary') as exc:
        await generate_report(Gateway(), inp, ExecutionContext(run_id='r', iteration_id='i', correlation_id='c'))
    assert exc.value.code == 'REPORT_VALIDATION_FAILED'
    assert len(seen) == 2 and 'summary' in seen[1] and 'x' * 501 not in seen[1]


@pytest.mark.asyncio
async def test_existing_training_keeps_loss_diagnostics_and_requires_validation_files_for_stability():
    from app.research_v2.capabilities import Action
    from app.research_v2.diagnostics import DiagnosticOptions, diagnostic_preflight, run_diagnostic

    ref = {'uri': 'qlib://local/recorder', 'kind': 'training', 'availability': 'existing'}
    content = {key: ref for key in ('experiment_ref', 'recorder_ref', 'model_artifact', 'dataset_config_artifact',
                                    'prediction_artifact', 'label_artifact')}
    content.update(execution_status='COMPLETED', training_metadata={
        'segments': {'valid': ['2018-05-02', '2018-06-27']},
        'settings': {'valid_start': '2018-05-02', 'valid_end': '2018-06-29'},
    }, group_results=[{'group': group, 'recorder_id': group, 'best_metrics': {'train_mse': 0.1, 'valid_mse': loss}}
                      for group, loss in [('control', 0.2), ('experiment', 0.25)]])
    artifact = {'id': 'trained', 'type': 'StageExperiment', 'files': [], 'content': content,
                'metadata': {'stage_lineage': {'hypothesis': 'hypothesis'}, 'iteration': 1}}
    request = Action({}, [artifact], [], None)
    options = DiagnosticOptions(method='fit_gap')
    diagnostic_preflight(request, options)
    result = await run_diagnostic(request, options)
    gaps = {m.group: m.value for m in result.content.metrics if m.name == '验证损失 − 训练损失'}
    assert gaps == pytest.approx({'control': 0.1, 'experiment': 0.15})
    assert result.evidence['experiment_id'] == 'trained'
    with pytest.raises(ResearchError, match='未保存可核验的验证预测'):
        diagnostic_preflight(request, DiagnosticOptions(method='validation_stability'))
    request.artifacts.append({'id': 'other-evaluation', 'type': 'StageEvaluation',
                              'metadata': {'stage_lineage': {'experiment': 'different-training'}}})
    with pytest.raises(ResearchError, match='不同研究分支'):
        diagnostic_preflight(request, options)
