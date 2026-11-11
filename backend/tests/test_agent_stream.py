import pytest
import asyncio
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage

from app.agent.chat_service import run_turn, research_references
from app.agent.conversation import ConversationStore


class FakeModel(FakeMessagesListChatModel):
    def bind_tools(self, tools, **kwargs):
        return self


class Research:
    runs = {}


@pytest.mark.asyncio
async def test_deep_agent_turn_persists_real_stream_events(tmp_path):
    store = ConversationStore(tmp_path / 'chats.sqlite3')
    cid = store.create()['id']
    store.reserve_turn(cid, 'turn-12345')
    store.append(cid, 'user', 'hello')
    await run_turn(store, cid, 'turn-12345', 'hello', 'fake', Research(), object(), None, [],
                   model_override=FakeModel(responses=[AIMessage(content='hello')]))
    result = store.events(cid, 'turn-12345')
    assert result['completed']
    assert any(event['kind'] == 'text_delta' for event in result['events'])
    assert result['events'][-1]['kind'] == 'completed'
    assert store.get(cid)['messages'][-1]['content'] == 'hello'


@pytest.mark.asyncio
async def test_cancel_agent_turn_persists_distinct_status(tmp_path):
    store = ConversationStore(tmp_path / 'chats.sqlite3')
    cid = store.create()['id']
    store.reserve_turn(cid, 'turn-cancel')
    task = asyncio.create_task(run_turn(store, cid, 'turn-cancel', 'hello', 'fake', Research(), object(), None, [],
                                        model_override=FakeModel(responses=[AIMessage(content='late')], sleep=1)))
    await asyncio.sleep(.05)
    task.cancel()
    await task
    assert store.events(cid, 'turn-cancel')['completed']
    assert 'Agent 回复' in store.get(cid)['messages'][-1]['content']


@pytest.mark.asyncio
async def test_thinking_blocks_are_separate_from_final_text(tmp_path):
    store = ConversationStore(tmp_path / 'chats.sqlite3')
    cid = store.create()['id']
    store.reserve_turn(cid, 'turn-thinking')
    response = AIMessage(content=[{'type': 'thinking', 'thinking': 'provider reasoning', 'signature': 'sig'},
                                  {'type': 'text', 'text': 'final answer'}])
    await run_turn(store, cid, 'turn-thinking', 'question', 'fake', Research(), object(), None, [],
                   model_override=FakeModel(responses=[response]))
    events = store.events(cid, 'turn-thinking')['events']
    assert any(e['kind'] == 'reasoning_delta' for e in events)
    answer = store.get(cid)['messages'][-1]
    assert answer['content'] == 'final answer'
    assert answer['reasoning'] == 'provider reasoning'
    assert store.load_agent_context(cid)[-1].content[0]['signature'] == 'sig'


def test_research_reference_uses_only_concrete_uuid_from_tool_json(tmp_path):
    run_id = '00000000-0000-0000-0000-000000000001'
    assert research_references('[{"run_id":"'+run_id+'"},{"run_id":"not-a-uuid"}]') == [run_id]
    store = ConversationStore(tmp_path / 'chats.sqlite3')
    cid = store.create(run_id)['id']
    store.append(cid, 'assistant', '已查询历史', references=[run_id])
    assert ConversationStore(tmp_path / 'chats.sqlite3').get(cid)['messages'][0]['references'] == [run_id]
