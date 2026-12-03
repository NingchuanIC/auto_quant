"""Recompute frozen factors in an independent process for the preregistered holdout."""

import argparse
import json
import os
from pathlib import Path
import uuid

from .data_view import SOURCE_SHA256, fingerprint, inventory
from .artifacts import DATA, aq_matrix, digest, read, save_matrix
from .projection import prepare



def rd_matrix(library, bundle, output, seed, end='2024-12-31'):
    import pandas as pd
    from .candidate import execute

    projection = output / 'isolated-input'
    provenance = prepare(projection, DATA, end=end, cohort_end=end)
    if provenance['dataset_full_sha256'] != SOURCE_SHA256:
        raise ValueError('Holdout projection source differs from the frozen community data')
    os.environ.update(RD_BENCH_RUN_ROOT=str(output), RD_BENCH_RUN_ID=uuid.uuid4().hex,
                      PYTHONHASHSEED=str(seed),
                      FACTOR_CoSTEER_DATA_FOLDER=str(projection / 'full'),
                      FACTOR_CoSTEER_DATA_FOLDER_DEBUG=str(projection / 'debug'))
    work = output / 'code-replay'
    work.mkdir()
    panels = []
    for index, factor in enumerate(library['factors']):
        src = (bundle / factor['implementation']).resolve(strict=True)
        if not src.is_relative_to(bundle) or digest(src) != factor['source_sha256']:
            raise ValueError('Frozen RD-Agent implementation has changed or escaped its bundle')
        code = work / f'{index:03d}.py'
        code.write_bytes(src.read_bytes())
        result = work / f'{index:03d}.h5'
        execute(code, projection / 'full', result, 600, factor['name'])
        panels.append(pd.read_hdf(result))
    return pd.concat(panels, axis=1).sort_index()


def replay(bundle, output, *, seed, run, prefix_audit=None, window=('2023-01-01', '2024-12-31')):
    library_file = bundle / 'best_factor_library.json'
    library = read(library_file)
    if library['method'] not in ('autoquant', 'rd-agent'):
        raise ValueError('Invalid library method')
    receipt = {'method': library['method'], 'seed': seed, 'window': list(window), 'evaluation_window': list(window),
               'factor_count': len(library['factors']), 'frozen_library_sha256': digest(library_file)}
    if not run:
        print(json.dumps(receipt, indent=2))
        return
    if 'methods' in output.resolve().parts:
        raise ValueError('Independent output cannot be written inside a research run tree')
    proof = read(prefix_audit) if prefix_audit else {}
    if not (proof.get('status') == 'PASS' and proof.get('seed') == seed
            and proof.get('method') == library['method']
            and proof.get('factor_count') == len(library['factors'])
            and proof.get('frozen_library_sha256') == receipt['frozen_library_sha256']):
        raise ValueError('Holdout requires a passing, matching frozen-library prefix receipt.')
    receipt['prefix_audit_sha256'] = digest(prefix_audit)
    if fingerprint(DATA, inventory(DATA)) != SOURCE_SHA256:
        raise ValueError('Canonical dataset differs from the frozen fingerprint')
    output.mkdir(parents=True, exist_ok=False)
    frame = None
    if library['factors']:
        end = window[1]
        frame = (aq_matrix(library, DATA, end) if library['method'] == 'autoquant'
                 else rd_matrix(library, bundle, output, seed, end))
    save_matrix(output, {**library, **receipt}, frame, workflow='independent_holdout_recomputed')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('bundle', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--seed', type=int, required=True, choices=(42, 43, 44, 45, 46))
    parser.add_argument('--execute', action='store_true', help='Compute holdout factors, without evaluating any metrics.')
    parser.add_argument('--prefix-audit', type=Path)
    args = parser.parse_args()
    replay(args.bundle.resolve(strict=True), args.output.resolve(), seed=args.seed, run=args.execute,
           prefix_audit=args.prefix_audit)
