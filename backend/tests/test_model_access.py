import json

import httpx
import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import HumanMessage

from app.llm.chat_model import build_chat_model
from app.llm.config import ModelConfig
from app.llm.gateway import LLMRequest
from app.llm.providers.deepseek import ChatCompletionProvider
from app.main import app, research_runtimes
from app.modules.hypothesis.llm import LLMHypothesis
from app.modules.hypothesis.module import MockHypothesis
from app.research_v2.agent import AgentReply
from test_research_v2 import action
from test_research_v2_qlib import wait_until


@pytest.mark.asyncio
@pytest.mark.parametrize(('provider', 'model', 'effort', 'path'), [
    ('openai', 'gpt-5.4-mini', 'high', 'https://api.openai.com/v1/chat/completions'),
    ('deepseek', 'deepseek-v4-pro', 'max', 'https://api.deepseek.com/chat/completions'),
    ('deepseek', 'deepseek-flash', 'none', 'https://api.deepseek.com/chat/completions'),
])
async def test_provider_options_reach_chat_and_structured_stage_requests(monkeypatch, provider, model, effort, path):
    monkeypatch.delenv('QUANT_DEEPSEEK_API_BASE', raising=False)
    config = ModelConfig(provider=provider, model=model, reasoning_effort=effort, api_key='offline-test-key')

    async def capture(request):
        assert str(request.url) == path
        assert request.headers['authorization'] == 'Bearer offline-test-key'
        payload = json.loads(request.content)
        assert payload['model'] == model
        assert payload['response_format'] == {'type': 'json_object'}
        if provider == 'openai':
            assert payload['reasoning_effort'] == effort
            assert payload['store'] is False
            assert 'thinking' not in payload and 'max_tokens' not in payload
        elif effort == 'none':
            assert payload['thinking'] == {'type': 'disabled'}
            assert 'reasoning_effort' not in payload
        else:
            assert payload['thinking'] == {'type': 'enabled'}
            assert payload['reasoning_effort'] == effort
        return httpx.Response(200, json={'choices': [{'finish_reason': 'stop', 'message': {'content': '{"ok": true}'}}]})

    response = await ChatCompletionProvider(config, httpx.MockTransport(capture)).generate(
        LLMRequest(request_id='test', run_id='test', module_name='hypothesis', model='legacy-model'))
    assert response.response == {'ok': True}
    assert response.model == model
    chat_model = build_chat_model(config)
    chat_payload = chat_model._get_request_payload([HumanMessage(content='generate a research proposal')])
    assert chat_payload['model'] == model
    if provider == 'openai':
        assert chat_payload['reasoning_effort'] == effort
        assert chat_payload['store'] is False
    elif effort == 'none':
        assert chat_payload['thinking'] == {'type': 'disabled'}
    else:
        assert chat_payload['output_config'] == {'effort': effort}


def test_research_uses_supplied_configuration_and_keeps_credentials_out_of_responses(monkeypatch):
    configs = []
    stage_providers = []

    async def agent(runtime, session_id, turn, key):
        configs.append(key)
        if turn['source'] == 'user' and turn['message'] == '请解释结果':
            return AgentReply('准备下一步', action(capability_id='stage.hypothesis', parameters={}))
        return AgentReply('模型已回复')

    async def hypothesis(module, inputs, context):
        provider = module.gateway.provider
        stage_providers.append((provider.name, provider.configured_model))
        return await MockHypothesis().execute(inputs, context)

    monkeypatch.setattr(LLMHypothesis, 'execute', hypothesis)
    openai = {'provider': 'openai', 'model': 'gpt-5.4-mini', 'reasoning_effort': 'high', 'api_key': 'offline-openai-key'}
    deepseek = {'provider': 'deepseek', 'model': 'deepseek-v4-pro', 'reasoning_effort': 'max', 'api_key': 'offline-deepseek-key'}
    with TestClient(app) as client:
        runtime = research_runtimes[None]
        runtime.agent = agent
        root = '/api/research/sessions'
        rejected = client.post(root, json={'hypothesis': '研究动量', 'llm': {**openai, 'reasoning_effort': 'max'}})
        assert rejected.status_code == 422 and openai['api_key'] not in rejected.text
        created = client.post(root, json={'hypothesis': '研究动量', 'approval_mode': 'manual', 'llm': openai}).raise_for_status()
        assert openai['api_key'] not in created.text
        base = f'{root}/{created.json()["id"]}'

        def snapshot():
            return client.get(base).raise_for_status().json()

        wait_until(snapshot, lambda item: item['session']['active_turn'] is None, seconds=5)
        client.post(base + '/messages', json={
            'request_id': 'model-switch', 'message': '请解释结果', 'llm': deepseek,
        }).raise_for_status()
        pending = wait_until(snapshot, lambda item: bool(item['proposals']), seconds=5)
        proposal, = pending['proposals']
        client.post(f'{base}/proposals/{proposal["id"]}/approve', json={
            'version': proposal['version'], 'digest': proposal['digest'], 'llm': openai,
        }).raise_for_status()
        state = wait_until(snapshot, lambda item: bool(item['artifacts']) and item['session']['active_turn'] is None, seconds=5)
        assert configs[:2] == [ModelConfig(**openai), ModelConfig(**deepseek)]
        assert stage_providers == [('OpenAI', openai['model'])]
        assert all(config['api_key'] not in json.dumps(state) for config in (openai, deepseek))

        runtime.server_key = 'offline-server-key'
        client.post(base + '/messages', json={
            'request_id': 'server-fallback', 'message': '切换回服务端配置', 'llm': None,
        }).raise_for_status()
        wait_until(snapshot, lambda item: item['session']['active_turn'] is None, seconds=5)
        assert configs[-1] == 'offline-server-key'
        assert created.json()['id'] not in runtime.keys
