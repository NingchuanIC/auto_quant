import json
import os
from types import SimpleNamespace

import httpx
import httpx2
import openai
import pytest
from langchain_core.messages import HumanMessage

from app.llm.chat_model import build_chat_model
from app.llm.gateway import LLMRequest
from app.llm.providers.deepseek import ChatCompletionProvider
from app.llm.settings import use_direct_deepseek
from benchmarks.factor_research_v2 import runner
from benchmarks.factor_research_v2.model import DEFAULT_MODEL, BenchmarkModel
from benchmarks.factor_research_v2.rd_chat import rd_chat_transport


OPENAI = BenchmarkModel('openai', 'gpt-5.4-mini', 'xhigh')
GPT_6 = [BenchmarkModel('openai', model, 'high') for model in ('gpt-6.2-sol', 'gpt-6-luna')]
LUNA_HIGH_OUTPUT = BenchmarkModel('openai', 'gpt-6-luna', 'high', 32768)
DEEPSEEK = BenchmarkModel('deepseek', 'deepseek-v4-pro', 'max')


def test_credential_is_selected_by_provider_and_excluded_from_worker_environment(monkeypatch):
    monkeypatch.setenv('OPENAI_API_KEY', 'placeholder-openai')
    monkeypatch.setenv('DEEPSEEK_API_KEY', 'placeholder-deepseek')
    assert runner.credential(OPENAI) == 'placeholder-openai'
    assert os.environ['DEEPSEEK_API_KEY'] == 'placeholder-deepseek'
    env = runner.clean_environment(43, OPENAI)
    assert not {'OPENAI_API_KEY', 'DEEPSEEK_API_KEY'}.intersection(env)
    assert env['QUANT_OPENAI_MAX_TOKENS'] == '8192' and env['PYTHONHASHSEED'] == '43'
    assert runner.credential(DEFAULT_MODEL) == 'placeholder-deepseek'


@pytest.mark.asyncio
async def test_direct_deepseek_bypasses_the_proxy_for_both_research_clients(monkeypatch):
    monkeypatch.setenv('HTTPS_PROXY', 'http://localhost:65535')
    monkeypatch.setenv('NO_PROXY', 'localhost')
    use_direct_deepseek()
    use_direct_deepseek()
    assert os.environ['NO_PROXY'] == 'localhost,api.deepseek.com'
    for sdk in (httpx, httpx2):
        async with sdk.AsyncClient() as client:
            official = sdk.URL('https://api.deepseek.com')
            unrelated = sdk.URL('https://example.com')
            assert client._transport_for_url(official) is client._transport
            assert client._transport_for_url(unrelated) is not client._transport


