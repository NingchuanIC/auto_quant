import asyncio
import json
import re
import httpx
from app.llm.config import OPENAI_API_ROOT, ModelConfig, ModelKey, provider_name
from app.llm.deepseek_network import configure_deepseek_httpx_client
from app.llm.gateway import LLMRequest, LLMResponse
from app.llm.settings import api_root, openai_output_limit, output_limit, temperature, thinking_mode

TRANSIENT_STATUSES = {408, 409, 425, 429}
TRANSIENT_FINISH_REASONS = {"insufficient_system_resource", "aborted"}
CODE_FENCE = re.compile(r"^\s*```(?:json)?\s*(.*?)\s*```\s*$", re.DOTALL | re.IGNORECASE)


def _parse_json_object(raw: str) -> dict:
    match = CODE_FENCE.match(raw)
    cleaned = match.group(1) if match else raw
    parsed = json.loads(cleaned)
    if not isinstance(parsed, dict):
        raise ValueError("JSON object required")
    return parsed


class ModelProviderError(Exception):
    """A safe, user-facing error without credentials or provider response bodies."""

    def __init__(self, message, *, reason=None):
        super().__init__(message)
        self.reason = reason


DeepSeekError = ModelProviderError


class ChatCompletionProvider:
    def __init__(self, key: ModelKey, transport: httpx.AsyncBaseTransport | None = None):
        self._config = key if isinstance(key, ModelConfig) else None
        self._api_key = key.api_key.get_secret_value() if isinstance(key, ModelConfig) else key
        self.name = provider_name(key)
        self.configured_model = self._config.model if self._config else None
        self._transport = transport

    def _body_options(self, request: LLMRequest) -> dict:
        config = self._config
        if self.name == 'OpenAI':
            return {'model': config.model, 'reasoning_effort': config.reasoning_effort,
                    'max_completion_tokens': openai_output_limit(), 'store': False}
        mode = thinking_mode('enabled')
        if config:
            mode = 'disabled' if config.reasoning_effort == 'none' else 'enabled'
        options = {'model': config.model if config else request.model,
                   'thinking': {'type': mode}, 'max_tokens': output_limit(60000)}
        if mode != 'disabled':
            options['reasoning_effort'] = config.reasoning_effort if config else 'high'
        elif (configured_temperature := temperature()) is not None:
            options['temperature'] = configured_temperature
        return options

    async def _backoff(self, attempt: int) -> None:
        if self._transport is None:
            await asyncio.sleep(0.6 * (attempt + 1))

    async def generate(self, request: LLMRequest) -> LLMResponse:
        system_prompt = request.system_prompt
        # DeepSeek requires an explicit JSON mention in the messages for json_object mode.
        if "json" not in system_prompt.lower() and "json" not in request.user_prompt.lower():
            system_prompt += "\n请返回 JSON 对象。"
        body = {
            **self._body_options(request),
            "messages": [{"role": "system", "content": system_prompt}, {"role": "user", "content": request.user_prompt}],
            "response_format": {"type": "json_object"}, "stream": False,
        }
        name = self.name
        root = OPENAI_API_ROOT if name == 'OpenAI' else api_root()
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(360, connect=15), transport=self._transport,
                                         trust_env=True) as client:
                if self._transport is None and name == 'DeepSeek':
                    configure_deepseek_httpx_client(client)
                response: httpx.Response | None = None
                for attempt in range(3):
                    try:
                        response = await client.post(f"{root}/chat/completions", headers={"Authorization": f"Bearer {self._api_key}"}, json=body)
                    except (httpx.TimeoutException, httpx.HTTPError):
                        if attempt == 2:
                            raise
                        await self._backoff(attempt)
                        continue
                    if not response.is_success:
                        if (response.status_code in TRANSIENT_STATUSES or response.status_code >= 500) and attempt < 2:
                            await self._backoff(attempt)
                            continue
                        break
                    try:
                        result = response.json()
                        choice = result["choices"][0]
                        finish_reason = choice.get("finish_reason")
                        if finish_reason != "stop":
                            if finish_reason == 'length' and attempt == 0:
                                body['messages'][0]['content'] += '\n输出超出限制。缩短说明，保留契约要求的全部 JSON 字段。'
                                continue
                            if finish_reason in TRANSIENT_FINISH_REASONS and attempt < 2:
                                await self._backoff(attempt)
                                continue
                            break
                        if not choice["message"]["content"]:
                            if attempt == 2:
                                break
                            body['messages'][0]['content'] += '\n请提交非空 JSON 对象。'
                            await self._backoff(attempt)
                            continue
                        _parse_json_object(choice["message"]["content"])
                        break
                    except (ValueError, KeyError, IndexError, TypeError):
                        if attempt == 2:
                            raise ModelProviderError(f"{name} 多次返回无效 JSON，请重试", reason='INVALID_JSON') from None
                        body['messages'][0]['content'] += '\n上次 JSON 无法解析。只返回完整 JSON 对象。'
                        await self._backoff(attempt)
                assert response is not None
            reason = f'HTTP_{response.status_code}'
            if response.status_code in (401, 403):
                raise ModelProviderError(f"{name} API Key 无效或没有访问权限", reason=reason)
            if response.status_code == 402:
                raise ModelProviderError(f"{name} 账户余额不足，请充值后重试", reason=reason)
            if response.status_code == 429:
                raise ModelProviderError(f"{name} 请求过于频繁，请检查额度或稍后重试", reason=reason)
            if not response.is_success:
                raise ModelProviderError(f"{name} 服务返回错误（HTTP {response.status_code}）", reason=reason)
            result = response.json()
            choice = result["choices"][0]
            finish_reason = choice.get("finish_reason")
            if finish_reason != "stop":
                messages = {
                    "length": f"{name} 输出达到长度上限，结果被截断；请缩短研究描述后重试",
                    "content_filter": f"{name} 因内容限制中止了输出，请调整研究描述后重试",
                    "insufficient_system_resource": f"{name} 服务资源不足，请稍后重试",
                    "aborted": f"{name} 中止了输出，请稍后重试",
                }
                raise ModelProviderError(messages.get(finish_reason, f"{name} 未正常完成输出，请稍后重试"),
                                         reason='OUTPUT_TRUNCATED' if finish_reason == 'length' else 'INCOMPLETE_RESPONSE')
            content = choice["message"]["content"]
            if not content:
                raise ModelProviderError(f"{name} 返回了空内容，请重试", reason='EMPTY_RESPONSE')
            parsed = _parse_json_object(content)
            usage = result.get("usage") or {}
            cached_tokens = (usage.get("prompt_tokens_details") or {}).get("cached_tokens")
            return LLMResponse(
                request_id=request.request_id, response=parsed, model=result.get("model", body["model"]),
                input_tokens=usage.get("prompt_tokens", 0), output_tokens=usage.get("completion_tokens", 0),
                input_cache_hit_tokens=usage.get("prompt_cache_hit_tokens", cached_tokens),
                input_cache_miss_tokens=usage.get("prompt_cache_miss_tokens"),
                usage_reported=all(isinstance(usage.get(key), int) for key in ("prompt_tokens", "completion_tokens")),
                mock=False,
            )
        except ModelProviderError:
            raise
        except httpx.TimeoutException:
            raise ModelProviderError(f"{name} 请求超时，请检查网络后重试", reason='MODEL_TIMEOUT') from None
        except httpx.HTTPError:
            raise ModelProviderError(f"无法连接 {name}，请检查网络后重试", reason='MODEL_CONNECTION_FAILED') from None
        except (ValueError, KeyError, IndexError, TypeError):
            raise ModelProviderError(f"{name} 返回的数据格式无效，请重试") from None


class DeepSeekProvider(ChatCompletionProvider):
    def __init__(self, api_key: str, transport: httpx.AsyncBaseTransport | None = None):
        super().__init__(api_key, transport)
