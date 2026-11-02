"""Field registry shared by validation, preparation and hypothesis prompts."""
import json
import re
from pathlib import Path

FEATURE_ROOT = Path(__file__).resolve().parents[4] / 'data' / 'features'
CATALOG = FEATURE_ROOT / 'catalog.json'


def load_catalog():
    if not CATALOG.is_file():
        return []
    entries = json.loads(CATALOG.read_text(encoding='utf-8'))
    if not isinstance(entries, list): raise ValueError('特征目录配置无效')
    result = []
    names = set()
    for entry in entries:
        name = entry['name']
        if not isinstance(name, str) or not re.fullmatch(r'[a-z][a-z0-9_]*', name) or name in names:
            raise ValueError('特征名称无效或重复')
        if not isinstance(entry.get('aliases', []), list) or not all(isinstance(a, str) for a in entry.get('aliases', [])):
            raise ValueError('特征别名无效')
        names.add(name)
        result.append(entry)
    return result


def available_fields():
    return {'$' + item['name'] for item in load_catalog()}


def list_available_features():
    result = []
    for item in load_catalog():
        if not any((FEATURE_ROOT / (item['name'] + '.day')).glob('*.bin')):
            continue
        aliases = item.get('aliases', [])
        result.append({'name': item['name'], 'label': aliases[0] if aliases else item['name'],
                       'description': item.get('description') or '暂无描述',
                       'source': item.get('source') or '未指定'})
    return result


def feature_guidance():
    path = FEATURE_ROOT / 'FEATURES.md'
    return path.read_text(encoding='utf-8') if path.is_file() else ''
