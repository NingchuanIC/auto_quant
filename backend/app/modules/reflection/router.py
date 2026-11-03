"""Construct a reflection module with the current run's in-memory key."""

from app.llm.gateway import LLMGateway
from app.llm.providers.deepseek import DeepSeekError, DeepSeekProvider
from .llm import LLMReflection


class ReflectionRouter:
    def __init__(self, events, keys, provider_factory=DeepSeekProvider):
        self.events = events
        self.keys = keys
        self.provider_factory = provider_factory

    async def execute(self, input_data, context):
        key = self.keys.get(context.run_id)
        if not key:
            raise DeepSeekError('缺少 DeepSeek API Key，无法生成研究分析')
        provider = self.provider_factory(key)
        return await LLMReflection(LLMGateway(provider, self.events)).execute(input_data, context)
