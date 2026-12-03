"""Connect the pinned RD-Agent loop to the selected provider within its worker."""

from contextlib import contextmanager

from .model import DEFAULT_MODEL


def completion_options(profile, messages, response_format):
    if response_format and response_format.get('type') == 'json_object':
        if not any('json' in str(message.get('content', '')).lower() for message in messages):
            messages = [{'role': 'system', 'content': 'Return a JSON object.'}, *messages]
    options = {'model': profile.model, 'messages': messages, 'stream': False}
    if response_format:
        options['response_format'] = response_format
    if profile.provider == 'openai':
        options.update(max_completion_tokens=profile.max_tokens, reasoning_effort=profile.reasoning_effort, store=False)
    else:
        options.update(max_tokens=profile.max_tokens, extra_body={'thinking': {'type': profile.thinking}})
        if profile.reasoning_effort != 'none':
            options['reasoning_effort'] = profile.reasoning_effort
        else:
            options['temperature'] = profile.temperature
    return options


@contextmanager
def rd_chat_transport(backend, profile, key):
    if profile == DEFAULT_MODEL:
        # Preserve the original LiteLLM transport and receipts for the historical profile.
        yield
        return

    from openai import APIError, APIStatusError, OpenAI

    original = backend.completion
    with OpenAI(api_key=key, base_url=profile.base_url, max_retries=0, timeout=120) as client:
        def complete(*, messages, response_format=None, **_):
            try:
                return client.chat.completions.create(**completion_options(profile, messages, response_format))
            except APIStatusError as error:
                raise RuntimeError(f'{profile.provider} chat API returned HTTP {error.status_code}.') from None
            except APIError:
                raise RuntimeError(f'{profile.provider} chat API request failed.') from None

        backend.completion = complete
        try:
            yield
        finally:
            backend.completion = original
