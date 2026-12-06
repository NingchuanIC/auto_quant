"""Independent pandas implementations of the frozen F001–F027 Seeds."""

import numpy as np
import pandas as pd


FIELDS = ['$open', '$high', '$low', '$close', '$volume']
NATIVE_ALPHA20 = {'F023': 'CORD10', 'F024': 'CORD5', 'F025': 'VSTD5'}


def finite(series):
    return series.where(np.isfinite(series))


def div(numerator, denominator):
    return finite(finite(numerator).div(finite(denominator).where(denominator > 0)))


def growth(series, days):
    return div(series, series.shift(days)) - 1


def roll(series, n):
    return finite(series).rolling(n, min_periods=n)


def ma(series, n):
    return roll(series, n).mean()


def sd(series, n):
    return roll(series, n).std(ddof=1)


def total(series, n):
    return roll(series, n).sum()


def corr(left, right, n):
    return roll(left, n).corr(finite(right)).where(sd(left, n).gt(0) & sd(right, n).gt(0))


def choose(test, yes, no, *inputs):
    result = yes.where(test, no)
    for series in inputs:
        result = result.where(np.isfinite(series))
    return result


class Quotes:
    def __init__(self, frame):
        self.o, self.h, self.l, self.c, self.v = (frame[field] for field in FIELDS)
        self.r = growth(self.c, 1)

    def ret(self, n):
        return growth(self.c, n)

    def illiquidity(self):
        return div(self.r.abs(), self.c * self.v)


def f001(q):
    return div(q.ret(20) - q.ret(60), sd(q.r, 20)) * div(ma(q.c, 20), ma(q.c, 60))


def f002(q):
    recent = q.ret(20)
    positive = q.r.gt(0).astype(float).where(q.r.notna())
    return (recent - recent.shift(20)) * (total(positive, 20) / 20)


def f003(q):
    low, high = roll(q.l, 60).min(), roll(q.h, 60).max()
    return q.ret(60) * (div(q.c - low, high - low) - 0.5)


def f004(q):
    r10, r20, r60 = (q.ret(n) for n in (10, 20, 60))
    return div((r10 + r20 + r60) / 3, ma(q.r.abs(), 20)) * (np.sign(r20) * np.sign(r60))


def f005(q):
    return div(div(ma(q.v, 5), ma(q.v, 60)) - 1, div(sd(q.v, 20), ma(q.v, 20)))


def f006(q):
    return -growth(ma(q.illiquidity(), 20), 20)


def f007(q):
    short, medium, long = (ma(q.v, n) for n in (10, 30, 90))
    return (div(short, medium) - div(medium, long)) * div(sd(q.v, 60), ma(q.v, 60))


def f008(q):
    short, long = (div(roll(q.v, n).max(), total(q.v, n)) for n in (20, 60))
    return (short - long) * div(ma(q.v, 5), ma(q.v, 20))


def f009(q):
    return div(q.ret(20), np.sqrt(ma(q.r.clip(upper=0).pow(2), 20)))


def f010(q):
    return -q.ret(60) * (div(sd(q.r, 20), sd(q.r, 60)) - 1)


def f011(q):
    amplitude = div(q.h - q.l, q.c.shift(1))
    return div(-q.ret(5), ma(amplitude, 20)) * div(sd(amplitude, 20), sd(amplitude, 60))


def f012(q):
    overnight = div(q.o, q.c.shift(1)) - 1
    intraday = div(q.c, q.o) - 1
    return div(ma(overnight, 20) - ma(intraday, 20), sd(q.r, 60))


def f013(q):
    difference = q.ret(20) - growth(ma(q.v, 20), 20)
    return -difference * corr(q.r, growth(q.v, 1), 60)


def f014(q):
    weighted = div(total(q.r * q.v, 20), total(q.v, 20))
    return div(weighted - ma(q.r, 20), sd(q.r, 20))


def f015(q):
    a = q.illiquidity()
    return div(q.ret(60) * div(ma(a, 60), ma(a, 20)), sd(q.r, 20))


