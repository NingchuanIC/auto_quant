from typing import Literal

from pydantic import Field, SecretStr, field_validator, model_validator

from app.contracts.base import Contract

MODELS = {
    'deepseek': {'deepseek-flash', 'deepseek-v4-pro'},
    'openai': {'gpt-5.4', 'gpt-5.4-mini', 'gpt-6.2-sol', 'gpt-6-luna'},
}
EFFORTS = {
    'deepseek': {'none', 'low', 'high', 'max'},
    'openai': {'none', 'low', 'medium', 'high', 'xhigh'},
}
OPENAI_API_ROOT = 'https://api.openai.com/v1'


class ModelConfig(Contract, frozen=True):
    provider: Literal['deepseek', 'openai']
    model: str
    reasoning_effort: str
    api_key: SecretStr = Field(repr=False, min_length=1, max_length=512)

    @field_validator('api_key')
    @classmethod
    def trim_key(cls, value):
        key = value.get_secret_value().strip()
        if not key or not key.isascii() or any(char.isspace() for char in key):
            raise ValueError('API Key 格式无效')
        return SecretStr(key)

    @model_validator(mode='after')
    def validate_options(self):
        if self.model not in MODELS[self.provider] or self.reasoning_effort not in EFFORTS[self.provider]:
            raise ValueError('此提供商不支持所选模型或推理强度')
        if self.model == 'gpt-6.2-sol' and self.reasoning_effort == 'none':
            raise ValueError('gpt-6.2-sol 不支持 none 推理强度')
        return self


ModelKey = str | ModelConfig


class ModelAccessRequest(Contract):
    llm: ModelConfig | None = None
    deepseek_api_key: SecretStr | None = Field(default=None, max_length=512)

    def model_key(self) -> ModelKey:
        if self.llm is not None:
            return self.llm
        return self.deepseek_api_key.get_secret_value().strip() if self.deepseek_api_key else ''

    @property
    def use_server_key(self) -> bool:
        return 'llm' in self.model_fields_set and self.llm is None and self.deepseek_api_key is None


def provider_name(key: ModelKey) -> str:
    return 'OpenAI' if isinstance(key, ModelConfig) and key.provider == 'openai' else 'DeepSeek'