@pytest.mark.asyncio
@pytest.mark.parametrize('profile', [OPENAI, *GPT_6, LUNA_HIGH_OUTPUT, DEEPSEEK, DEFAULT_MODEL])
async def test_autoquant_planning_and_json_stages_use_the_batch_settings(profile, monkeypatch):
    for name in ('QUANT_OPENAI_MAX_TOKENS', 'QUANT_DEEPSEEK_MAX_TOKENS', 'QUANT_DEEPSEEK_TEMPERATURE'):
        monkeypatch.delenv(name, raising=False)
    for name, value in runner.clean_environment(llm=profile).items():
        if name.startswith('QUANT_'):
            monkeypatch.setenv(name, value)

    key = profile.model_key('offline-test-key')
    model = build_chat_model(key)
    planner = model._get_request_payload([HumanMessage(content='plan a research turn')])
    assert planner['model'] == profile.model
    if profile in [*GPT_6, LUNA_HIGH_OUTPUT]:
        bound = model.bind_tools([{'type': 'function', 'function': {
            'name': 'research_tool', 'parameters': {'type': 'object', 'properties': {}},
        }}])
        planner = model._get_request_payload([HumanMessage(content='plan a research turn')], **bound.kwargs)
        assert model.use_responses_api is True
        assert planner['max_output_tokens'] == profile.max_tokens
        assert planner['reasoning'] == {'effort': 'high'}
        assert planner['include'] == ['reasoning.encrypted_content']
        assert planner['tools'][0]['name'] == 'research_tool'
        assert not {'temperature', 'top_p', 'logprobs', 'reasoning_effort'}.intersection(planner)
    elif profile.provider == 'openai':
        assert planner['max_completion_tokens'] == profile.max_tokens
        assert planner['reasoning_effort'] == profile.reasoning_effort
        assert 'temperature' not in planner
    elif profile.reasoning_effort != 'none':
        assert planner['max_tokens'] == profile.max_tokens
        assert planner['output_config'] == {'effort': profile.reasoning_effort}
        assert 'temperature' not in planner
    else:
        assert planner['thinking'] == {'type': 'disabled'}
        assert planner.get('temperature', planner.get('extra_body', {}).get('temperature')) == 0.2

    async def intercept(request):
        assert str(request.url) == f'{profile.base_url}/chat/completions'
        payload = json.loads(request.content)
        assert payload['model'] == profile.model
        assert payload.get('max_completion_tokens', payload.get('max_tokens')) == profile.max_tokens
        assert payload.get('temperature') == profile.temperature
        if profile.provider == 'deepseek':
            assert payload['thinking'] == {'type': profile.thinking}
        if profile.reasoning_effort != 'none':
            assert payload['reasoning_effort'] == profile.reasoning_effort
        return httpx.Response(200, json={'choices': [{'finish_reason': 'stop', 'message': {'content': '{"ok": true}'}}]})

    request = LLMRequest(request_id='offline', run_id='offline', module_name='factor_research_v2', model='legacy')
    response = await ChatCompletionProvider(key, httpx.MockTransport(intercept)).generate(request)
    assert response.model == profile.model and response.response == {'ok': True}


@pytest.mark.parametrize('profile', [OPENAI, *GPT_6, DEEPSEEK, BenchmarkModel('deepseek', 'deepseek-v4-pro', 'none')])
def test_rd_agent_adapter_sends_provider_specific_sdk_requests(profile, monkeypatch):
    original = lambda **_: pytest.fail('Unexpected call to the original transport')
    backend = SimpleNamespace(completion=original)

    def intercept(request):
        assert str(request.url) == f'{profile.base_url}/chat/completions'
        assert request.headers['authorization'] == 'Bearer offline-test-key'
        payload = json.loads(request.content)
        assert payload['model'] == profile.model and payload['stream'] is False
        assert payload.get('reasoning_effort', 'none') == profile.reasoning_effort
        assert payload.get('temperature') == profile.temperature
        assert payload.get('max_completion_tokens', payload.get('max_tokens')) == profile.max_tokens
        assert any('JSON' in message['content'] for message in payload['messages'])
        if profile.provider == 'openai':
            assert payload['store'] is False and 'thinking' not in payload
        else:
            assert payload['thinking'] == {'type': profile.thinking}
        return httpx2.Response(200, json={'model': profile.model, 'choices': [
            {'index': 0, 'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': '{"ok": true}'}},
        ], 'usage': {'prompt_tokens': 9, 'completion_tokens': 4, 'total_tokens': 13}})

    sdk = openai.OpenAI
    monkeypatch.setattr(openai, 'OpenAI', lambda **kwargs:
                        sdk(**kwargs, http_client=httpx2.Client(transport=httpx2.MockTransport(intercept))))
    with rd_chat_transport(backend, profile, 'offline-test-key'):
        response = backend.completion(model='ignored', messages=[{'role': 'user', 'content': 'Test'}],
                                      temperature=0.9, response_format={'type': 'json_object'},
                                      extra_body={'thinking': {'type': 'disabled'}})
        assert response.choices[0].message.content == '{"ok": true}'
        assert response.usage.prompt_tokens == 9
    assert backend.completion is original


def test_rd_agent_preserves_the_historical_default_transport():
    original = object()
    backend = SimpleNamespace(completion=original)
    with rd_chat_transport(backend, DEFAULT_MODEL, 'offline-test-key'):
        assert backend.completion is original
