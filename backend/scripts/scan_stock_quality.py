"""Inspect raw Qlib field files for completely observed stock/date windows."""
import json
from pathlib import Path
import numpy as np

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.core.config import STOCK_DATA_ROOT, STATE_ROOT

features = STOCK_DATA_ROOT / 'features'
calendar = np.array((STOCK_DATA_ROOT / 'qlib_cn/calendars/day.txt').read_text().splitlines())
fields = [item['name'] for item in json.loads((features / 'catalog.json').read_text(encoding='utf-8'))]
positive_fields = {'open','high','low','close','volume','factor','total_share','float_share','free_share'}
universe = []
for row in (STOCK_DATA_ROOT / 'qlib_cn/instruments/all.txt').read_text().splitlines():
    code, start, end = row.split('\t')[:3]
    if (code.startswith('SH6') or code.startswith('SZ0') or code.startswith('SZ3')) and len(code) == 8:
        universe.append((code, start, end))
windows = [('2012-01-01','2019-04-26'),('2013-01-01','2019-04-26'),('2014-01-01','2019-04-26'),('2015-01-01','2019-04-26'),('2016-01-01','2019-04-26'),('2017-01-01','2019-04-26'),('2018-01-01','2019-04-26'),('2019-05-01','2020-09-25'),('2020-01-01','2020-09-25')]
results = {w: [] for w in windows}
longest = []
masks = {}
eligible = 0
for code, listing_start, listing_end in universe:
    paths = [features / (f + '.day') / (code.lower() + '.bin') for f in fields]
    if not all(p.is_file() for p in paths): continue
    eligible += 1
    valid = (calendar >= listing_start) & (calendar <= listing_end)
    for f, path in zip(fields, paths):
        raw = np.fromfile(path, dtype='<f4')
        if len(raw) < 2 or not np.isfinite(raw[0]): valid[:] = False; break
        start = int(raw[0]); left=max(0,start); right=min(len(calendar),start + len(raw)-1)
        field_valid=np.zeros(len(calendar),dtype=bool)
        if right > left:
            values=raw[1 + left - start : 1 + right - start]
            ok=np.isfinite(values)
            if f in positive_fields: ok &= values > 0
            field_valid[left:right]=ok
        valid &= field_valid
    for w in windows:
        mask=(calendar>=w[0]) & (calendar<=w[1])
        if mask.any() and valid[mask].all(): results[w].append(code)
    masks[code] = valid
    changes=np.diff(np.r_[False,valid,False].astype(np.int8))
    starts=np.flatnonzero(changes==1); ends=np.flatnonzero(changes==-1)-1
    if len(starts):
        i=np.argmax(ends-starts)
        longest.append((int(ends[i]-starts[i]+1),code,str(calendar[starts[i]]),str(calendar[ends[i]])))
print('Fields:', ', '.join(fields))
print('Stocks with all field files:', eligible)
for w, codes in results.items(): print('Window:', *w, 'count:', len(codes), 'sample:', ','.join(codes[:8]))
print('Longest continuous runs:', sorted(longest,reverse=True)[:8])
(STATE_ROOT / 'maintenance').mkdir(parents=True, exist_ok=True)
np.savez_compressed(STATE_ROOT/'maintenance/stock_quality_masks.npz', calendar=calendar, **masks)
