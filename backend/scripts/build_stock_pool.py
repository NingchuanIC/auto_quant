"""Choose a fixed 250-stock demo pool from audited field/day masks."""
import json
from pathlib import Path
import numpy as np

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.core.config import STOCK_DATA_ROOT, STATE_ROOT

feature_root = STOCK_DATA_ROOT / 'features'
npz = np.load(STATE_ROOT / 'maintenance/stock_quality_masks.npz')
calendar = npz['calendar']
coverage_start, coverage_end = '2017-07-03', '2019-04-26'
train_start, train_end = '2017-09-25', '2018-06-29'
valid_start, valid_end = '2018-07-02', '2018-09-28'
test_start, test_end = '2018-10-08', coverage_end
start, end = map(int, np.searchsorted(calendar, [coverage_start, coverage_end]))
train_left, train_right = map(int, np.searchsorted(calendar, [train_start, train_end]))
assert calendar[start] == coverage_start and calendar[end] == coverage_end and train_left-start >= 60
fields = [x['name'] for x in json.loads((feature_root/'catalog.json').read_text(encoding='utf-8'))]

def members(name):
    result = set()
    for line in (STOCK_DATA_ROOT/'qlib_cn/instruments'/f'{name}.txt').read_text().splitlines():
        code, first, last = line.split('\t')[:3]
        if first <= coverage_end and last >= coverage_start: result.add(code)
    return result

csi300, csi500 = members('csi300'), members('csi500')
groups = {(exchange,index): [] for exchange in ('SH','SZ') for index in ('csi300','csi500','other')}
for code in npz.files:
    if code == 'calendar' or not npz[code][start:end+1].all(): continue
    index = 'csi300' if code in csi300 else 'csi500' if code in csi500 else 'other'
    raw = np.fromfile(feature_root/'float_share.day'/(code.lower()+'.bin'), dtype='<f4')
    offset = int(raw[0]); values = raw[1+train_left-offset:2+train_right-offset]
    assert len(values) == train_right-train_left+1 and np.isfinite(values).all()
    groups[(code[:2],index)].append((float(np.median(values)), code, index))

selected = []
for exchange,index,count in (('SH','csi300',26),('SH','csi500',92),('SH','other',7),('SZ','csi300',49),('SZ','csi500',76)):
    candidates=sorted(groups[(exchange,index)])
    if len(candidates)<count: raise RuntimeError(f'Not enough candidates: {exchange} {index}')
    selected.extend(candidates[int(i)] for i in np.linspace(0,len(candidates)-1,count).round())
selected.sort(key=lambda item:item[1])
assert len(selected)==250 and len({code for _,code,_ in selected})==250
pool = STOCK_DATA_ROOT/'qlib_cn/instruments/test250.txt'
manifest = STOCK_DATA_ROOT/'qlib_cn/instruments/test250_manifest.json'
if pool.exists() or manifest.exists(): raise SystemExit('Existing test250 files found; refusing to overwrite.')
records=[]; zeros={f:0 for f in fields}
for median_float,code,index in selected:
    assert npz[code][start:end+1].all()
    for field in fields:
        raw=np.fromfile(feature_root/(field+'.day')/(code.lower()+'.bin'),dtype='<f4')
        offset=int(raw[0]); values=raw[1+start-offset:2+end-offset]
        assert len(values)==end-start+1 and np.isfinite(values).all(),(code,field)
        zeros[field]+=int((values==0).sum())
    records.append({'instrument':code,'selection_group':index,'median_training_float_share_wan_shares':median_float})
pool.write_text(''.join(f'{row["instrument"]}\t{coverage_start}\t{coverage_end}\n' for row in records),encoding='utf-8')
manifest.write_text(json.dumps({'name':'测试250','asset_type':'stock','selection':'16 fields finite; positive price/volume/factor/share; 125 per exchange; historically in CSI300 or CSI500 where available; stratified by training-period float_share; fixed retrospectively selected pool',
    'coverage_start':coverage_start,'coverage_end':coverage_end,'trading_days':end-start+1,'field_names':fields,'instruments':records,'zero_counts':zeros,
    'defaults':{'train_start':train_start,'train_end':train_end,'valid_start':valid_start,'valid_end':valid_end,'test_start':test_start,'test_end':test_end},
    'limitations':['Retrospective selection entails survivorship and data completeness selection bias.','No industry classification used.','Zero values are retained; arbitrary expressions can still divide by zero.','Warm-up checks cover 60 trading days, not every possible expression window.']},ensure_ascii=False,indent=2),encoding='utf-8')
print('Candidates:',{str(k):len(v) for k,v in groups.items()})
print('Selected:',len(records),'trading_days:',end-start+1,'field_values:',len(records)*len(fields)*(end-start+1))
print('Zero counts:',{k:v for k,v in zeros.items() if v})
