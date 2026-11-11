import pytest
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage

from app.agent.runtime import build_agent
from app.services.factor_library import FactorLibrary
from app.agent.runtime import SKILL_ROOT
from deepagents.backends.filesystem import FilesystemBackend


class FakeModel(FakeMessagesListChatModel):
    def bind_tools(self, tools, **kwargs):
        return self


class Research:
    def __init__(self):
        self.runs = {}
        self.compute_queue = None
        self.started = []

    async def start(self, request, maximum_iterations, **kwargs):
        self.started.append((request, kwargs['asset_type']))
        state = {'run_id': 'research-1', 'run_status': 'CREATED'}
        self.runs[state['run_id']] = state
        return state

    def require(self, run_id):
        return self.runs[run_id]

    def stop_training(self, run_id):
        self.stopped = run_id


@pytest.mark.asyncio
async def test_deep_agent_calls_research_tool_for_explicit_request():
    model = FakeModel(responses=[
        AIMessage(content='', tool_calls=[{'name': 'create_research',
                                           'args': {'research_request': '动量因子', 'asset_type': 'stock'},
                                           'id': 'call-1', 'type': 'tool_call'}]),
        AIMessage(content='研究已创建。'),
    ])
    research = Research()
    agent = build_agent(research, object(), 'fake', None, '帮我研究一下动量因子', model_override=model)
    result = await agent.ainvoke({'messages': [{'role': 'user', 'content': '帮我研究一下动量因子'}]})
    assert research.started == [('动量因子', 'stock')]
    assert result['messages'][-1].content == '研究已创建。'


@pytest.mark.asyncio
async def test_explanation_does_not_authorize_research_creation():
    model = FakeModel(responses=[
        AIMessage(content='', tool_calls=[{'name': 'create_research',
                                           'args': {'research_request': '动量因子', 'asset_type': 'stock'},
                                           'id': 'call-1', 'type': 'tool_call'}]),
        AIMessage(content='只能讨论，未创建研究。'),
    ])
    research = Research()
    agent = build_agent(research, object(), 'fake', None, '解释一下动量因子', model_override=model)
    result = await agent.ainvoke({'messages': [{'role': 'user', 'content': '解释一下动量因子'}]})
    assert research.started == []
    assert any(getattr(item, 'status', None) == 'error' for item in result['messages']
               if getattr(item, 'type', '') == 'tool')


@pytest.mark.asyncio
async def test_repeated_create_tool_call_only_creates_one_run():
    calls = [{'name': 'create_research',
              'args': {'research_request': '动量因子', 'asset_type': 'stock'},
              'id': f'call-{index}', 'type': 'tool_call'} for index in (1, 2)]
    model = FakeModel(responses=[AIMessage(content='', tool_calls=calls), AIMessage(content='已创建。')])
    research = Research()
    agent = build_agent(research, object(), 'fake', None, '帮我研究一下动量因子', model_override=model)
    await agent.ainvoke({'messages': [{'role': 'user', 'content': '帮我研究一下动量因子'}]})
    assert research.started == [('动量因子', 'stock')]


@pytest.mark.asyncio
async def test_manual_factor_chat_tool_uses_existing_validation_and_account_library(tmp_path):
    library = FactorLibrary(tmp_path / 'account' / 'factors.sqlite3')
    args = {'asset_type': 'stock', 'name': 'momentum5', 'expression': 'Ref($close, 5)/$close',
            'required_fields': ['$close'], 'description': '五日价格比较',
            'hypothesis': '短期价格动量有预测能力', 'lookback_window': 5,
            'expected_direction': 'positive'}
    model = FakeModel(responses=[AIMessage(content='', tool_calls=[{
        'name': 'add_manual_factor', 'args': args, 'id': 'factor-call', 'type': 'tool_call'}]),
        AIMessage(content='因子已添加。')])
    agent = build_agent(Research(), library, 'fake', None, '把 momentum5 添加因子库', model_override=model)
    await agent.ainvoke({'messages': [{'role': 'user', 'content': '把 momentum5 添加因子库'}]})
    records = [item for item in library.list('stock') if item['name'] == 'momentum5']
    assert len(records) == 1
    assert records[0]['expression'] == args['expression']
    assert not any(item['name'] == 'momentum5' for item in FactorLibrary(tmp_path / 'other' / 'factors.sqlite3').list('stock'))


