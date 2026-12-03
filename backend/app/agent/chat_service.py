"""Run one Deep Agent turn independently of its browser event stream."""
import asyncio
import json
from uuid import UUID
from langchain_core.messages import HumanMessage, convert_to_messages
from app.agent.runtime import build_agent
from app.llm.config import ModelConfig


def split_content(content):
    if isinstance(content, str): return content, ''
    text, thinking = [], []
    for block in content or []:
        if not isinstance(block, dict): continue
        if block.get('type') == 'text': text.append(block.get('text', ''))
        if block.get('type') in ('thinking', 'thinking_delta'): thinking.append(block.get('thinking', ''))
    return ''.join(text), ''.join(thinking)


def research_references(content):
    """Extract only concrete research IDs from account-scoped tool results."""
    if not isinstance(content, str): return []
    try: data = json.loads(content)
    except (ValueError, TypeError): return []
    candidates = data if isinstance(data, list) else [data]
    result = []
    for item in candidates[:20]:
        if not isinstance(item, dict): continue
        run_id = item.get('run_id')
        if not isinstance(run_id, str): continue
        try: UUID(run_id)
        except ValueError: continue
        if run_id not in result: result.append(run_id)
        if len(result) >= 5: break
    return result


async def run_turn(store, conversation_id, request_id, message, key, research, factors, allowed_run,
                   prior, model_override=None, view_iteration=None):
    """Events are durable; a disconnected SSE subscriber never cancels this task."""
    before = set(research.runs)
    answer, reasoning, tools, references = '', '', [], []
    context = store.load_agent_context(conversation_id)
    model_tag = f'{key.provider}:{key.model}:{key.reasoning_effort}' if isinstance(key, ModelConfig) else None
    if context and context[0].response_metadata.get('autoquant_model') != model_tag:
        # Provider-native thinking and tool messages are only portable within the same configuration.
        context = None
    input_messages = [*(context if context is not None else convert_to_messages(prior)), HumanMessage(content=message)]
    completed_messages = list(input_messages)
    succeeded = False
    try:
        agent = build_agent(research, factors, key, allowed_run, message,
                            model_override=model_override, store=store, conversation_id=conversation_id,
                            view_iteration=view_iteration)
        async for event in agent.astream({'messages': input_messages},
                                         config={'recursion_limit': 30},
                                         stream_mode=['messages', 'updates', 'values'], version='v2'):
            if event['type'] == 'messages':
                chunk, metadata = event['data']
                if metadata.get('langgraph_node') != 'model': continue
                delta, thought = split_content(chunk.content)
                if delta: store.append_event(request_id, 'text_delta', {'text': delta})
                if thought: store.append_event(request_id, 'reasoning_delta', {'text': thought})
                for call in getattr(chunk, 'tool_call_chunks', []) or []:
                    if call.get('name'):
                        store.append_event(request_id, 'tool_started', {'name': call['name']})
            elif event['type'] == 'updates':
                for node, update in event['data'].items():
                    if not isinstance(update, dict): continue
                    for item in update.get('messages', []):
                        if node == 'model':
                            answer, reasoning = split_content(item.content)
                            completed_messages.append(item)
                        elif getattr(item, 'type', '') == 'tool':
                            completed_messages.append(item)
                            tool = {'name': item.name or 'tool', 'status': item.status or 'success'}
                            tools.append(tool)
                            store.append_event(request_id, 'tool_result', tool)
                            for reference in research_references(item.content):
                                try: research.require(reference)
                                except (ValueError, KeyError): continue
                                if reference not in references:
                                    references.append(reference)
                                    store.append_event(request_id, 'research_reference', {'run_id': reference})
            elif event['type'] == 'values' and isinstance(event['data'], dict):
                # Use the graph's actual final message state. Deep Agents may
                # summarize older turns; hand-building a transcript would
                # lose that compaction and break later tool-use continuations.
                if event['data'].get('messages'):
                    completed_messages = list(event['data']['messages'])
        if not answer: answer = 'Agent 未返回最终文字。请查看研究状态和工具执行结果。'
        succeeded = True
    except asyncio.CancelledError:
        answer = '已停止当前 Agent 回复。已提交的研究操作仍按研究状态独立执行。'
        reasoning = ''
        store.append_event(request_id, 'status', {'message': answer})
    except Exception:
        answer = 'Agent 请求失败。操作可能已经执行，请先刷新研究状态后再决定是否重试。'
        reasoning = ''
        store.append_event(request_id, 'error', {'message': answer})
    created = list(set(research.runs) - before)
    run_id = allowed_run
    if len(created) == 1 and not run_id:
        store.bind(conversation_id, created[0])
        run_id = created[0]
    if succeeded:
        if model_tag and completed_messages:
            first = completed_messages[0]
            completed_messages[0] = first.model_copy(update={
                'response_metadata': {**first.response_metadata, 'autoquant_model': model_tag},
            })
        store.save_agent_context(conversation_id, completed_messages)
    store.append(conversation_id, 'assistant', answer, reasoning=reasoning or None,
                 tools=tools, references=references)
    response = {'conversation_id': conversation_id, 'run_id': run_id, 'message': answer,
                'reasoning': reasoning or None, 'tools': tools, 'references': references}
    store.complete_turn(request_id, response)
    store.append_event(request_id, 'completed', {'run_id': run_id})
