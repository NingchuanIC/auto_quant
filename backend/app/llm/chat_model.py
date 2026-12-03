from langchain_anthropic import ChatAnthropic
from langchain_openai import ChatOpenAI

from app.llm.config import OPENAI_API_ROOT, ModelConfig, ModelKey
from app.llm.deepseek_network import configure_deepseek_httpx_client
from app.llm.settings import api_root, model_id, openai_output_limit, output_limit, temperature, thinking_mode


def build_chat_model(key: ModelKey, *, callbacks=None, legacy_chat=False):
    config = key if isinstance(key, ModelConfig) else None
    if config and config.provider == 'openai':
        # GPT-6 function calls at high effort require Responses. Keep reasoning
        # state in the client conversation when server-side storage is disabled.
        use_responses = config.model in {'gpt-6.2-sol', 'gpt-6-luna'}
        return ChatOpenAI(
            model=config.model, api_key=config.api_key, base_url=OPENAI_API_ROOT,
            reasoning_effort=config.reasoning_effort, use_responses_api=use_responses,
            store=False, include=['reasoning.encrypted_content'] if use_responses else None,
            max_completion_tokens=openai_output_limit(), timeout=120, max_retries=3, callbacks=callbacks,
        )

    max_tokens = output_limit(16000 if legacy_chat else 8192)
    options = {}
    if config:
        effort = config.reasoning_effort
        thinking = {'type': 'disabled'} if effort == 'none' else {'type': 'adaptive'}
        if effort != 'none':
            options['output_config'] = {'effort': effort}
    else:
        mode = thinking_mode('enabled') if legacy_chat else 'disabled'
        thinking = {'type': mode}
        if mode == 'enabled':
            thinking['budget_tokens'] = min(10000, max_tokens - 1)
    configured_temperature = temperature()
    if configured_temperature is not None and thinking['type'] == 'disabled':
        options['temperature'] = configured_temperature

    model = ChatAnthropic(
        model=config.model if config else model_id(), anthropic_api_key=config.api_key if config else key,
        base_url=f'{api_root()}/anthropic', thinking=thinking,
        max_tokens=max_tokens, timeout=120, max_retries=3, callbacks=callbacks, **options,
    )
    async_client = getattr(getattr(model, '_async_client', None), '_client', None)
    if async_client is not None:
        configure_deepseek_httpx_client(async_client)
    return model
