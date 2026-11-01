import pytest
from app.core.events import InMemoryEventBus
from app.llm.gateway import LLMGateway, LLMRequest, MockLLMProvider

@pytest.mark.asyncio
async def test_gateway_redacts_and_replay_is_bounded():
    bus = InMemoryEventBus(limit=2)
    gateway = LLMGateway(MockLLMProvider(), bus)
    result = await gateway.generate(LLMRequest(request_id='c', run_id='r', module_name='hypothesis', user_prompt='sensitive prompt'))
    assert result.mock
    assert 'sensitive prompt' not in str([e.model_dump() for e in bus.replay('r')])
    bus.emit('r', 'RUN_COMPLETED', 'done')
    assert [e.sequence for e in bus.replay('r')] == [2, 3]
    assert [e.sequence for e in bus.replay('r', 2)] == [3]
