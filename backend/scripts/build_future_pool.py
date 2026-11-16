"""Build a small point-in-time futures universe without modifying source data.

Selection for each exchange session uses the previous session's open interest.
The output is a Qlib instrument file plus an auditable daily selection CSV.
"""
from pathlib import Path
import json
import pandas as pd

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.core.config import FUTURE_DATA_ROOT

DATA = FUTURE_DATA_ROOT
# Fixed development sample chosen by product, not by subsequent performance.
PRODUCTS = {'CFFEX': ['IF', 'IC'], 'DCE': ['M', 'I'], 'CZCE': ['SR', 'TA'],
            'SHFE': ['RB', 'CU'], 'INE': ['SC'], 'GFEX': ['SI']}


def build():
    contracts = pd.read_parquet(DATA / 'contracts.parquet')
    contracts = contracts[contracts.apply(lambda x: x['fut_code'] in PRODUCTS.get(x['exchange'], []), axis=1)]
    contracts = contracts[['ts_code', 'qlib_instrument', 'exchange', 'fut_code', 'delist_date']].drop_duplicates('ts_code')
    selected = []
    for exchange, products in PRODUCTS.items():
        metadata = contracts[contracts.exchange == exchange]
        chunks = []
        for path in sorted((DATA / 'raw' / 'daily').glob(exchange.lower() + '_*.parquet')):
            frame = pd.read_parquet(path, columns=['ts_code', 'trade_date', 'oi'])
            frame = frame.merge(metadata, on='ts_code', how='inner', validate='many_to_one')
            chunks.append(frame)
        if not chunks:
            continue
        bars = pd.concat(chunks, ignore_index=True)
        bars['oi'] = pd.to_numeric(bars.oi, errors='coerce')
        bars = bars[bars.oi > 0].copy()
        calendar = pd.read_parquet(DATA / 'raw' / 'calendars' / (exchange.lower() + '.parquet'))
        days = sorted(calendar.loc[calendar.is_open.astype(str) == '1', 'cal_date'].astype(str).unique())
        next_day = dict(zip(days[:-1], days[1:]))
        bars['date'] = bars.trade_date.astype(str).map(next_day)
        bars = bars[bars.date.notna() & (bars.date <= bars.delist_date.astype(str))].copy()
        bars.sort_values(['date', 'fut_code', 'oi', 'ts_code'], ascending=[True, True, False, True], inplace=True)
        bars = bars.drop_duplicates(['date', 'fut_code'], keep='first')
        selected.append(bars[['date', 'trade_date', 'exchange', 'fut_code', 'ts_code', 'qlib_instrument', 'oi']])
    if not selected:
        raise RuntimeError('未找到符合条件的期货数据')
    rows = pd.concat(selected, ignore_index=True).sort_values(['date', 'exchange', 'fut_code'])
    rows.rename(columns={'trade_date': 'selection_date', 'oi': 'previous_open_interest'}, inplace=True)
    output = DATA / 'development_pool'
    output.mkdir(exist_ok=True)
    rows.to_csv(output / 'main_dev_daily.csv', index=False, encoding='utf-8')
    # Merge consecutive dates on the union calendar without filling closed-day gaps.
    calendar = (DATA / 'qlib_cn' / 'calendars' / 'day.txt').read_text(encoding='utf-8').splitlines()
    positions = {day.replace('-', ''): i for i, day in enumerate(calendar)}
    instrument_file = DATA / 'qlib_cn' / 'instruments' / 'main_dev.txt'
    temporary = instrument_file.with_suffix('.tmp')
    with temporary.open('w', encoding='utf-8', newline='\n') as f:
        for instrument, group in rows.groupby('qlib_instrument', sort=True):
            indices = sorted(positions[day] for day in group.date)
            start = previous = indices[0]
            for index in indices[1:] + [None]:
                if index is not None and index == previous + 1:
                    previous = index
                    continue
                f.write(f'{instrument}\t{calendar[start]}\t{calendar[previous]}\n')
                start = previous = index
    temporary.replace(instrument_file)
    summary = {'selection': 'previous_exchange_session_open_interest', 'products': PRODUCTS,
               'rows': len(rows), 'contracts': int(rows.qlib_instrument.nunique()),
               'start': str(rows.date.min()), 'end': str(rows.date.max()),
               'note': '开发样本；未按未来行情过滤。逐日成分不代表连续合约，也不包含期货真实交易规则。'}
    (output / 'main_dev_manifest.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == '__main__':
    build()
