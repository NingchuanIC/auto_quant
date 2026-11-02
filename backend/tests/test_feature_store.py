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
