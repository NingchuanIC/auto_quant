import json
import pytest
import httpx
from app.contracts.base import ExecutionContext
from app.contracts.research import HypothesisInput
from app.core.events import InMemoryEventBus
from app.llm.gateway import LLMGateway
from app.llm.providers.deepseek import DeepSeekError, DeepSeekProvider
from app.modules.hypothesis.llm import LLMHypothesis

EXAMPLE = {
    "hypothesis_description": "动量可能预测未来收益",
    "detailed_explanation": "假设价格趋势可能持续，效果需要检验。",
    "data_requirements": [{"name": "$close", "description": "收盘价", "frequency": "日", "source": "待确认"}],
    "formulas": [{"factor_id": "momentum10", "expression": r"M_t = \frac{P_t}{P_{t-10}} - 1", "variables": {"P_t": "当日收盘价", "P_{t-10}": "10 日前收盘价"}, "explanation": "比较当前与历史价格"}],
    "factor_specifications": [{"factor_id":"momentum10", "factor_name":"Momentum10", "description":"动量因子", "hypothesis":"趋势延续", "expression_type":"conceptual", "qlib_expression":None, "required_fields":["$close"], "lookback_window":10, "frequency":"day", "expected_direction":"待验证", "implementation_type":"CUSTOM_PYTHON"}], "required_variables": ["$close"], "expected_effect": "待验证", "assumptions": ["交易时间待确认"], "rationale": "趋势延续假设"
}

@pytest.mark.asyncio
async def test_connectivity_diagnostic_does_not_send_credentials_or_expose_error(monkeypatch):
    import app.main as main
    seen = {}
    class ProbeClient:
        def __init__(self, **kwargs): seen['options'] = kwargs
        async def __aenter__(self): return self
        async def __aexit__(self, *args): pass
        async def post(self, url, **kwargs):
            seen.update(url=url, arguments=kwargs)
            raise httpx.ConnectError('sensitive network detail')
    monkeypatch.setattr(main.httpx, 'AsyncClient', ProbeClient)
    result = await main.deepseek_connectivity()
    assert seen['url'] == 'https://api.deepseek.com/chat/completions'
    assert seen['arguments'] == {'json': {}}
    assert result == {'http_status': None, 'reachable': False, 'error_type': 'ConnectError'}

@pytest.mark.asyncio
async def test_real_provider_structure_and_secret_redaction():
    async def handler(request):
        assert request.url == 'https://api.deepseek.com/chat/completions'
        assert request.headers['Authorization'] == 'Bearer secret-test-key'
        body = json.loads(request.content)
        assert body['response_format'] == {'type': 'json_object'}
        assert body['thinking'] == {'type': 'enabled'} and body['reasoning_effort'] == 'high'
        assert body['max_tokens'] == 60000 and 'temperature' not in body
        assert request.extensions['timeout']['read'] == 360
        assert '研究动量' in body['messages'][1]['content']
        return httpx.Response(200, json={'model':'deepseek-flash','choices':[{'finish_reason':'stop','message':{'content':json.dumps(EXAMPLE, ensure_ascii=False), 'reasoning_content': 'internal-thinking-test'}}], 'usage':{'prompt_tokens':10,'completion_tokens':20}})
    bus = InMemoryEventBus()
    module = LLMHypothesis(LLMGateway(DeepSeekProvider('secret-test-key', httpx.MockTransport(handler)), bus))
    output = await module.execute(HypothesisInput(research_request='研究动量', iteration_id='i'), ExecutionContext(run_id='r', iteration_id='i', correlation_id='c'))
    assert output.source == 'DEEPSEEK' and output.formulas[0].variables and output.data_requirements[0].name == '$close'
    assert output.factor_specifications[0].qlib_expression == '$close / Ref($close, 10) - 1'
    assert output.factor_specifications[0].implementation_type == 'QLIB_EXPRESSION'
    assert [event.event_type for event in bus.replay('r')] == ['LLM_REQUEST_STARTED','LLM_REQUEST_COMPLETED']
    assert bus.replay('r')[-1].payload['output_tokens'] == 20
    assert 'secret-test-key' not in str([e.model_dump() for e in bus.replay('r')])
    assert 'internal-thinking-test' not in str(output.model_dump())
    assert 'internal-thinking-test' not in str([e.model_dump() for e in bus.replay('r')])

