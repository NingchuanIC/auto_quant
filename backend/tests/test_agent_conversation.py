from app.agent.conversation import ConversationStore
import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage


def test_conversation_binding_and_secret_redaction(tmp_path):
    store = ConversationStore(tmp_path / 'chats.sqlite3')
    chat = store.create()
    store.append(chat['id'], 'user', 'my key is sk-abcdefghijklmnopqrst')
    store.bind(chat['id'], 'research-1')
    restored = ConversationStore(tmp_path / 'chats.sqlite3').get(chat['id'])
    assert restored['run_id'] == 'research-1'
    assert 'sk-abcdefghijklmnopqrst' not in restored['messages'][0]['content']
    assert len(store.list()) == 1


def test_turn_idempotency(tmp_path):
    store = ConversationStore(tmp_path / 'chats.sqlite3')
    cid = store.create()['id']
    assert store.reserve_turn(cid, 'request-1234') is None
    assert ConversationStore(tmp_path / 'chats.sqlite3').get(cid)['pending_turns'] == ['request-1234']
    with pytest.raises(RuntimeError):
        store.reserve_turn(cid, 'request-1234')
    with pytest.raises(RuntimeError, match='处理中操作'):
        store.reserve_turn(cid, 'request-other')
    store.complete_turn('request-1234', {'message': 'done'})
    assert store.reserve_turn(cid, 'request-1234') == {'message': 'done'}
    assert store.get(cid)['pending_turns'] == []


def test_agent_context_retains_signed_thinking_and_tool_pair(tmp_path):
    store = ConversationStore(tmp_path / 'chats.sqlite3')
    cid = store.create()['id']
    transcript = [HumanMessage(content='查询研究状态'),
                  AIMessage(content=[{'type': 'thinking', 'thinking': 'check state', 'signature': 'signed'},
                                     {'type': 'tool_use', 'id': 'tool-1', 'name': 'research_status',
                                      'input': {'run_id': 'run-1'}}],
                            tool_calls=[{'name': 'research_status', 'args': {'run_id': 'run-1'}, 'id': 'tool-1'}]),
                  ToolMessage(content='{"run_status":"WAITING_FOR_SETTINGS"}', tool_call_id='tool-1'),
                  AIMessage(content='等待实验设置')]
    store.save_agent_context(cid, transcript)
    restored = ConversationStore(tmp_path / 'chats.sqlite3').load_agent_context(cid)
    assert restored[1].content[0]['signature'] == 'signed'
    assert restored[1].tool_calls[0]['id'] == restored[2].tool_call_id
    assert restored[-1].content == '等待实验设置'
