"""Frozen model choices for a benchmark batch, without importing a model SDK."""

from dataclasses import dataclass

MODELS = {
    'deepseek': ('deepseek-flash', 'deepseek-v4-pro'),
    'openai': ('gpt-5.4-mini', 'gpt-5.4', 'gpt-6.2-sol', 'gpt-6-luna'),
}
EFFORTS = {
    'deepseek': ('none', 'low', 'high', 'max'),
    'openai': ('none', 'low', 'medium', 'high', 'xhigh'),
}
DEFAULT_MAX_OUTPUT_TOKENS = 8192
OPENAI_MAX_OUTPUT_TOKENS = 128_000


@dataclass(frozen=True)
class BenchmarkModel:
    provider: str = 'deepseek'
    model: str = 'deepseek-flash'
    reasoning_effort: str = 'none'
    max_tokens: int = DEFAULT_MAX_OUTPUT_TOKENS

    def __post_init__(self):
        if self.provider not in MODELS:
            raise ValueError(f'Unknown provider: {self.provider}.')
        if self.model not in MODELS[self.provider]:
            raise ValueError(f'{self.provider} model must be one of: {", ".join(MODELS[self.provider])}.')
        if self.reasoning_effort not in EFFORTS[self.provider]:
            raise ValueError(f'{self.provider} reasoning effort must be one of: {", ".join(EFFORTS[self.provider])}.')
        if self.model == 'gpt-6.2-sol' and self.reasoning_effort == 'none':
            raise ValueError('gpt-6.2-sol does not support reasoning effort none.')
        if not 1 <= self.max_tokens <= OPENAI_MAX_OUTPUT_TOKENS:
            raise ValueError(f'Maximum output tokens must be between 1 and {OPENAI_MAX_OUTPUT_TOKENS}.')
        if self.provider == 'deepseek' and self.max_tokens != DEFAULT_MAX_OUTPUT_TOKENS:
            raise ValueError('The output-token limit override is available for OpenAI batches only.')

    @property
    def base_url(self):
        return 'https://api.openai.com/v1' if self.provider == 'openai' else 'https://api.deepseek.com'

    @property
    def key_env(self):
        return f'{self.provider.upper()}_API_KEY'

    @property
    def temperature(self):
        return 0.2 if self.provider == 'deepseek' and self.reasoning_effort == 'none' else None

    @property
    def thinking(self):
        return 'disabled' if self.reasoning_effort == 'none' else 'enabled'

    def receipt(self):
        return {'provider': self.provider, 'model': self.model, 'reasoning_effort': self.reasoning_effort,
                'temperature': self.temperature, 'max_tokens': self.max_tokens, 'thinking': self.thinking}

    def model_key(self, key):
        from app.llm.config import ModelConfig

        return ModelConfig(provider=self.provider, model=self.model, reasoning_effort=self.reasoning_effort, api_key=key)


DEFAULT_MODEL = BenchmarkModel()


def read_model_receipt(manifest):
    """Read model settings from new receipts and the original DeepSeek batches."""
    return {key: manifest.get(key, default) for key, default in DEFAULT_MODEL.receipt().items()}