@pytest.mark.asyncio
@pytest.mark.parametrize('status', [401, 402, 429, 500])
async def test_provider_errors_do_not_leak_secrets(status):
    async def handler(request): return httpx.Response(status, text='secret-test-key')
    from app.llm.gateway import LLMRequest
    bus = InMemoryEventBus()
    gateway = LLMGateway(DeepSeekProvider('secret-test-key', httpx.MockTransport(handler)), bus)
    with pytest.raises(DeepSeekError) as exc:
        await gateway.generate(LLMRequest(request_id='c', run_id='r', module_name='hypothesis', model='deepseek-flash'))
    assert 'secret-test-key' not in str(exc.value)
    assert bus.replay('r')[-1].event_type == 'LLM_REQUEST_FAILED'

@pytest.mark.asyncio
async def test_rejects_invalid_structured_output():
    async def handler(request): return httpx.Response(200, json={'choices':[{'finish_reason':'stop','message':{'content':'{"formulas": []}'}}]})
    module = LLMHypothesis(LLMGateway(DeepSeekProvider('key', httpx.MockTransport(handler)), InMemoryEventBus()))
    with pytest.raises(DeepSeekError, match='格式'):
        await module.execute(HypothesisInput(research_request='研究', iteration_id='i'), ExecutionContext(run_id='r', iteration_id='i', correlation_id='c'))

@pytest.mark.asyncio
async def test_rejects_formula_linked_to_wrong_factor():
    bad = {**EXAMPLE, 'formulas': [{**EXAMPLE['formulas'][0], 'factor_id': 'other'}]}
    async def handler(request): return httpx.Response(200, json={'choices':[{'finish_reason':'stop','message':{'content':json.dumps(bad)}}]})
    module = LLMHypothesis(LLMGateway(DeepSeekProvider('key', httpx.MockTransport(handler)), InMemoryEventBus()))
    with pytest.raises(DeepSeekError, match='格式'):
        await module.execute(HypothesisInput(research_request='研究', iteration_id='i'), ExecutionContext(run_id='r', iteration_id='i', correlation_id='c'))

@pytest.mark.asyncio
@pytest.mark.parametrize(('reason', 'message'), [('length', '长度上限'), ('content_filter', '内容限制'), ('insufficient_system_resource', '资源不足'), ('aborted', '中止')])
async def test_finish_reasons_are_explained(reason, message):
    async def handler(request): return httpx.Response(200, json={'choices':[{'finish_reason':reason,'message':{'content':''}}]})
    from app.llm.gateway import LLMRequest
    provider = DeepSeekProvider('key', httpx.MockTransport(handler))
    with pytest.raises(DeepSeekError, match=message):
        await provider.generate(LLMRequest(request_id='c', run_id='r', module_name='hypothesis', model='deepseek-flash'))

@pytest.mark.asyncio
async def test_workflow_uses_real_module_without_checkpointing_key(monkeypatch):
    from app.services.research import ResearchService
    from app.llm.gateway import LLMResponse
    import asyncio
    class StubProvider:
        def __init__(self, key): assert key == 'secret-test-key'
        async def generate(self, request): return LLMResponse(request_id=request.request_id, model='deepseek-flash', response=EXAMPLE, mock=False)
    monkeypatch.setattr('app.services.research.DeepSeekProvider', StubProvider)
    service = ResearchService(delay=0)
    run = await service.start('研究动量', 1, api_key='secret-test-key', approval_mode='auto')
    for _ in range(300):
        state = await service.state(run['run_id'])
        if state['run_status'] in ('COMPLETED', 'FAILED'): break
        await asyncio.sleep(.01)
    assert state['run_status'] == 'COMPLETED'
    assert state['module_details']['hypothesis']['metadata']['mode'] == 'DEEPSEEK'
    assert state['module_details']['experiment']['metadata']['mode'] == 'MOCK'
    assert 'secret-test-key' not in json.dumps(state, ensure_ascii=False)
    assert 'secret-test-key' not in str([event.model_dump() for event in service.events.replay(run['run_id'])])
    await asyncio.gather(*list(service.tasks))
    assert run['run_id'] not in service.keys

