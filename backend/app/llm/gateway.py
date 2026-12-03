import os
import time
from typing import Protocol, Any
from pydantic import Field
from app.contracts.base import Contract
from app.core.events import EventBus

class LLMRequest(Contract):
    request_id: str
    run_id: str
    module_name: str
    model: str = "mock"
    system_prompt: str = ""
    user_prompt: str = ""
    structured_output_schema: dict | None = None
    temperature: float = 0
    metadata: dict = Field(default_factory=dict)
class LLMResponse(Contract):
    request_id: str
    response: Any = None
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    input_cache_hit_tokens: int | None = None
    input_cache_miss_tokens: int | None = None
    usage_reported: bool | None = None
    latency_ms: float = 0
    status: str = "COMPLETED"
    error: str | None = None
    mock: bool = True
class LLMProvider(Protocol):
    async def generate(self, request: LLMRequest) -> LLMResponse: ...
class MockLLMProvider:
    async def generate(self, request: LLMRequest) -> LLMResponse:
        return LLMResponse(request_id=request.request_id, model="mock", response="MOCK response; no model called")
class LLMGateway:
    def __init__(self, provider: LLMProvider, events: EventBus): self.provider, self.events = provider, events
    async def generate(self, request: LLMRequest) -> LLMResponse:
        is_mock = isinstance(self.provider, MockLLMProvider)
        metadata = {"model": getattr(self.provider, 'configured_model', None) or request.model, "mock": is_mock}
        headless = os.environ.get("AUTOQUANT_HEADLESS") == "1"
        if headless:
            from app.cli.artifacts import redact
            metadata = {**metadata, "request_id": request.request_id, "_trace": redact({
                "module": request.module_name, "system_prompt": request.system_prompt,
                "user_prompt": request.user_prompt, "schema": request.structured_output_schema,
            })}
        self.events.emit(request.run_id, "LLM_REQUEST_STARTED", "LLM request started", module_name=request.module_name, correlation_id=request.request_id, payload=metadata)
        start = time.monotonic()
        try:
            response = await self.provider.generate(request)
            response.latency_ms = round((time.monotonic()-start)*1000, 2)
            metadata = {"model": response.model, "mock": response.mock, "latency_ms": response.latency_ms,
                        "input_tokens": response.input_tokens, "output_tokens": response.output_tokens}
            if headless:
                metadata.update(request_id=request.request_id, usage_reported=response.usage_reported,
                                input_cache_hit_tokens=response.input_cache_hit_tokens,
                                input_cache_miss_tokens=response.input_cache_miss_tokens,
                                _trace=redact({"module": request.module_name, "response": response.response}))
            self.events.emit(request.run_id, "LLM_REQUEST_COMPLETED", "LLM request completed", module_name=request.module_name, correlation_id=request.request_id, payload=metadata)
            return response
        except Exception:
            self.events.emit(request.run_id, "LLM_REQUEST_FAILED", "LLM request failed", module_name=request.module_name, correlation_id=request.request_id, severity="ERROR")
            raise
