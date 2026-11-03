"""Choose the real or mock hypothesis implementation for a run."""

from app.llm.gateway import LLMGateway
from app.llm.providers.deepseek import DeepSeekProvider
from .llm import LLMHypothesis
from .module import MockHypothesis


class HypothesisRouter:
    def __init__(self, events, keys, provider_factory=DeepSeekProvider):
        self.events = events
        self.keys = keys
        self.provider_factory = provider_factory

    async def execute(self, input_data, context):
        key = self.keys.get(context.run_id)
        if not key:
            return await MockHypothesis().execute(input_data, context)
        provider = self.provider_factory(key)
        return await LLMHypothesis(LLMGateway(provider, self.events)).execute(input_data, context)