@pytest.mark.asyncio
@pytest.mark.parametrize(('system', 'user', 'expected_system'), [
    ('只返回 original_factor_id 与 rationale。', '{"factors": []}',
     '只返回 original_factor_id 与 rationale。\n请返回 JSON 对象。'),
    ('请以 JSON 返回结果。', '{"factors": []}', '请以 JSON 返回结果。'),
    ('按要求返回字段。', 'output json', '按要求返回字段。'),
])
async def test_json_mode_adds_format_instruction_only_when_missing(system, user, expected_system):
    from app.llm.gateway import LLMRequest

    async def handler(request):
        body = json.loads(request.content)
        assert body['response_format'] == {'type': 'json_object'}
        assert body['messages'] == [{'role': 'system', 'content': expected_system},
                                    {'role': 'user', 'content': user}]
        return httpx.Response(200, json={'choices': [{'finish_reason': 'stop', 'message': {'content': '{}'}}]})

    provider = DeepSeekProvider('key', httpx.MockTransport(handler))
    result = await provider.generate(LLMRequest(request_id='c', run_id='r', module_name='reflection',
                                                system_prompt=system, user_prompt=user))
    assert result.response == {}


@pytest.mark.asyncio
async def test_provider_retries_invalid_json_without_exposing_response():
    from app.llm.gateway import LLMRequest
    calls = 0
    async def handler(request):
        nonlocal calls
        calls += 1
        content = '{bad json' if calls == 1 else '{"ok": true}'
        return httpx.Response(200, json={'choices':[{'finish_reason':'stop','message':{'content':content}}]})
    response = await DeepSeekProvider('key', httpx.MockTransport(handler)).generate(LLMRequest(request_id='c', run_id='r', module_name='reflection'))
    assert calls == 2 and response.response == {'ok': True}


@pytest.mark.asyncio
@pytest.mark.parametrize(('transport_error', 'status'), [
    (httpx.RemoteProtocolError, 503),
    (httpx.ConnectTimeout, 429),
    (httpx.ReadTimeout, 500),
])
async def test_provider_retries_transient_network_and_server_errors(transport_error, status):
    from app.llm.gateway import LLMRequest
    calls = 0

    async def handler(request):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise transport_error('temporary transport failure')
        if calls == 2:
            return httpx.Response(status, text='upstream unavailable')
        return httpx.Response(200, json={'choices': [{'finish_reason': 'stop', 'message': {'content': '```json\n{"ok": true}\n```'}}]})

    response = await DeepSeekProvider('key', httpx.MockTransport(handler)).generate(
        LLMRequest(request_id='c', run_id='r', module_name='reflection'))
    assert calls == 3 and response.response == {'ok': True}


@pytest.mark.asyncio
@pytest.mark.parametrize(('finish_reason', 'hint'), [('stop', '非空 JSON'), ('length', '输出超出限制')])
async def test_provider_rephrases_one_empty_or_truncated_response(finish_reason, hint):
    from app.llm.gateway import LLMRequest

    prompts = []

    async def handler(request):
        prompts.append(json.loads(request.content)['messages'][0]['content'])
        reason, content = (finish_reason, '') if len(prompts) == 1 else ('stop', '{"ok": true}')
        return httpx.Response(200, json={'choices': [{'finish_reason': reason, 'message': {'content': content}}]})

    response = await DeepSeekProvider('key', httpx.MockTransport(handler)).generate(
        LLMRequest(request_id='c', run_id='r', module_name='reflection'))
    assert response.response == {'ok': True}
    assert len(prompts) == 2 and hint not in prompts[0] and hint in prompts[1]


@pytest.mark.asyncio
async def test_later_hypothesis_retries_unregistered_fields():
    from app.llm.gateway import LLMRequest
    calls = 0
    async def handler(request):
        nonlocal calls
        calls += 1
        name = '$not_registered' if calls == 1 else '$close'
        factor = {**EXAMPLE['factor_specifications'][0], 'required_fields':[name], 'qlib_expression':name, 'expression_type':'qlib', 'implementation_type':'QLIB_EXPRESSION'}
        return httpx.Response(200, json={'choices':[{'finish_reason':'stop','message':{'content':json.dumps({**EXAMPLE, 'factor_specifications':[factor]})}}]})
    module = LLMHypothesis(LLMGateway(DeepSeekProvider('key', httpx.MockTransport(handler)), InMemoryEventBus()))
    out = await module.execute(HypothesisInput(research_request='研究动量', context={'require_executable_factors':True}, iteration_id='iteration-2'), ExecutionContext(run_id='r', iteration_id='iteration-2', correlation_id='c'))
    assert calls == 2 and out.factor_specifications[0].qlib_expression == '$close'


