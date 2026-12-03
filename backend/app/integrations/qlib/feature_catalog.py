"""Field registry shared by validation, preparation and hypothesis prompts."""
import json
import os
import re
from app.core.config import STOCK_DATA_ROOT, FUTURE_DATA_ROOT

NATIVE_STOCK_ROOT = STOCK_DATA_ROOT / 'qlib_cn' / 'features'
FEATURE_ROOT = NATIVE_STOCK_ROOT if (NATIVE_STOCK_ROOT / 'sh000300/close.day.bin').is_file() else STOCK_DATA_ROOT / 'features'
CATALOG = FEATURE_ROOT / 'catalog.json'
FUTURE_FEATURE_ROOT = FUTURE_DATA_ROOT / 'features'


def load_catalog(asset_type='stock'):
    catalog = CATALOG if asset_type == 'stock' else FUTURE_FEATURE_ROOT / 'catalog.json'
    if asset_type not in ('stock', 'future'): raise ValueError('不支持的研究类型')
    if not catalog.is_file():
        return []
    entries = json.loads(catalog.read_text(encoding='utf-8'))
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
    allowed = os.environ.get('AUTOQUANT_HEADLESS_FIELDS')
    if allowed is None:
        return result
    names = set(allowed.split(','))
    return [item for item in result if item['name'] in names]


def available_fields(asset_type='stock'):
    return {'$' + item['name'] for item in load_catalog(asset_type)}


def list_available_features(asset_type='stock'):
    result = []
    root = FEATURE_ROOT if asset_type == 'stock' else FUTURE_FEATURE_ROOT
    for item in load_catalog(asset_type):
        if not ((root / 'sh000300' / (item['name'] + '.day.bin')).is_file()
                or any((root / (item['name'] + '.day')).glob('*.bin'))):
            continue
        aliases = item.get('aliases', [])
        result.append({'name': item['name'], 'label': aliases[0] if aliases else item['name'],
                       'description': item.get('description') or '暂无描述',
                       'source': item.get('source') or '未指定'})
    return result


def feature_guidance(asset_type='stock'):
    if os.environ.get('AUTOQUANT_HEADLESS_FIELDS') is not None:
        return '\n'.join(f"${item['name']}: {item.get('description', '')}" for item in load_catalog(asset_type))
    path = (FEATURE_ROOT if asset_type == 'stock' else FUTURE_FEATURE_ROOT) / 'FEATURES.md'
    return path.read_text(encoding='utf-8') if path.is_file() else ''
