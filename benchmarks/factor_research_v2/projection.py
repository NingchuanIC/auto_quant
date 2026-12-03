"""Project the common read-only Qlib snapshot into RD-Agent's factor input format."""

import argparse
import json
import os
from pathlib import Path
import shutil

from .data_view import sha256_file
from .common import ROOT

FIELDS = ('$open', '$close', '$high', '$low', '$volume', '$factor')


def prepare(output, source=None, *, start='2007-10-08', end='2020-08-04', cohort_end='2020-08-01'):
    import qlib
    from qlib.data import D

    source = source or ROOT / 'datasets/stock/qlib_cn'
    manifest = json.loads((source / 'dataset_manifest.json').read_text(encoding='utf-8'))
    if manifest['release_tag'] != '2026-12-01':
        raise ValueError('Benchmark configuration is pinned to chenditc-2026-12-01')
    os.environ.setdefault('MLFLOW_ALLOW_FILE_STORE', 'true')
    qlib.init(provider_uri=str(source), region='cn', kernels=1, expression_cache=None, dataset_cache=None)
    symbols = D.list_instruments(D.instruments('csi300'), start_time='2008-01-01', end_time=cohort_end,
                                 freq='day', as_list=True)
    frame = D.features(sorted(symbols), list(FIELDS), start_time=start, end_time=end,
                       freq='day').swaplevel().sort_index()
    subset = frame.loc['2018-01-01':'2019-12-31']
    subset = subset[subset.index.get_level_values('instrument').isin(sorted(symbols)[:100])]
    output.mkdir(parents=True, exist_ok=False)
    files = []
    for name, panel in [('full', frame), ('debug', subset)]:
        location = output / name
        location.mkdir()
        target = location / 'daily_pv.h5'
        panel.to_hdf(target, key='data')
        (location / 'README.md').write_text(
            'Daily open, close, high, low, volume and adjustment factor from the pinned community Qlib snapshot.\n',
            encoding='utf-8')
        digest = sha256_file(target)
        days = panel.index.get_level_values('datetime')
        files.append({'path': str(target), 'sha256': digest, 'rows': len(panel),
                      'first': str(days.min().date()), 'last': str(days.max().date())})
    receipt = {'provider': str(source), 'dataset_full_sha256': manifest['full_sha256'],
               'fields': FIELDS, 'cohort': len(symbols), 'files': files}
    (output / 'projection.json').write_text(json.dumps(receipt, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(receipt, indent=2))
    return receipt


def reuse_projection(previous, output, source):
    """Reuse HDF only after checking every value against the restricted native binaries."""
    import numpy as np
    import pandas as pd

    manifest = json.loads((source / 'dataset_manifest.json').read_text(encoding='utf-8'))
    receipt = json.loads((previous / 'projection.json').read_text(encoding='utf-8'))
    if receipt['dataset_full_sha256'] != manifest['canonical_full_sha256'] or receipt['fields'] != list(FIELDS):
        raise ValueError('Prior projection is not from the pinned dataset and fields')
    dates = pd.DatetimeIndex(pd.to_datetime((source / 'calendars/day.txt').read_text().splitlines()))
    panels = []
    checked = 0
    for name in ('full', 'debug'):
        file = previous / name / 'daily_pv.h5'
        meta = next(entry for entry in receipt['files'] if Path(entry['path'].replace('\\', '/')).parent.name == name)
        if sha256_file(file) != meta['sha256']:
            raise ValueError('Prior projection hash changed')
        frame = pd.read_hdf(file)
        if list(frame.columns) != list(FIELDS) or not frame.index.is_unique:
            raise ValueError('Prior projection has an unexpected schema')
        for symbol, group in frame.groupby(level='instrument', sort=False):
            rows = dates.get_indexer(group.index.get_level_values('datetime'))
            if (rows < 0).any():
                raise ValueError('Prior projection contains a date outside the research view')
            for field in FIELDS:
                raw = np.fromfile(source / 'features' / symbol.lower() / (field[1:] + '.day.bin'), dtype='<f4')
                offset = rows - int(raw[0])
                inside = (offset >= 0) & (offset + 1 < len(raw))
                expected = np.full(len(rows), np.nan, dtype=np.float32)
                expected[inside] = raw[offset[inside] + 1]
                if not np.array_equal(group[field].to_numpy(), expected, equal_nan=True):
                    raise ValueError(f'Projection value mismatch for {symbol} {field}')
                checked += len(rows)
        panels.append((name, file, meta))
    output.mkdir(parents=True, exist_ok=False)
    files = []
    for name, file, meta in panels:
        target = output / name / 'daily_pv.h5'
        target.parent.mkdir()
        shutil.copyfile(file, target)
        shutil.copyfile(file.parent / 'README.md', target.parent / 'README.md')
        files.append({**meta, 'path': target.as_posix()})
    updated = {**receipt, 'provider': source.as_posix(), 'dataset_full_sha256': manifest['full_sha256'],
               'canonical_dataset_sha256': manifest['canonical_full_sha256'], 'verified_values': checked,
               'files': files}
    (output / 'projection.json').write_text(json.dumps(updated, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(updated, indent=2))
    return updated


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    parser.add_argument('--stock-root', type=Path)
    parser.add_argument('--reuse', type=Path, help='Validate a previous projection against each raw value before reuse.')
    args = parser.parse_args()
    if args.reuse:
        if not args.stock_root:
            parser.error('--reuse requires --stock-root')
        reuse_projection(args.reuse.resolve(), args.output.resolve(), args.stock_root.resolve())
    else:
        prepare(args.output.resolve(), args.stock_root.resolve() if args.stock_root else None)