@pytest.mark.asyncio
async def test_next_hypothesis_keeps_only_proposed_factor_and_fields():
    async def handler(request):
        raise AssertionError('已确认的下一轮因子不应再次调用模型重写')
    module = LLMHypothesis(LLMGateway(DeepSeekProvider('key', httpx.MockTransport(handler)), InMemoryEventBus()))
    constraint = {**EXAMPLE['factor_specifications'][0], 'required_fields':['$close'],
                  'qlib_expression':'$close / Ref($close, 12) - 1', 'expression_type':'qlib', 'implementation_type':'QLIB_EXPRESSION'}
    inp = HypothesisInput(research_request='延长动量窗口', context={'factor_constraints':[constraint]}, iteration_id='iteration-2')
    out = await module.execute(inp, ExecutionContext(run_id='r', iteration_id='iteration-2', correlation_id='c'))
    assert out.factor_specifications[0].qlib_expression == constraint['qlib_expression']
    assert out.formulas[0].expression == 'Qlib: ' + constraint['qlib_expression']
    assert out.formulas[0].factor_id == constraint['factor_id']
    assert out.required_variables == ['$close'] and out.experiment_settings == {}
    constraint['required_fields'] = ['$volume']
    with pytest.raises(DeepSeekError, match='字段'):
        await module.execute(inp, ExecutionContext(run_id='r', iteration_id='iteration-2', correlation_id='c'))


@pytest.mark.asyncio
async def test_future_hypothesis_uses_only_future_catalog():
    import copy
    content = copy.deepcopy(EXAMPLE)
    factor = content['factor_specifications'][0]
    factor.update(required_fields=['$oi'], qlib_expression='$oi / Ref($oi, 10) - 1', expression_type='qlib', implementation_type='QLIB_EXPRESSION')
    calls = 0
    async def handler(request):
        nonlocal calls
        calls += 1
        body = json.loads(request.content)
        if calls == 1: assert '$oi' in body['messages'][0]['content']
        return httpx.Response(200, json={'choices':[{'finish_reason':'stop','message':{'content':json.dumps(content)}}]})
    module = LLMHypothesis(LLMGateway(DeepSeekProvider('key', httpx.MockTransport(handler)), InMemoryEventBus()))
    context = ExecutionContext(run_id='r', iteration_id='i', correlation_id='c')
    result = await module.execute(HypothesisInput(research_request='持仓量', context={'asset_type':'future'}, iteration_id='i'), context)
    assert result.factor_specifications[0].required_fields == ['$oi']
    with pytest.raises(DeepSeekError):
        await module.execute(HypothesisInput(research_request='持仓量', context={'asset_type':'stock'}, iteration_id='i'), context)

def test_expression_does_not_fallback_when_registry_empty(monkeypatch):
    from app.integrations.qlib.expressions import UnsafeExpression, validate_expression
    monkeypatch.setattr('app.integrations.qlib.expressions.available_fields', lambda asset_type='stock': set())
    with pytest.raises(UnsafeExpression): validate_expression('$close')

@pytest.mark.asyncio
async def test_hypothesis_and_settings_use_separate_requests():
    requests = []
    async def handler(request):
        body = json.loads(request.content)
        messages = body['messages']
        requests.append(messages)
        if '实验设置解析助手' in messages[0]['content']:
            answer = {'experiment_settings': {'model': 'XGBoost', 'market': 'csi500'}, 'model_interpretation': '指定模型', 'data_interpretation': '指定股票池', 'unsupported_requirements': []}
        else:
            answer = {**EXAMPLE, 'experiment_settings': {'market': 'all'}}
        return httpx.Response(200, json={'choices':[{'finish_reason':'stop','message':{'content':json.dumps(answer, ensure_ascii=False)}}]})
    module = LLMHypothesis(LLMGateway(DeepSeekProvider('key', httpx.MockTransport(handler)), InMemoryEventBus()))
    inp = HypothesisInput(research_request='研究动量', experiment_settings_request='使用XGBoost及中证500', iteration_id='i')
    out = await module.execute(inp, ExecutionContext(run_id='r', iteration_id='i', correlation_id='c'))
    assert len(requests) == 2
    assert '使用XGBoost及中证500' not in requests[0][1]['content']
    assert '研究动量' not in requests[1][1]['content']
    assert out.experiment_settings == {'model': 'XGBoost', 'market': 'csi500'}

