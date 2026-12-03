"""Process-level model settings across research entry points."""

import os


def model_id():
    return os.environ.get('QUANT_DEEPSEEK_MODEL') or os.environ.get('QUANT_RESEARCH_MODEL') or 'deepseek-flash'


def api_root():
    return os.environ.get('QUANT_DEEPSEEK_API_BASE', 'https://api.deepseek.com').rstrip('/')


def output_limit(default):
    return int(os.environ.get('QUANT_DEEPSEEK_MAX_TOKENS', default))


def openai_output_limit():
    return int(os.environ.get('QUANT_OPENAI_MAX_TOKENS', 16000))


def thinking_mode(default):
    return os.environ.get('QUANT_DEEPSEEK_THINKING', default)


def temperature():
    value = os.environ.get('QUANT_DEEPSEEK_TEMPERATURE')
    return float(value) if value is not None else None
