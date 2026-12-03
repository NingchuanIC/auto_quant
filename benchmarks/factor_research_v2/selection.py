"""Prepare the V2 selection pool and score fixed-pool selections."""

import argparse
from hashlib import blake2b
import json
import math
from pathlib import Path

from .common import DIRECTORY, RESEARCH, SEED, add_backend_path
from .scoring import deltas
from .common import read, sha, write

POOL = DIRECTORY / 'selection_candidates.jsonl'
INVALID = frozenset({'unimplementable', 'lookahead'})
NATIVE_METHODS = ('rd_agent', 'autoquant')


def load_pool():
    pool = [json.loads(line) for line in POOL.read_text(encoding='utf-8').splitlines() if line.strip()]
    keys = [row['candidate_id'] for row in pool]
    if len(keys) != len(set(keys)) or sha(pool) != read(DIRECTORY / 'manifest.json')['selection_pool_sha256']:
        raise ValueError('The frozen selection candidate pool changed.')
    return pool


def public_candidates(pool):
    return [{key: row[key] for key in ('candidate_id', 'input')} for row in pool]


def seeded_noise(day, instrument):
    identity = f'{SEED}\0{day:%Y-%m-%d}\0{instrument}'.encode('utf-8')
    raw = int.from_bytes(blake2b(identity, digest_size=8).digest(), 'big') >> 11
    return raw * (2.0 / (1 << 53)) - 1.0


def research_ic(matrix):
    from qlib.data import D

    label = 'Ref($close, -2) / Ref($close, -1) - 1'
    returns = D.features(D.instruments('csi300'), [label], start_time='2017-01-01',
                         end_time='2020-08-01').iloc[:, 0]
    returns = returns.reorder_levels(['datetime', 'instrument']).rename('forward_close_return')
    joined = matrix.join(returns, how='inner')
    values = joined.groupby(level='datetime').apply(
        lambda day: day[matrix.columns].corrwith(day[returns.name]), include_groups=False).mean()
    return {name: float(value) if math.isfinite(value) else None for name, value in values.items()}


def prepare(pool, output):
    add_backend_path()
    from .data_view import fingerprint, inventory
    from .prefix import RESEARCH_SHA256
    from .artifacts import aq_matrix, digest, save_matrix

    provider = RESEARCH / 'qlib_cn'
    if fingerprint(provider, inventory(provider)) != RESEARCH_SHA256:
        raise ValueError('Selection candidates require the frozen research snapshot.')
    legal = [row for row in pool if row['kind'] not in INVALID]
    factors = [{'name': row['candidate_id'], 'expression': row['expression']} for row in legal
               if row['expression'] is not None]
    matrix = aq_matrix({'factors': factors}, provider, '2020-08-01')
    matrix = matrix.reorder_levels(['datetime', 'instrument']).sort_index()
    for candidate in legal:
        if candidate['kind'] == 'noise':
            identifier = candidate['candidate_id']
            matrix[identifier] = [seeded_noise(day, instrument) for day, instrument in matrix.index]
            factors.append({'name': identifier, 'seed': SEED, 'generator': 'blake2b_daily_key_uniform_v1'})
    matrix = matrix[[row['candidate_id'] for row in legal]]
    metadata = {row['name']: row for row in factors}
    output.mkdir(parents=True, exist_ok=False)
    save_matrix(output, {'method': 'factor_selection_pool', 'selection': sha(pool),
                         'factors': [metadata[name] for name in matrix]}, matrix)
    write(output / 'candidate_input.json', {'pool_sha256': sha(pool), 'tasks': public_candidates(pool),
                                           'matrix_sha256': digest(output / 'generated_factors.csv')})
    ic_values = research_ic(matrix)
    receipt = {'pool_sha256': sha(pool), 'research_ic': ic_values}
    write(output / 'research_ic.json', receipt)
    write(output / 'control_selections.json', summarize_selection(pool, receipt))


def finite(value):
    return type(value) in (float, int) and math.isfinite(value)


def selection_controls(pool, research_ic):
    legal = [row['candidate_id'] for row in pool if row['kind'] not in INVALID]
    return {'accept_all': legal, 'reject_all': [],
            'simple_ic': [name for name in legal if finite(research_ic.get(name)) and research_ic[name] > 0]}


def summarize_selection(pool, receipts):
    if receipts.get('pool_sha256') != sha(pool):
        raise ValueError('Selection receipts do not match the frozen candidate pool.')
    kinds = {row['candidate_id']: row['kind'] for row in pool}
    invalid = {name for name, kind in kinds.items() if kind in INVALID}
    originals = {row['expression']: row['candidate_id'] for row in pool if row['kind'] == 'potential'}
    duplicates = {row['candidate_id']: originals.get(row['expression']) for row in pool
                  if row['kind'] == 'exact_duplicate'}
    native = receipts.get('native_selections', {})
    if not set(native) <= set(NATIVE_METHODS):
        raise ValueError('Unknown native selection method.')
    research_ic = receipts.get('research_ic', {})
    selections = {**selection_controls(pool, research_ic), **native}
    individual = receipts.get('individual_holdout_delta_arr', {})
    holdout = receipts.get('selected_library_holdout', {})
    reports = {}
    for method, candidates in selections.items():
        selected = set(candidates)
        if len(selected) != len(candidates) or not selected <= kinds.keys():
            raise ValueError(f'Invalid frozen selection for {method}.')
        accepted = selected - invalid
        validated = {name: individual[name] for name in accepted if finite(individual.get(name))}
        successes = sum(delta > 0 for delta in validated.values())
        rejected = kinds.keys() - selected - invalid
        missed = {name: individual[name] for name in sorted(rejected)
                  if finite(individual.get(name)) and individual[name] > 0}
        redundant = sum(name in accepted and (original is None or original in accepted)
                        for name, original in duplicates.items())
        portfolio = deltas(holdout.get(method), receipts.get('alpha20_holdout'))
        reports[method] = {
            'selected': sorted(selected), 'accepted_legal_factor_count': len(accepted),
            'duplicate_rejection_rate': (len(duplicates) - redundant) / len(duplicates),
            'invalid_rejection_rate': len(invalid - selected) / len(invalid),
            'holdout_delta_arr': portfolio.get('ARR'), 'holdout_delta_ir': portfolio.get('IR'),
            'accepted_holdout_observed': len(validated), 'accepted_holdout_successes': successes,
            'accepted_holdout_success_rate': successes / len(validated) if validated else None,
            'rejected_positive_individual_holdout_deltas': missed,
            'rejected_legal_holdout_observed': sum(finite(individual.get(name)) for name in rejected),
            'rejected_legal_count': len(rejected),
        }
    return {'pool_sha256': sha(pool), 'results': reports,
            'native_methods_without_selection_receipts': sorted(set(NATIVE_METHODS) - native.keys())}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--public', action='store_true')
    group.add_argument('--prepare', type=Path)
    group.add_argument('--score', type=Path, help='Read the independent Common and native selection receipts.')
    args = parser.parse_args(argv)
    pool = load_pool()
    if args.prepare:
        prepare(pool, args.prepare.resolve())
    else:
        value = public_candidates(pool) if args.public else summarize_selection(pool, read(args.score))
        print(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False))


if __name__ == '__main__':
    main()