@pytest.mark.asyncio
async def test_empty_settings_skip_separate_request():
    calls = 0
    async def handler(request):
        nonlocal calls
        calls += 1
        return httpx.Response(200, json={'choices':[{'finish_reason':'stop','message':{'content':json.dumps(EXAMPLE)}}]})
    module = LLMHypothesis(LLMGateway(DeepSeekProvider('key', httpx.MockTransport(handler)), InMemoryEventBus()))
    out = await module.execute(HypothesisInput(research_request='研究动量', iteration_id='i'), ExecutionContext(run_id='r', iteration_id='i', correlation_id='c'))
    assert calls == 1 and out.experiment_settings == {}
    assert 'measurement_request' not in out.model_dump(mode='json')


@pytest.mark.asyncio
async def test_hypothesis_reports_a_blocking_feature_by_name():
    from app.modules.hypothesis.llm import HypothesisBlockedError

    async def handler(request):
        content = {'blocked': {'reason': 'unsupported_feature', 'detail': '当前缺少逐笔委托数据，无法计算买单失衡。'}}
        return httpx.Response(200, json={'choices': [{'finish_reason': 'stop', 'message': {'content': json.dumps(content)}}]})

    module = LLMHypothesis(LLMGateway(DeepSeekProvider('key', httpx.MockTransport(handler)), InMemoryEventBus()))
    inp = HypothesisInput(research_request='计算逐笔委托的买单失衡', iteration_id='i')
    with pytest.raises(HypothesisBlockedError, match='逐笔委托数据'):
        await module.execute(inp, ExecutionContext(run_id='r', iteration_id='i', correlation_id='c'))

@pytest.mark.asyncio
async def test_unsupported_experiment_settings_are_reported():
    from app.modules.hypothesis.settings_llm import parse_experiment_settings
    from app.llm.gateway import LLMResponse
    class Provider:
        async def generate(self, request):
            return LLMResponse(request_id=request.request_id, model='test', response={'experiment_settings': {}, 'unsupported_requirements': ['十日收益标签']})
    with pytest.raises(DeepSeekError, match='十日收益'):
        await parse_experiment_settings(LLMGateway(Provider(), InMemoryEventBus()), '使用十日收益标签', ExecutionContext(run_id='r', iteration_id='i', correlation_id='c'))


@pytest.mark.asyncio
async def test_settings_parser_rechecks_an_asset_type_mistaken_for_an_unsupported_pool():
    from app.llm.gateway import LLMResponse
    from app.modules.hypothesis.settings_llm import parse_experiment_settings

    class Provider:
        async def generate(self, request):
            assert 'market 记录用户指定的具体标的池' in request.system_prompt
            settings = {'market': 'test250', 'instrument_limit': 80}
            unsupported = [] if '核对每项' in request.system_prompt else ['market=stock']
            return LLMResponse(request_id=request.request_id, model='test', response={
                'experiment_settings': settings, 'unsupported_requirements': unsupported,
            })

    context = ExecutionContext(run_id='r', iteration_id='i', correlation_id='c')
    result = await parse_experiment_settings(LLMGateway(Provider(), InMemoryEventBus()), 'A 股 test250，80 只股票', context)
    assert result['experiment_settings'] == {'market': 'test250', 'instrument_limit': 80}


@pytest.mark.parametrize(('text', 'weekly'), [
    ('过去 10 个交易日涨幅排名前 20% 的股票，未来 5 个交易日的平均收益是否高于其余股票？', True),
    ('当日成交量超过此前 20 个交易日均量两倍的股票，未来 5 个交易日的平均收益是否高于其余股票？', True),
    ('按过去 20 个交易日的日收益率标准差分组，波动最低的五分之一股票，在未来 5 个交易日出现亏损时，平均跌幅是否小于其余股票？', True),
    ('按过去 5 个交易日的波动分组，未来 1 个交易日出现亏损时，平均跌幅是否更小？', False),
    ('不要比较未来 5 个交易日的平均收益，改为一天。', False),
])
def test_homepage_templates_keep_the_forward_horizon_separate_from_the_lookback(text, weekly):
    from app.modules.hypothesis.llm import requests_weekly_return
    assert requests_weekly_return(text) is weekly


