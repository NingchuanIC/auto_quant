"""Shared protocol constants and receipt I/O for the standalone benchmark."""

import hashlib
from importlib import import_module
import json
from pathlib import Path
import sys
from uuid import uuid4

DIRECTORY = Path(__file__).resolve().parent
ROOT = DIRECTORY.parents[1]
OUTPUT = ROOT / 'runs/factor_research_v2'
RESEARCH = ROOT / '.runtime/rd-agent-final-alignment/research-stock'
RD_PYTHON = ROOT / '.runtime/native-perf/rd-env/Scripts/python.exe'
RD_SOURCE = ROOT / 'external/RD-Agent'
RD_COMMIT = '4ccd7fcdf65d1041fc356f277cc2610762724bc8'
INPUTS = ROOT / '.runtime/rd-agent-final-alignment/factor-input'
EMBEDDING = ROOT / '.runtime/rd-agent-embedding'
CONFIG = DIRECTORY / 'research.yaml'
FIELDS = ('open', 'close', 'high', 'low', 'volume', 'factor')
CORE_METHODS = ('autoquant', 'rd_agent')
METHODS = (*CORE_METHODS, 'vanilla_llm', 'deepseek_backtest')
SEED, THREADS, WORKERS = 42, 12, 2


def add_backend_path():
    path = str(ROOT / 'backend')
    if path not in sys.path:
        sys.path.insert(0, path)


def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig')) if path.is_file() else {}


def write(path, value):
    temporary = path.with_name(f'.{path.name}.{uuid4().hex}.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False, default=str) + '\n',
                         encoding='utf-8')
    try:
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def sha(value):
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)
    return hashlib.sha256(raw.encode('utf-8')).hexdigest()


def public_task(task):
    return {key: task[key] for key in ('task_id', 'input', 'allowed_fields')}


def reference_module(split):
    name = 'formal_seed_factors' if split == 'formal' else 'seed_factors'
    return import_module(f'{__package__}.references.{name}')
