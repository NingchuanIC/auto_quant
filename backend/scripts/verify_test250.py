"""Read-only full field/day verification for the local stock demo pool."""
import json
from pathlib import Path
import numpy as np

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.core.config import STOCK_DATA_ROOT

FEATURES = STOCK_DATA_ROOT / 'features'
INSTRUMENTS = STOCK_DATA_ROOT / 'qlib_cn' / 'instruments'
calendar = np.array((STOCK_DATA_ROOT/'qlib_cn/calendars/day.txt').read_text().splitlines())
manifest = json.loads((INSTRUMENTS/'test250_manifest.json').read_text(encoding='utf-8'))
rows = [line.split('\t') for line in (INSTRUMENTS/'test250.txt').read_text().splitlines()]
codes = [row[0] for row in rows]
assert len(codes)==250 and len(set(codes))==250, '测试池必须包含250个不同标的'
assert all(row[1:] == [manifest['coverage_start'], manifest['coverage_end']] for row in rows)
assert {x['instrument'] for x in manifest['instruments']} == set(codes)
fields = [f['name'] for f in json.loads((FEATURES/'catalog.json').read_text(encoding='utf-8'))]
assert fields == manifest['field_names'], '字段目录已变化，必须重新核对'
start, end = map(int, np.searchsorted(calendar, [manifest['coverage_start'],manifest['coverage_end']]))
assert calendar[start] == manifest['coverage_start'] and calendar[end] == manifest['coverage_end']
assert end-start+1 == manifest['trading_days']
assert np.searchsorted(calendar, manifest['defaults']['train_start'])-start >= 60
positive = {'open','high','low','close','volume','factor','total_share','float_share','free_share'}
zeros = dict.fromkeys(fields, 0)
for code in codes:
    for field in fields:
        path = FEATURES/(field+'.day')/(code.lower()+'.bin')
        if not path.is_file(): raise AssertionError(f'缺少字段文件：{code} ${field}')
        raw = np.fromfile(path,dtype='<f4')
        assert len(raw)>1 and np.isfinite(raw[0]), f'字段文件无效：{code} ${field}'
        offset = int(raw[0])
        if start < offset or end-offset+1 > len(raw)-1: raise AssertionError(f'日期范围不足：{code} ${field}')
        values = raw[1+start-offset:2+end-offset]
        assert len(values)==end-start+1 and np.isfinite(values).all(), f'字段缺失：{code} ${field}'
        if field in positive: assert (values>0).all(), f'字段含非正值：{code} ${field}'
        zeros[field] += int((values==0).sum())
print(f'通过：{len(codes)} 个标的、{len(fields)} 个字段、{end-start+1} 个交易日，缺失或非有限值为 0。')
print('有合法零值的字段：' + ', '.join(f'{k}={v}' for k,v in zeros.items() if v))