@pytest.mark.asyncio
@pytest.mark.parametrize('can_compute', [True, False])
async def test_cross_section_grouping_rechecks_signal_and_preserves_genuine_blockers(can_compute):
    from copy import deepcopy
    from types import SimpleNamespace
    from app.modules.hypothesis.llm import HypothesisBlockedError

    question = '过去 10 个交易日涨幅排名前 20% 的股票，未来 5 个交易日的平均收益是否高于其余股票？'
    blocked = {'blocked': {'reason': 'unsupported_operator', 'detail': '横截面排名无法作为单标的表达式计算'}}
    seen = []

    class Gateway:
        async def generate(self, request):
            seen.append(request.system_prompt)
            if len(seen) == 1 or not can_compute:
                return SimpleNamespace(response=blocked)
            answer = deepcopy(EXAMPLE)
            answer['factor_specifications'][0].update(
                expression_type='qlib', implementation_type='QLIB_EXPRESSION', qlib_expression='$close/Ref($close,10)-1')
            answer['label_horizon_days'] = 5
            return SimpleNamespace(response=answer)

    inp = HypothesisInput(research_request=question, iteration_id='i')
    operation = LLMHypothesis(Gateway()).execute(inp, ExecutionContext(run_id='r', iteration_id='i', correlation_id='c'))
    if can_compute:
        result = await operation
        assert result.factor_specifications[0].qlib_expression == '$close/Ref($close,10)-1'
        assert result.experiment_settings['label_horizon_days'] == 5
    else:
        with pytest.raises(HypothesisBlockedError, match='横截面排名'):
            await operation
    assert len(seen) == 2 and '分别核对' in seen[1]


@pytest.mark.asyncio
async def test_weekly_momentum_recovery_uses_original_question_and_correct_target():
    from copy import deepcopy
    from types import SimpleNamespace
    from app.integrations.qlib.labels import label_description

    question = '过去 10 个交易日涨幅靠前的股票，接下来一周的收益是否更高？'
    rewritten = '使用 Ref($close,10)/$close - 1'
    seen = []

    class Gateway:
        async def generate(self, request):
            body = json.loads(request.user_prompt)
            assert body['research_request'] == question
            assert body['proposed_interpretation'] == rewritten
            seen.append(request.system_prompt)
            answer = deepcopy(EXAMPLE)
            factor = answer['factor_specifications'][0]
            factor.update(expression_type='qlib', implementation_type='QLIB_EXPRESSION',
                          qlib_expression='Ref($close,10)/$close - 1' if len(seen) == 1 else '$close/Ref($close,10)-1')
            horizon = 1 if len(seen) <= 2 else 5
            answer['label_horizon_days'] = horizon
            answer['data_requirements'].append(dict(name='未来收益标签', description=label_description(horizon),
                                                    frequency='日', source='收盘价'))
            return SimpleNamespace(response=answer)

    inp = HypothesisInput(research_request=rewritten, context={'user_input': {'original_question': question}},
                          iteration_id='i')
    out = await LLMHypothesis(Gateway()).execute(inp, ExecutionContext(run_id='r', iteration_id='i', correlation_id='c'))
    assert len(seen) == 3 and '分子分母颠倒' in seen[1] and '五个交易日' in seen[2]
    assert out.experiment_settings['label_horizon_days'] == 5
    assert out.factor_specifications[0].qlib_expression == '$close/Ref($close,10)-1'
    assert out.data_requirements[-1].description == label_description(5)


@pytest.mark.asyncio
@pytest.mark.parametrize(('market', 'has_fields', 'reason'), [
    ('stock', False, 'unsupported_feature'), ('future', True, 'unsupported_label'),
])
async def test_weekly_momentum_reports_market_blocker_before_model(monkeypatch, market, has_fields, reason):
    from app.modules.hypothesis.llm import HypothesisBlockedError
    monkeypatch.setattr('app.modules.hypothesis.llm.available_fields', lambda market: {'$close'} if has_fields else set())
    inp = HypothesisInput(research_request='接下来一周的收益是否更高？', context={'asset_type': market}, iteration_id='i')
    with pytest.raises(HypothesisBlockedError) as exc:
        await LLMHypothesis(None).execute(inp, ExecutionContext(run_id='r', iteration_id='i', correlation_id='c'))
    assert exc.value.reason == reason
