"""Audit a frozen library on physically truncated research-only inputs."""

import argparse
from bisect import bisect_right
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import uuid

from .data_view import binary_slice, fingerprint, inventory
from .artifacts import ROOT, aq_matrix, digest, read, write


RUNTIME = ROOT / '.runtime/rd-agent-final-alignment'
RESEARCH = RUNTIME / 'research-stock/qlib_cn'
RESEARCH_SHA256 = 'daa82732be10ef51ab0d970bc0b802a535e7888323637f9df424be1edec5c3bc'
CUTOFFS = ('2018-12-28', '2019-12-31')


def compare(reference, submitted, *, atol, rtol):
    import numpy as np

    reference = reference.sort_index()
    submitted = submitted.sort_index()
    if (reference.index.names != submitted.index.names or not reference.index.is_unique
            or not submitted.index.is_unique or not len(reference)):
        raise ValueError('Factor comparison requires nonempty, unique, consistently named reference keys.')
    missing = len(reference.index.difference(submitted.index))
    unexpected = len(submitted.index.difference(reference.index))
    expected = reference.to_numpy(dtype='float64')
    actual = submitted.reindex(reference.index).to_numpy(dtype='float64')
    masks = int(np.count_nonzero(np.isnan(expected) != np.isnan(actual)))
    finite = np.isfinite(expected) & np.isfinite(actual)
    infinity = int(np.count_nonzero(np.isinf(actual))) + int(np.count_nonzero(np.isinf(expected)))
    mismatches = int(np.count_nonzero(~np.isclose(actual[finite], expected[finite], atol=atol, rtol=rtol)))
    return {
        'equivalent': not any((missing, unexpected, masks, infinity, mismatches)) and bool(finite.any()),
        'reference_rows': len(reference), 'submitted_rows': len(submitted), 'missing_keys': missing,
        'unexpected_keys': unexpected, 'missing_mask_mismatches': masks, 'infinite_values': infinity,
        'compared_finite': int(finite.sum()), 'value_mismatches': mismatches,
        'max_absolute_error': float(np.max(np.abs(expected[finite] - actual[finite]))) if finite.any() else None,
        'atol': atol, 'rtol': rtol,
    }


def cut_provider(source, target, files, cutoff):
    days = (source / 'calendars/day.txt').read_text(encoding='utf-8').splitlines()
    if cutoff not in days:
        raise ValueError(f'Prefix endpoint is not a trading day: {cutoff}')
    for file in files:
        relative = file.relative_to(source)
        if relative.parts[0] == 'features':
            raw = binary_slice(file.read_bytes(), 0, bisect_right(days, cutoff), len(days))
            if raw is None:
                continue
        elif relative.parts[0] == 'calendars':
            raw = ('\n'.join(date for date in days if date <= cutoff) + '\n').encode()
        else:
            lines = [line.split('\t') for line in file.read_text(encoding='utf-8').splitlines()]
            raw = ''.join(f'{code}\t{start}\t{min(end, cutoff)}\n'
                          for code, start, end in lines if start <= cutoff).encode()
        path = target / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)


def check_panels(full, prefixes):
    results = {}
    for cutoff, prefix in prefixes:
        expected = full.loc[full.index.get_level_values('datetime') <= cutoff]
        if list(expected.columns) != list(prefix.columns):
            raise ValueError('Prefix factor columns differ from the frozen library.')
        results[cutoff] = {column: compare(expected[column], prefix[column], atol=1e-8, rtol=1e-7)
                           for column in expected}
    return results


def python_panels(bundle, library, workspace, seed):
    import pandas as pd
    from .candidate import execute

    projection = RUNTIME / 'factor-input'
    paths = read(projection / 'projection.json')
    expected = next(entry for entry in paths['files'] if entry['path'].replace('\\', '/').endswith('/full/daily_pv.h5'))
    original = projection / 'full/daily_pv.h5'
    if paths['dataset_full_sha256'] != RESEARCH_SHA256 or digest(original) != expected['sha256']:
        raise ValueError('Python prefix input differs from the locked projection.')
    research = pd.read_hdf(original)
    os.environ.update(RD_BENCH_RUN_ROOT=str(workspace), RD_BENCH_RUN_ID=uuid.uuid4().hex, PYTHONHASHSEED=str(seed))
    for tag, cutoff in [('full', '2020-08-04'), *((date, date) for date in CUTOFFS)]:
        location = workspace / tag
        data = location / 'input'
        data.mkdir(parents=True)
        research.loc[research.index.get_level_values('datetime') <= cutoff].to_hdf(data / 'daily_pv.h5', key='data')
        os.environ.update(FACTOR_CoSTEER_DATA_FOLDER=str(data), FACTOR_CoSTEER_DATA_FOLDER_DEBUG=str(data))
        panels = []
        for i, factor in enumerate(library['factors']):
            original_code = (bundle / factor['implementation']).resolve(strict=True)
            if not original_code.is_relative_to(bundle) or digest(original_code) != factor['source_sha256']:
                raise ValueError('Python factor source differs from the locked bundle.')
            code, result = location / f'{i}.py', location / f'{i}.h5'
            code.write_bytes(original_code.read_bytes())
            execute(code, data, result, 600, factor['name'])
            panels.append(pd.read_hdf(result))
        yield tag, pd.concat(panels, axis=1).sort_index()


def audit(bundle, output, seed):
    filename = bundle / 'best_factor_library.json'
    library = read(filename)
    if library['method'] not in ('rd-agent', 'autoquant'):
        raise ValueError('Unknown implementation contract.')
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.exists():
        raise FileExistsError(output)
    results = {}
    with TemporaryDirectory(dir=output.parent) as temporary:
        workspace = Path(temporary)
        if library['factors'] and library['method'] == 'rd-agent':
            runs = iter(python_panels(bundle, library, workspace, seed))
            _, full = next(runs)
            results = check_panels(full, runs)
        elif library['factors']:
            files = inventory(RESEARCH)
            if fingerprint(RESEARCH, files) != RESEARCH_SHA256:
                raise ValueError('Qlib prefix input differs from the locked research snapshot.')
            full = aq_matrix(library, RESEARCH, '2020-08-01')

            def prefixes():
                for cutoff in CUTOFFS:
                    prefix = workspace / cutoff
                    cut_provider(RESEARCH, prefix, files, cutoff)
                    yield cutoff, aq_matrix(library, prefix, cutoff)

            results = check_panels(full, prefixes())
    passed = all(value['equivalent'] for group in results.values() for value in group.values())
    receipt = {'status': 'PASS' if passed else 'FAIL', 'frozen_library_sha256': digest(filename), 'seed': seed,
               'method': library['method'], 'cutoffs': list(CUTOFFS), 'factor_count': len(library['factors']),
               'research_sha256': RESEARCH_SHA256, 'results': results}
    write(output, receipt)
    return int(not passed)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('bundle', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--seed', type=int, choices=(42, 43, 44, 45, 46), required=True)
    args = parser.parse_args()
    raise SystemExit(audit(args.bundle.resolve(strict=True), args.output.resolve(), args.seed))
