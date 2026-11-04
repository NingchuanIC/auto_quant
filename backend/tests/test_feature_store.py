from pathlib import Path
import numpy as np
import pytest
from app.integrations.qlib.feature_store import FieldFirstFeatureStorage
from app.integrations.qlib import feature_catalog
from app.integrations.qlib.expressions import validate_expression, UnsafeExpression


def test_field_first_reads_native_qlib_binary(tmp_path):
    folder = tmp_path / 'close.day'
    folder.mkdir()
    np.array([3, 10, 11, 12], dtype='<f').tofile(folder / 'sh600000.bin')
    store = FieldFirstFeatureStorage('SH600000', 'close', 'day', feature_root=str(tmp_path))
    assert store[3:6].tolist() == [10, 11, 12]


def test_catalog_extends_expression_allowlist_and_rejects_bad_names(tmp_path, monkeypatch):
    catalog = tmp_path / 'catalog.json'
    monkeypatch.setattr(feature_catalog, 'CATALOG', catalog)
    catalog.write_text('[{"name":"custom_field","aliases":["新字段"]}]', encoding='utf-8')
    assert validate_expression('$custom_field / Ref($custom_field, 2)')
    with pytest.raises(UnsafeExpression): validate_expression('$custom_field + __import__(1)')
    catalog.write_text('[{"name":"../unsafe","aliases":[]}]', encoding='utf-8')
    with pytest.raises(ValueError): feature_catalog.load_catalog()


def test_feature_catalog_only_lists_available_fields(tmp_path, monkeypatch):
    from app.integrations.qlib import feature_catalog
    import json
    catalog = tmp_path / 'catalog.json'
    catalog.write_text(json.dumps([
        {'name':'close','aliases':['收盘价'],'description':'收盘数据','source':'Qlib'},
        {'name':'missing','aliases':['缺失字段'],'description':'不可用','source':'Qlib'}
    ], ensure_ascii=False), encoding='utf-8')
    (tmp_path / 'close.day').mkdir()
    (tmp_path / 'close.day' / 'sh600000.bin').write_bytes(b'data')
    monkeypatch.setattr(feature_catalog, 'CATALOG', catalog)
    monkeypatch.setattr(feature_catalog, 'FEATURE_ROOT', tmp_path)
    assert feature_catalog.list_available_features() == [{'name':'close','label':'收盘价','description':'收盘数据','source':'Qlib'}]


def test_stock_and_future_catalogs_are_independent(tmp_path, monkeypatch):
    stock = tmp_path / 'stock'
    future = tmp_path / 'future'
    for root, name in ((stock, 'stock_only'), (future, 'future_only')):
        root.mkdir()
        (root / 'catalog.json').write_text('[{"name":"' + name + '"}]', encoding='utf-8')
        (root / (name + '.day')).mkdir()
        (root / (name + '.day') / 'sample.bin').write_bytes(b'data')
    monkeypatch.setattr(feature_catalog, 'FEATURE_ROOT', stock)
    monkeypatch.setattr(feature_catalog, 'CATALOG', stock / 'catalog.json')
    monkeypatch.setattr(feature_catalog, 'FUTURE_FEATURE_ROOT', future)
    assert feature_catalog.available_fields('stock') == {'$stock_only'}
    assert feature_catalog.available_fields('future') == {'$future_only'}
    assert [item['name'] for item in feature_catalog.list_available_features('future')] == ['future_only']
    assert validate_expression('$future_only', 'future') == '$future_only'
    with pytest.raises(UnsafeExpression):
        validate_expression('$future_only', 'stock')
    with pytest.raises(UnsafeExpression):
        validate_expression('$stock_only', 'future')
    with pytest.raises(ValueError):
        feature_catalog.load_catalog('other')


def test_future_settings_cannot_mix_stock_universe_or_fixed_list():
    from pydantic import ValidationError
    from app.modules.preparation.contracts import PreparationSettings
    assert PreparationSettings(asset_type='future', market='main_dev').asset_type == 'future'
    with pytest.raises(ValidationError):
        PreparationSettings(asset_type='future', market='csi300')
    with pytest.raises(ValidationError):
        PreparationSettings(asset_type='stock', market='main_dev')
    with pytest.raises(ValidationError):
        PreparationSettings(asset_type='future', market='main_dev', instrument_limit=5)
