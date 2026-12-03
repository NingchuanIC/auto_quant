"""Independent Seed Factor definitions. Load only in the evaluation process."""

import numpy as np
import pandas as pd


def divide(numerator, denominator):
    return numerator.div(denominator.where(denominator > 0))


def averages(series, window):
    return series.rolling(window, min_periods=window).mean()


def returns(close, window):
    return divide(close, close.shift(window)).sub(1)


def volatility(close):
    return returns(close, 1).rolling(20, min_periods=20).std(ddof=1)


def d001(close, volume):
    average_volume = averages(volume, 20)
    difference = returns(close, 60) - returns(average_volume, 60)
    trend = returns(close, 20)
    sigma = volatility(close)
    fast, slow = averages(volume, 5), averages(volume, 60)
    magnitude = divide(fast, slow)
    valid = (np.isfinite(difference) & np.isfinite(trend) & np.isfinite(sigma)
             & np.isfinite(magnitude))
    special = trend.lt(0) & fast.gt(slow)
    return difference.mul(sigma).where(~special, -difference.mul(magnitude)).where(valid)


def d002(close, volume):
    momentum = returns(close, 20) - returns(close, 60)
    volume_ratio = divide(averages(volume, 5), averages(volume, 40))
    return divide(momentum.mul(np.log(volume_ratio.where(volume_ratio > 0))), volatility(close))


def d003(close, volume):
    # Qlib's rolling standard deviation uses ddof=1 and a partial leading window.
    return volume.rolling(5, min_periods=1).std(ddof=1).div(volume + 1e-12)


REFERENCES = {'D001': d001, 'D002': d002, 'D003': d003}


def calculate(task, panel):
    """Evaluate independently for each instrument over trading sessions."""
    formula = REFERENCES[task]
    if set(panel.index.names) != {'datetime', 'instrument'} or not panel.index.is_unique:
        raise ValueError('Seed reference requires unique datetime and instrument keys.')
    quotes = (panel[['$close', '$volume']].astype('float64')
              .reorder_levels(['datetime', 'instrument']).replace([np.inf, -np.inf], np.nan))
    values = [
        formula(group['$close'], group['$volume'])
        for _, group in quotes.sort_index().groupby(level='instrument', sort=False)
    ]
    result = pd.concat(values).sort_index().replace([np.inf, -np.inf], np.nan)
    if task != 'D003':
        result = result.fillna(0.0)
    return result.rename('seed_' + task.lower())
