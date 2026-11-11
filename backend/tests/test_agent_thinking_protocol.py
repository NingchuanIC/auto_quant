"""Provider serialization must preserve DeepSeek thinking through tool turns."""
from langchain_anthropic.chat_models import _format_messages
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage


def test_thinking_and_tool_use_round_trip():
    assistant = AIMessage(content=[
        {'type': 'thinking', 'thinking': 'reason from provider', 'signature': 'sig'},
        {'type': 'tool_use', 'id': 'toolu_1', 'name': 'research_status', 'input': {'run_id': 'r'}},
    ])
    result = ToolMessage(content='ok', tool_call_id='toolu_1')
    _, messages = _format_messages([HumanMessage(content='status'), assistant, result], model='deepseek-flash')
    assert messages[1]['content'][0]['thinking'] == 'reason from provider'
    assert messages[1]['content'][1]['id'] == 'toolu_1'
    assert messages[2]['content'][0]['tool_use_id'] == 'toolu_1'
