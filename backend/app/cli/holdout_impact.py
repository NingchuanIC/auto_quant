"""Check the trusted local Recorder for exposure to independently audited listing-day gaps."""

from bisect import bisect_left
import math
import pickle

import pandas as pd


def audit_holdout_positions(output, result, rows):
    recorder = output / 'mlruns' / result['experiment_id'] / result['recorder_id'] / 'artifacts/portfolio_analysis'
    with (recorder / 'positions_normal_1day.pkl').open('rb') as stream:
        positions = pickle.load(stream)
    with (recorder / 'indicators_normal_1day_obj.pkl').open('rb') as stream:
        indicators = pickle.load(stream).order_indicator_his
    days = sorted(positions)
    exposure = []
    for symbol, date in rows:
        day = pd.Timestamp(date)
        if day not in positions:
            raise ValueError(f'Holdout portfolio does not cover the audited date {date}')
        index = bisect_left(days, day)
        current = float(positions[day].position.get(symbol, {}).get('amount', 0))
        previous = float(positions[days[index - 1]].position.get(symbol, {}).get('amount', 0)) if index else 0
        filled = 0
        if day in indicators:
            deals = indicators[day].get_index_data('deal_amount')
            filled = float(dict(zip(deals.index.tolist(), deals.data)).get(symbol, 0))
        if current or previous or (math.isfinite(filled) and filled):
            exposure.append({'symbol': symbol, 'date': date, 'prior': previous, 'held': current, 'filled': filled})
    return {'checked_rows': len(rows), 'portfolio_days': len(days), 'exposure': exposure}