def f016(q):
    weighted = div(total(q.c * q.v, 20), total(q.v, 20))
    displacement = (div(q.c, weighted) - 1) * div(ma(q.v, 5), ma(q.v, 60))
    return div(displacement, sd(q.r, 20))


def f017(q):
    signed = np.sign(q.r) * q.v
    short, long = (div(total(signed, n), total(q.v, n)) for n in (20, 60))
    return (short - long) * q.ret(20)


def f018(q):
    difference = q.ret(20) - q.ret(60)
    fast, slow = ma(q.v, 5), ma(q.v, 60)
    return choose(fast.gt(slow), difference * div(fast, slow), div(difference, sd(q.r, 20)),
                  fast, slow, difference)


def f019(q):
    trend, recent = q.ret(20), q.ret(5)
    return choose(trend.gt(0), -recent * div(ma(q.v, 5), ma(q.v, 20)), recent * sd(q.r, 20),
                  trend, recent)


def f020(q):
    short, long = sd(q.r, 20), sd(q.r, 60)
    return choose(short.gt(long), div(-q.ret(5), short), div(q.ret(60), long), short, long)


def f021(q):
    correlation = corr(q.r, growth(q.v, 1), 20)
    trend, fast, slow = q.ret(20), ma(q.v, 5), ma(q.v, 60)
    return choose(trend.lt(0) & fast.gt(slow), -correlation * div(fast, slow), correlation * trend,
                  trend, fast, slow, correlation)


def f022(q):
    drawdown = div(q.c, roll(q.c, 60).max()) - 1
    fast, slow = ma(q.v, 5), ma(q.v, 20)
    return choose(drawdown.lt(-0.10) & fast.gt(slow), -drawdown * div(fast, slow),
                  (q.ret(20) - q.ret(60)) * sd(q.r, 20), drawdown, fast, slow)


def native_cord(q, n):
    # Qlib operates on float32 quote fields before its pandas rolling reductions.
    close, volume = q.c.astype('float32'), q.v.astype('float32')
    relative_close = close / close.shift(1)
    with np.errstate(divide='ignore', invalid='ignore'):
        log_relative_volume = np.log(volume / volume.shift(1) + np.float32(1))
    left = relative_close.rolling(n, min_periods=1)
    right = log_relative_volume.rolling(n, min_periods=1)
    small_variance = left.std(ddof=1).abs().le(2e-5) | right.std(ddof=1).abs().le(2e-5)
    return left.corr(log_relative_volume).mask(small_variance)


def f023(q):
    return native_cord(q, 10)


def f024(q):
    return native_cord(q, 5)


def native_vstd5(q):
    volume = q.v.astype('float32')
    return volume.rolling(5, min_periods=1).std(ddof=1) / (volume + 1e-12)


def f025(q):
    return 2 * native_vstd5(q)


def f026(q):
    full = q.c.rolling(21, min_periods=21).count().eq(21)
    return native_vstd5(q) + 0.000001 * q.ret(20).where(full).fillna(0)


def f027(q):
    return q.c.notna().astype(float)


REFERENCES = {f'F{i:03d}': fn for i, fn in enumerate((
    f001, f002, f003, f004, f005, f006, f007, f008, f009, f010, f011, f012, f013, f014, f015,
    f016, f017, f018, f019, f020, f021, f022, f023, f024, f025, f026, f027,
), start=1)}


def calculate(task, panel):
    """Input is the evaluator's full daily calendar crossed with instruments."""
    if set(panel.index.names) != {'datetime', 'instrument'} or not panel.index.is_unique:
        raise ValueError('Seed reference requires unique datetime and instrument keys.')
    quotes = panel[FIELDS].astype('float64').reorder_levels(['datetime', 'instrument']).sort_index()
    quotes = quotes.replace([np.inf, -np.inf], np.nan)
    formula = REFERENCES[task]
    values = [formula(Quotes(group)) for _, group in quotes.groupby(level='instrument', sort=False)]
    result = finite(pd.concat(values).sort_index()) if values else pd.Series(index=quotes.index, dtype=float)
    if task not in {'F023', 'F024', 'F025', 'F026'}:
        result = result.fillna(0)
    return result.rename('seed_' + task.lower())