@pytest.mark.asyncio
async def test_question_about_stopped_training_cannot_invoke_stop_tool():
    research = Research()
    research.runs['research-1'] = {'run_id': 'research-1'}
    model = FakeModel(responses=[AIMessage(content='', tool_calls=[{
        'name': 'stop_training', 'args': {'run_id': 'research-1'},
        'id': 'stop-call', 'type': 'tool_call'}]), AIMessage(content='查询了状态。')])
    agent = build_agent(research, object(), 'fake', 'research-1',
                        '为什么训练停止了？', model_override=model)
    await agent.ainvoke({'messages': [{'role': 'user', 'content': '为什么训练停止了？'}]})
    assert not hasattr(research, 'stopped')


@pytest.mark.asyncio
async def test_deep_agent_exposes_only_read_only_skill_files_and_business_tools():
    class InspectModel(FakeModel):
        bound_names: set[str] | None = None

        def _get_ls_params(self, stop=None, **kwargs):
            return {'ls_provider': 'anthropic', 'ls_model_name': 'deepseek-flash'}

        def bind_tools(self, tools, **kwargs):
            self.bound_names = {getattr(item, 'name', item.get('name') if isinstance(item, dict) else '')
                                for item in tools}
            return self

    model = InspectModel(responses=[AIMessage(content='只读查询。')])
    agent = build_agent(Research(), object(), 'fake', None, '解释因子', model_override=model)
    await agent.ainvoke({'messages': [{'role': 'user', 'content': '解释因子'}]})
    assert 'research_status' in model.bound_names
    assert {'write_file', 'edit_file', 'execute', 'task', 'delete'}.isdisjoint(model.bound_names), model.bound_names


def test_skill_file_backend_rejects_paths_outside_curated_skills():
    backend = FilesystemBackend(root_dir=str(SKILL_ROOT), virtual_mode=True)
    assert backend.read('/research-navigation/SKILL.md')
    with pytest.raises(ValueError, match='traversal'):
        backend.read('/../.env')


@pytest.mark.asyncio
async def test_factor_history_tool_returns_stored_expression_and_metric():
    class HistoryResearch(Research):
        def history(self):
            return [{'id':'research-1','createdAt':'2026-01-01'}]

        async def state(self, run_id):
            return {'iteration_number':1,'iteration_history':[], 'module_details':{
                'hypothesis':{'output':{'factor_specifications':[
                    {'factor_name':'momentum5','qlib_expression':'Ref($close, 5)/$close'}]}},
                'experiment':{'output':{'metric':'RankIC','value':0.031}},
                'evaluation':{'output':{'risk_adjusted_return':0.42}}}}

    model = FakeModel(responses=[AIMessage(content='', tool_calls=[{
        'name':'factor_history','args':{'name':'momentum5'},'id':'history-call','type':'tool_call'}]),
        AIMessage(content='查到了历史数据。')])
    agent = build_agent(HistoryResearch(), object(), 'fake', None,
                        '我之前的 momentum5 因子表现怎么样？', model_override=model)
    result = await agent.ainvoke({'messages':[{'role':'user','content':'我之前的 momentum5 因子表现怎么样？'}]})
    evidence = [message.content for message in result['messages'] if getattr(message,'type','') == 'tool']
    assert any('Ref($close, 5)/$close' in item and '0.031' in item for item in evidence)


@pytest.mark.asyncio
async def test_diagnostics_tool_reports_actual_failed_stage_and_error():
    class Events:
        def replay(self, run_id): return []

    class FailedResearch(Research):
        events = Events()

        async def state(self, run_id):
            return {'run_id':run_id,'run_status':'FAILED','current_stage':'preparation',
                    'error':'数据覆盖不足：缺少 2018 年行情'}

    research = FailedResearch()
    research.runs['research-1'] = {'run_id':'research-1'}
    model = FakeModel(responses=[AIMessage(content='', tool_calls=[{
        'name':'research_diagnostics','args':{'run_id':'research-1'},
        'id':'diagnostics-call','type':'tool_call'}]), AIMessage(content='数据范围不足。')])
    agent = build_agent(research, object(), 'fake', 'research-1',
                        '为什么这一阶段失败？', model_override=model)
    result = await agent.ainvoke({'messages':[{'role':'user','content':'为什么这一阶段失败？'}]})
    evidence = [message.content for message in result['messages'] if getattr(message,'type','') == 'tool']
    assert any('preparation' in item and '缺少 2018 年行情' in item for item in evidence)
