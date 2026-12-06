"""Read-only validation and comparison of benchmark receipts."""

import argparse
from collections import Counter
import json
from pathlib import Path
import re

from .common import DIRECTORY, ROOT, read, reference_module, sha
from .data_view import sha256_file
from .model import read_model_receipt


def verify_inputs():
    from .runner import load_tasks
    from .selection import load_pool

    development = load_tasks('development_tasks.jsonl')
    formal = load_tasks('tasks.jsonl')
    pool = load_pool()
    manifest = read(DIRECTORY / 'manifest.json')
    if manifest['counts'] != {'development': len(development), 'formal': len(formal)}:
        raise ValueError('Task counts differ from the manifest.')
    if formal and Counter(row['category'] for row in formal) != manifest['target_formal_categories']:
        raise ValueError('Formal categories differ from the registered quotas.')
    if manifest['formal_status'] == 'frozen':
        from .formal_registration import verify_admission, verify_freeze

        verify_admission(manifest)
        verify_freeze(manifest)
        if {row['reference'] for row in formal if row['reference']} != reference_module('formal').REFERENCES.keys():
            raise ValueError('Formal Seed references differ from the registry.')
        if {row['task_id'] for row in formal if row['reference'] is None} != manifest['formal_invalid_tasks'].keys():
            raise ValueError('Formal invalid-task adjudication rules differ from the registry.')
    return {**manifest['counts'], 'selection_candidates': len(pool), 'formal_status': manifest['formal_status']}


def read_batch(batch, results=None):
    launch = read(batch / 'task_manifest.json')
    report = read((results or batch) / 'evaluation_summary.json')
    if not launch or not report or sha(launch['tasks']) != launch.get('tasks_sha256'):
        raise ValueError(f'Missing or changed batch receipts in {batch}.')
    if 'llm' in report and report['llm'] != read_model_receipt(launch):
        raise ValueError(f'Evaluation model settings do not match the launch receipt in {batch}.')
    expected = {(task['task_id'], method, launch['seed'])
                for task in launch['tasks'] for method in launch['methods']}
    actual = [(row['task_id'], row['method'], row['random_seed']) for row in report['results']]
    if len(actual) != len(expected) or set(actual) != expected:
        raise ValueError(f'Evaluation rows do not match scheduled methods and tasks in {batch}.')
    return launch, report


def verify_batch(batch, results=None):
    results = results or batch
    launch, report = read_batch(batch, results)
    if source_evidence := report.get('research_sources'):
        from .formal_registration import terminal_sources

        recovery = tuple(batch.parent / item['batch'] for item in source_evidence if item['batch'] != batch.name)
        sources, receipts = terminal_sources(batch, launch, recovery)
        if receipts != source_evidence or any(
            row.get('research_batch') != sources[row['task_id'], row['method']].name for row in report['results']
        ):
            raise ValueError('Evaluation recovery provenance differs from the terminal research receipts.')
    recorded = read(DIRECTORY / 'manifest.json').get('development_pilot', {})
    if results == (ROOT / recorded.get('evaluation_summary', '')).parent:
        if sha256_file(results / 'evaluation_summary.json') != recorded['evaluation_summary_sha256']:
            raise ValueError('The recorded development evaluation changed.')
    receipts = 0
    for result in report['results']:
        if result['holdout']['final'] is None:
            continue
        folder = results / 'evaluations' / result['method'] / result['task_id'] / f'seed-{launch["seed"]}'
        library = folder / 'frozen/best_factor_library.json'
        audit = read(folder / 'prefix_audit.json')
        if (audit.get('status') != 'PASS' or audit.get('seed') != launch['seed']
                or audit.get('frozen_library_sha256') != sha256_file(library)):
            raise ValueError(f'Invalid prefix receipt for {folder}.')
        held = folder / 'holdout_factors'
        metadata = read(held / 'factor_metadata.json')
        if (metadata.get('window') != 'independent_holdout_recomputed'
                or metadata.get('evaluation_window') != report['holdout_window']
                or metadata.get('matrix_sha256') != sha256_file(held / 'generated_factors.csv')):
            raise ValueError(f'Invalid Holdout matrix receipt for {folder}.')
        receipts += 1
    return {'batch': batch.name, 'evaluated_libraries': receipts, 'pilot_passed': report['pilot_passed'],
            'execution_states': report['statuses'], 'llm': read_model_receipt(launch)}


def compare_budgets(batches):
    readouts = [read_batch(path) for path in batches]
    protocol = ('tasks_sha256', 'methods', 'dataset_sha256', 'seed', 'threads', 'workers', 'rd_agent_commit')
    first, first_report = readouts[0]
    llm = read_model_receipt(first)
    budgets = set()
    rows = []
    for path, (launch, report) in zip(batches, readouts, strict=True):
        if (any(launch[key] != first[key] for key in protocol)
                or read_model_receipt(launch) != llm
                or report['holdout_window'] != first_report['holdout_window']):
            raise ValueError('Scaling batches must use the same task selection, methods, seed and protocol.')
        budget = launch['budget_hours_per_method']
        if budget in budgets:
            raise ValueError('Scaling comparison expects one batch per budget.')
        budgets.add(budget)
        for result in report['results']:
            rows.append({'batch': path.name, 'budget_minutes': budget * 60, 'task_id': result['task_id'],
                         'method': result['method'], 'selected_count': result['selected_count'],
                         'execution_status': result['holdout']['execution_status'],
                         'holdout_delta_arr': result['holdout']['final_minus_alpha20'].get('ARR'),
                         'holdout_delta_ir': result['holdout']['final_minus_alpha20'].get('IR'),
                         'usage': (result.get('native') or {}).get('usage')})
    return {'seed': first['seed'], 'holdout_window': first_report['holdout_window'], 'llm': llm, 'results': rows}


def main(command, argv):
    parser = argparse.ArgumentParser(description=__doc__)
    if command == 'verify':
        parser.add_argument('batch', type=Path, nargs='?')
        parser.add_argument('--attempt')
        args = parser.parse_args(argv)
        if args.attempt and (not args.batch or not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_-]{0,79}', args.attempt)):
            parser.error('A valid attempt ID requires a batch directory.')
        result = verify_inputs()
        if args.batch:
            batch = args.batch.resolve(strict=True)
            results = batch / 'reevaluations' / args.attempt if args.attempt else batch
            result['batch'] = verify_batch(batch, results)
    else:
        parser.add_argument('batches', type=Path, nargs='+')
        args = parser.parse_args(argv)
        result = compare_budgets([path.resolve(strict=True) for path in args.batches])
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
