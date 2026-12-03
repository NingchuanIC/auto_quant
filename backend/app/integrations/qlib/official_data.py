"""Read-only readiness checks for the pinned daily Qlib workflows."""

import hashlib
import re
from pathlib import Path

import numpy as np
import pandas as pd

FEATURE_FIELDS = ('open', 'high', 'low', 'close', 'vwap', 'volume')
EXCHANGE_FIELDS = ('close', 'change', 'factor', 'volume')
LOOKBACK, LABEL_HORIZON = 60, 2


def locate_dataset(root, layout):
    root = Path(root).resolve()
    field_provider = root / 'qlib_cn' if (root / 'qlib_cn/calendars/day.txt').is_file() else root
    field_first = (root / 'features/close.day').is_dir() and (field_provider / 'calendars/day.txt').is_file()
    native = ((root / 'calendars/day.txt').is_file() and
              (root / 'features/sh000300/close.day.bin').is_file())
    if layout == 'auto':
        if native and field_first:
            raise ValueError('Both Qlib layouts are present. Specify --layout.')
        layout = 'field-first' if field_first else 'native'
    return (field_provider if layout == 'field-first' else root), root / 'features', layout


def inspect_dataset(root, config, *, layout='auto', source='unspecified', data_version=None,
                    lookback=LOOKBACK, mode='strict'):
    provider, features, layout = locate_dataset(root, layout)
    errors, warnings = [], []
    files = {}
    missing_files = []
    invalid_files = []
    audited = {'membership_outside_exchange': [], 'missing_change_with_close': []}
    compatibility_errors = []
    header = {'provider_uri': str(provider), 'feature_root': str(features), 'layout': layout,
              'source_declaration': source, 'version_declaration': data_version, 'source_verified': False,
              'adjustment': 'factor presence and positivity checked; adjustment method requires provenance',
              'readiness_mode': mode}

    def finish(**details):
        if missing_files:
            errors.append(f'{len(missing_files)} required feature files are missing')
        if invalid_files:
            errors.append(f'{len(invalid_files)} files have invalid headers, values or calendar offsets')
        fingerprint = hashlib.sha256()
        for name, digest in sorted(files.items()):
            fingerprint.update(f'{name} {digest}\n'.encode())
        digest = fingerprint.hexdigest()
        exception = None
        if mode == 'qlib_native_compatible':
            from .community_snapshot import accepted_exception

            backtest = config['port_analysis_config']['backtest']
            window = (config['market'], config['benchmark'], str(backtest['start_time']), str(backtest['end_time']))
            exception = accepted_exception(provider, source, data_version, digest, audited, window=window)
            if exception:
                warnings.extend(compatibility_errors)
            else:
                errors.append('No audited compatibility exception matches this dataset and anomaly set')
        if not exception:
            errors.extend(compatibility_errors)
        return {**header, **details, 'ready': not errors, 'errors': errors, 'warnings': warnings,
                'missing_files': missing_files, 'invalid_files': invalid_files,
                'files_hashed': len(files), 'sha256': digest, 'audited_anomalies': audited,
                'compatibility_exception': exception}

    def read(path, key):
        data = path.read_bytes()
        files[key] = hashlib.sha256(data).hexdigest()
        return data

    try:
        def calendar(name):
            path = provider / 'calendars' / f'{name}.txt'
            days = pd.DatetimeIndex(pd.to_datetime(
                read(path, f'calendars/{name}').decode().splitlines(), format='%Y-%m-%d'))
            if days.empty or days.hasnans or not days.is_unique or not days.is_monotonic_increasing:
                raise ValueError(f'{path} must contain unique ascending dates')
            return days

        days = calendar('day')
        future = calendar('day_future') if (provider / 'calendars/day_future.txt').is_file() else None

        def membership(market):
            spans = {}
            path = provider / 'instruments' / f'{market}.txt'
            for line in read(path, f'instruments/{market}').decode().splitlines():
                code, start, end = line.split('\t')
                start, end = pd.Timestamp(start), pd.Timestamp(end)
                if (not re.fullmatch(r'[A-Za-z0-9_-]+', code) or pd.isna(start) or pd.isna(end) or start > end
                        or start.tz is not None or end.tz is not None):
                    raise ValueError(f'Invalid membership row in {path}')
                spans.setdefault(code, []).append((start, end))
            return spans

        market, universe = membership(config['market']), membership('all')
    except (OSError, ValueError) as exc:
        errors.append(str(exc))
        return finish()

    dh = config['data_handler_config']
    start = int(days.searchsorted(pd.Timestamp(dh['start_time'])))
    stop = int(days.searchsorted(pd.Timestamp(dh['end_time']), side='right'))
    if start >= stop:
        errors.append('Calendar has no dates in the requested handler window')
        return finish()
    if start < lookback:
        errors.append(f'Calendar needs {lookback} preceding sessions, found {start}')
    if len(days) - stop < LABEL_HORIZON:
        errors.append(f'Calendar needs {LABEL_HORIZON} sessions after the handler end, found {len(days) - stop}')
    left, right = max(0, start - lookback), min(len(days), stop + LABEL_HORIZON)
    portfolio = config['port_analysis_config']['backtest']
    bt_start = int(days.searchsorted(pd.Timestamp(portfolio['start_time'])))
    bt_end = int(days.searchsorted(pd.Timestamp(portfolio['end_time']), side='right'))
    if not left <= bt_start < bt_end <= right:
        errors.append('Calendar has no backtest sessions within the inspected handler window')
        return finish()
    if future is not None and not future[:min(len(days), bt_end + 1)].equals(days[:bt_end + 1]):
        errors.append('day_future calendar disagrees with the observed calendar through the backtest boundary')

    def active(spans):
        mask = np.zeros(len(days), dtype=bool)
        for begin, end in spans:
            mask[days.searchsorted(begin):days.searchsorted(end, side='right')] = True
        return mask

    coverage = np.zeros(stop - start, dtype=bool)
    market_count = exchange_count = 0
    stats = {field: {'expected': 0, 'missing': 0} for field in (*FEATURE_FIELDS, 'change', 'factor')}
    missing_trade_factor = 0
    invalid_trade_factor = 0
    missing_trade_change = 0
    warmup_expected = warmup_present = 0
    tail_expected = np.zeros(right-stop, dtype=int)
    tail_present = np.zeros(right-stop, dtype=int)

    def values(code, field):
        key = f'{code.lower()}/{field}.day.bin'
        path = (features / f'{field}.day' / f'{code.lower()}.bin' if layout == 'field-first'
                else features / key)
        aligned = np.full(right - left, np.nan, dtype=np.float32)
        try:
            raw = np.frombuffer(read(path, key), dtype='<f4')
            if len(raw) < 2 or not np.isfinite(raw[0]) or raw[0] != int(raw[0]):
                raise ValueError('invalid binary header')
            offset = int(raw[0])
            end = offset + len(raw) - 1
            if offset < 0 or end > len(days) or np.isinf(raw[1:]).any():
                raise ValueError('invalid binary span or infinite values')
            lo, hi = max(left, offset), min(right, end)
            if lo < hi:
                aligned[lo-left:hi-left] = raw[1+lo-offset:1+hi-offset]
        except FileNotFoundError:
            missing_files.append(str(path))
        except (OSError, ValueError):
            invalid_files.append(str(path))
        return aligned

    for code in sorted(market.keys() | universe.keys()):
        member = active(market.get(code, []))
        listed = active(universe.get(code, []))
        exchange = listed.copy()
        exchange[:bt_start] = exchange[bt_end:] = False
        in_window = member[start:stop].any()
        if in_window:
            market_count += 1
            coverage |= member[start:stop]
            outside = np.flatnonzero(member[bt_start:bt_end] & ~listed[bt_start:bt_end])
            if outside.size:
                compatibility_errors.append(f'{code} has {config["market"].upper()} membership outside its all-market listing during backtest')
                audited['membership_outside_exchange'].extend(
                    (code, str(days[bt_start+index].date())) for index in outside)
        if exchange.any():
            exchange_count += 1
        trade_rows = exchange[left:right]
        listed_rows = (listed | member)[left:right]
        model_rows = listed_rows if in_window else np.zeros(right-left, dtype=bool)
        applicable = (set(FEATURE_FIELDS) if in_window else set()) | (set(EXCHANGE_FIELDS) if trade_rows.any() else set())
        quotes = {field: values(code, field) for field in sorted(applicable)}
        if in_window:
            prior = slice(0, start-left)
            warmup_expected += int(model_rows[prior].sum())
            warmup_present += int((model_rows[prior] & np.isfinite(quotes['close'][prior])).sum())
            if member[max(start, stop-LABEL_HORIZON):stop].any():
                tail = slice(stop-left, None)
                tail_expected += 1
                tail_present += np.isfinite(quotes['close'][tail])
        for field, series in quotes.items():
            required = trade_rows | model_rows if field in ('close', 'volume') else (
                trade_rows if field in ('factor', 'change') else model_rows)
            stats[field]['expected'] += int(required.sum())
            stats[field]['missing'] += int((required & ~np.isfinite(series)).sum())
        if trade_rows.any():
            with_close = trade_rows & np.isfinite(quotes['close'])
            missing_trade_factor += int((with_close & ~np.isfinite(quotes['factor'])).sum())
            invalid_trade_factor += int((with_close & (quotes['factor'] <= 0)).sum())
            missing_change = np.flatnonzero(with_close & ~np.isfinite(quotes['change']))
            missing_trade_change += len(missing_change)
            audited['missing_change_with_close'].extend((code, str(days[left+index].date())) for index in missing_change)
    if not coverage.all():
        errors.append(f'{config["market"].upper()} membership missing on {int((~coverage).sum())} handler sessions')
    if not exchange_count:
        errors.append('No all-market instruments cover the backtest window')
    if len(tail_present) == LABEL_HORIZON and not tail_present.all():
        errors.append('No usable CSI300 close observations on at least one forward-label session')
    benchmark = values(config['benchmark'], 'close')
    # Benchmark return also uses the preceding trading session.
    bench_window = benchmark[max(0, bt_start-left-1):bt_end-left]
    if not len(bench_window) or (~np.isfinite(bench_window) | (bench_window <= 0)).any():
        errors.append(f'{config["benchmark"]} benchmark close has gaps or invalid values')
    if missing_trade_factor:
        warnings.append(f'{missing_trade_factor} exchange rows with close lack an adjustment factor; '
                        'Qlib can disable board lot rounding')
    if invalid_trade_factor:
        errors.append(f'{invalid_trade_factor} exchange rows with close have nonpositive adjustment factors')
    if missing_trade_change:
        compatibility_errors.append(f'{missing_trade_change} exchange rows with close lack change values for price limits')
    for field, counts in stats.items():
        expected = counts['expected']
        counts['missing_rate'] = counts['missing'] / expected if expected else None
        if expected and counts['missing'] == expected:
            errors.append(f'{field} has no usable observations in the required scope')
    if any(row['missing'] for row in stats.values()):
        warnings.append('Missing field values remain in the panel. Counts may include suspensions and history gaps.')
    return finish(calendar={'first': str(days[0].date()), 'last': str(days[-1].date()), 'sessions': len(days),
                            'backtest_first': str(days[bt_start].date()), 'backtest_last': str(days[bt_end-1].date()),
                            'has_day_future': future is not None,
                            'prior_sessions': start, 'required_prior_sessions': lookback,
                            'future_sessions': len(days) - stop, 'required_future_sessions': LABEL_HORIZON},
                  market=config['market'], market_instruments=market_count, exchange_instruments=exchange_count,
                  benchmark=config['benchmark'], fields=stats,
                  warmup_close={'expected': warmup_expected, 'present': warmup_present},
                  label_tail_close={'dates': [str(day.date()) for day in days[stop:right]],
                                    'expected': tail_expected.tolist(), 'present': tail_present.tolist()})
