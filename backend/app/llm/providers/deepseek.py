import asyncio
import json
import re
import httpx
from app.llm.deepseek_network import configure_deepseek_httpx_client
from app.llm.gateway import LLMRequest, LLMResponse
from app.llm.settings import api_root, output_limit, temperature, thinking_mode

TRANSIENT_STATUSES = {408, 409, 429, 500, 502, 503, 504}
TRANSIENT_FINISH_REASONS = {"insufficient_system_resource", "aborted"}
CODE_FENCE = re.compile(r"^\s*```(?:json)?\s*(.*?)\s*```\s*$", re.DOTALL | re.IGNORECASE)


def _parse_json_object(raw: str) -> dict:
    match = CODE_FENCE.match(raw)
    cleaned = match.group(1) if match else raw
    parsed = json.loads(cleaned)
    if not isinstance(parsed, dict):
        raise ValueError("JSON object required")
    return parsed


class DeepSeekError(Exception):
    """A safe, user-facing error without credentials or provider response bodies."""

class DeepSeekProvider:
    def __init__(self, api_key: str, transport: httpx.AsyncBaseTransport | None = None):
        self._api_key = api_key
        self._transport = transport

    async def _backoff(self, attempt: int) -> None:
        if self._transport is None:
            await asyncio.sleep(0.6 * (attempt + 1))

    async def generate(self, request: LLMRequest) -> LLMResponse:
        system_prompt = request.system_prompt
        # DeepSeek requires an explicit JSON mention in the messages for json_object mode.
        if "json" not in system_prompt.lower() and "json" not in request.user_prompt.lower():
            system_prompt += "\n请返回 JSON 对象。"
        body = {
            "model": request.model,
            "messages": [{"role": "system", "content": system_prompt}, {"role": "user", "content": request.user_prompt}],
            "response_format": {"type": "json_object"}, "thinking": {"type": thinking_mode("enabled")},
            "reasoning_effort": "high", "max_tokens": 60000, "stream": False,
        }
        body["max_tokens"] = output_limit(body["max_tokens"])
        if body["thinking"]["type"] == "disabled":
            del body["reasoning_effort"]
            configured_temperature = temperature()
            if configured_temperature is not None:
                body["temperature"] = configured_temperature
        try:
            async with httpx.AsyncClient(timeout=360, transport=self._transport, trust_env=True) as client:
                if self._transport is None:
                    configure_deepseek_httpx_client(client)
                response: httpx.Response | None = None
                for attempt in range(3):
                    try:
                        response = await client.post(f"{api_root()}/chat/completions", headers={"Authorization": f"Bearer {self._api_key}"}, json=body)
                    except (httpx.TimeoutException, httpx.HTTPError):
                        if attempt == 2:
                            raise
                        await self._backoff(attempt)
                        continue
                    if not response.is_success:
                        if response.status_code in TRANSIENT_STATUSES and attempt < 2:
                            await self._backoff(attempt)
                            continue
                        break
                    try:
                        result = response.json()
                        choice = result["choices"][0]
                        finish_reason = choice.get("finish_reason")
                        if finish_reason != "stop":
                            if finish_reason in TRANSIENT_FINISH_REASONS and attempt < 2:
                                await self._backoff(attempt)
                                continue
                            break
                        if not choice["message"]["content"]:
                            if attempt == 2:
                                break
                            await self._backoff(attempt)
                            continue
                        _parse_json_object(choice["message"]["content"])
                        break
                    except (ValueError, KeyError, IndexError, TypeError):
                        if attempt == 2:
                            raise DeepSeekError("DeepSeek 多次返回无效 JSON，请重试") from None
                        await self._backoff(attempt)
                assert response is not None
            if response.status_code in (401, 403): raise DeepSeekError("DeepSeek API Key 无效或没有访问权限")
            if response.status_code == 402: raise DeepSeekError("DeepSeek 账户余额不足，请充值后重试")
            if response.status_code == 429: raise DeepSeekError("DeepSeek 请求过于频繁，请稍后重试")
            if not response.is_success: raise DeepSeekError(f"DeepSeek 服务返回错误（HTTP {response.status_code}）")
            result = response.json()
            choice = result["choices"][0]
            finish_reason = choice.get("finish_reason")
            if finish_reason != "stop":
                messages = {
                    "length": "DeepSeek 输出达到长度上限，结果被截断；请缩短研究描述后重试",
                    "content_filter": "DeepSeek 因内容限制中止了输出，请调整研究描述后重试",
                    "insufficient_system_resource": "DeepSeek 服务资源不足，请稍后重试",
                    "aborted": "DeepSeek 中止了输出，请稍后重试",
                }
                raise DeepSeekError(messages.get(finish_reason, "DeepSeek 未正常完成输出，请稍后重试"))
            content = choice["message"]["content"]
            if not content: raise DeepSeekError("DeepSeek 返回了空内容，请重试")
            parsed = _parse_json_object(content)
            usage = result.get("usage") or {}
            return LLMResponse(
                request_id=request.request_id, response=parsed, model=result.get("model", request.model),
                input_tokens=usage.get("prompt_tokens", 0), output_tokens=usage.get("completion_tokens", 0),
                input_cache_hit_tokens=usage.get("prompt_cache_hit_tokens"),
                input_cache_miss_tokens=usage.get("prompt_cache_miss_tokens"),
                usage_reported=all(isinstance(usage.get(key), int) for key in ("prompt_tokens", "completion_tokens")),
                mock=False,
            )
        except DeepSeekError:
            raise
        except httpx.TimeoutException:
            raise DeepSeekError("DeepSeek 请求超时，请检查网络后重试") from None
        except httpx.HTTPError:
            raise DeepSeekError("无法连接 DeepSeek，请检查网络后重试") from None
        except (ValueError, KeyError, IndexError, TypeError):
            raise DeepSeekError("DeepSeek 返回的数据格式无效，请重试") from None
