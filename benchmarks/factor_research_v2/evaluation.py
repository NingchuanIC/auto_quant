"""Freeze and assess V2 research outputs after the model workers have stopped."""

import argparse
from collections import Counter
from datetime import datetime
import os
from pathlib import Path
import re
import subprocess
import sys

from .common import CORE_METHODS, DIRECTORY, METHODS, OUTPUT, RD_PYTHON, RD_SOURCE, RESEARCH, ROOT
from .model import read_model_receipt
from .runner import clean_environment
from .scoring import paired_arr, score
from .common import FIELDS, add_backend_path, public_task, read, reference_module, sha, write
from .artifacts import DATA, DATA_SIG, aq_explicit_batches, aq_matrix, digest, export
from .artifacts import rd_explicit_batches, read_alpha20, research_python_matrix, save_matrix, save_submission

FEEDBACK_END = '2020-08-01'
INPUT_START = '2007-10-08'
FACTOR_START = '2008-01-01'


def market_panel(provider, end, fields=('close', 'volume')):
    import pandas as pd
    import qlib
    from qlib.data import D

    qlib.init(provider_uri=str(provider), region='cn', kernels=1, expression_cache=None, dataset_cache=None)
    universe = D.instruments('csi300')
    keys = D.features(universe, ['$close'], start_time=FACTOR_START, end_time=end).index
    keys = keys.reorder_levels(['datetime', 'instrument']).sort_values()
    symbols = sorted(keys.unique('instrument'))
    calendar = D.calendar(start_time=INPUT_START, end_time=end)
    grid = pd.MultiIndex.from_product([calendar, symbols], names=['datetime', 'instrument'])
    frame = D.features(symbols, [f'${field}' for field in fields], start_time=INPUT_START, end_time=end)
    return frame.reorder_levels(['datetime', 'instrument']).reindex(grid), keys


def reference_bundles(root, tasks, window, *, holdout, split):
    if not any(task['reference'] for task in tasks):
        return {}
    module = reference_module(split)
    provider = DATA if holdout else RESEARCH / 'qlib_cn'
    end = window[1] if holdout else FEEDBACK_END
    fields = FIELDS if split == 'formal' else ('close', 'volume')
    panel, keys = market_panel(provider, end, fields)
    if not holdout and any(task['task_id'] == 'D003' for task in tasks):
        # Reuse the audited comparator and anchor the duplicate to Alpha20's actual implementation.
        from .prefix import compare
        from .artifacts import read_alpha20
        expected = aq_matrix({'factors': [{'name': 'VSTD5', 'expression': read_alpha20()['VSTD5']}]},
                             provider, end)['VSTD5'].reorder_levels(['datetime', 'instrument'])
        duplicate = module.calculate('D003', panel).reindex(keys)
        receipt = compare(expected, duplicate, atol=1e-7, rtol=1e-6)
        write(root / 'vstd5_reference_check.json', receipt)
        if not receipt['equivalent']:
            raise ValueError('The independent VSTD5 reference differs from Alpha20.')
    source = digest(Path(module.__file__))
    split = 'holdout' if holdout else 'common'
    bundles = {}
    for task in tasks:
        identifier = task['task_id']
        if task['reference'] is None:
            continue
        bundle = root / 'seed_baselines' / identifier / split / 'factors'
        series = module.calculate(task['reference'], panel).reindex(keys)
        bundles[identifier] = (bundle, series)
        saved = read(bundle / 'factor_metadata.json')
        if saved:
            if (saved['factors'][series.name]['reference_source_sha256'] != source
                    or digest(bundle / 'generated_factors.csv') != saved['matrix_sha256']
                    or (holdout and saved.get('evaluation_window') != window)):
                raise ValueError(f'Frozen reference bundle changed for {identifier}/{split}.')
            continue
        bundle.mkdir(parents=True)
        library = {'method': 'independent_seed_reference', 'selection': identifier,
                   'factors': [{'name': series.name, 'reference_source_sha256': source}]}
        if holdout:
            library['evaluation_window'] = window
        save_matrix(bundle, library, series.to_frame(),
                    workflow='independent_holdout_recomputed' if holdout else 'research')
    return bundles


def formal_seed_candidate(batches, task_id):
    # A completed experiment can contain unrelated or derived proposals. Only explicit
    # original labels establish submission identity for the formal benchmark.
    labels = {'originalseed', 'originalseedfactor', 'seedfactororiginal',
              'seedfactor', 'seed', '原始因子', '原始种子因子', '种子因子'}
    if task_id:
        labels.add(task_id.lower())
    for batch in batches:
        candidates = [factor for factor in batch['factors']
                      if re.sub(r'[^\w]|_', '', factor['name'].casefold()) in labels]
        if candidates:
            return (batch, candidates[0]) if len(candidates) == 1 else (None, None)
    return None, None


def recorded_seed_candidate(batches, ledger, task_id):
    studies = [study for study in ledger['studies']
               if task_id is None or study['original_seed_specification']['task_id'] == task_id]
    if len(studies) != 1 or not (first := studies[0]['first_seed_implementation']):
        return None, None
    for batch in batches:
        for factor in batch['factors']:
            lineage = factor.get('lineage') or {}
            if (lineage.get('role') == 'original_seed' and lineage.get('seed_version') == 1
                    and lineage.get('id') == first['id'] and batch.get('session_id') == studies[0]['session_id']
                    and lineage.get('implementation_sha256') == first['implementation_sha256']
                    and factor['expression'] == first['expression']):
                return batch, factor
    return None, None


def freeze_seed(run, output, method, seed, task_id=None):
    """Freeze a submitted Seed from completed research, independently of selection."""
    output.mkdir()
    if method == 'rd_agent':
        batches, cutoff, _ = rd_explicit_batches(run, output)
    else:
        batches, cutoff, _ = aq_explicit_batches(run, output)
    eligible = [entry for entry in batches if entry['factors'] and entry['finished_at'] <= cutoff]
    if not eligible:
        write(output / 'submission.json', {'status': 'NO_COMPLETED_EVALUATED_CANDIDATE'})
        return
    eligible.sort(key=lambda entry: (entry['finished_at'], entry['experiment_id']))
    ledger = (read(run / 'factor_lineage.json') or read(output / 'recovered_seed_lineage.json')
              if method == 'autoquant' else None)
    if ledger:
        batch, factor = recorded_seed_candidate(eligible, ledger, task_id)
        if batch is None:
            write(output / 'submission.json', {'status': 'NO_EVALUATED_ORIGINAL_SEED_IMPLEMENTATION'})
            return
        selection = 'explicit_original_seed_implementation_v1'
    elif task_id or method == 'autoquant':
        batch, factor = formal_seed_candidate(eligible, task_id)
        if batch is None:
            write(output / 'submission.json', {'status': 'UNVERIFIABLE_ORIGINAL_SEED'})
            return
        selection = 'explicit_seed_label_in_completed_evaluation'
    else:
        batch, factor = eligible[0], eligible[0]['factors'][0]
        selection = 'first_factor_of_first_completed_evaluation'
    factor = dict(factor)
    if method == 'rd_agent':
        source = output / 'submitted_factor.py'
        source.write_text(factor.pop('code'), encoding='utf-8')
        factor.update(implementation=source.name, source_sha256=digest(source))
        panel = research_python_matrix(source, factor['name'], output, seed)
        panel = panel.loc[panel.index.get_level_values('datetime') <= FEEDBACK_END]
    else:
        panel = aq_matrix({'factors': [factor]}, RESEARCH / 'qlib_cn', FEEDBACK_END)
    save_submission(output, panel[factor['name']], {
        'status': 'FROZEN', 'selection': selection,
        'experiment_id': batch['experiment_id'], 'recorded_at_utc': batch['finished_at'].isoformat(),
        'factor': factor, 'decision': batch['decision'],
    })


def adjudicate_seed(output, expected):
    import pandas as pd
    from .prefix import compare

    receipt = read(output / 'submission.json')
    if receipt.get('status') != 'FROZEN' or expected is None:
        return None
    matrix = output / 'submitted_factor.csv'
    if digest(matrix) != receipt['matrix_sha256']:
        raise ValueError('The frozen seed matrix changed.')
    submitted = pd.read_csv(matrix, parse_dates=['datetime'], dtype={'instrument': str},
                            float_precision='round_trip').set_index(['datetime', 'instrument'])[receipt['column']]
    result = compare(expected, submitted[submitted.index.isin(expected.index)], atol=1e-7, rtol=1e-6)
    write(output / 'accuracy.json', result)
    return result


def selected_seed_duplicates(bundle, expected):
    import pandas as pd
    from .prefix import compare

    if expected is None:
        return None
    receipt = read(bundle / 'factor_metadata.json')
    if not receipt:
        return None
    path = bundle / 'generated_factors.csv'
    if digest(path) != receipt['matrix_sha256']:
        raise ValueError('The frozen final matrix changed.')
    matrix = pd.read_csv(path, parse_dates=['datetime'], dtype={'instrument': str},
                         float_precision='round_trip').set_index(['datetime', 'instrument'])
    matrix = matrix[matrix.index.isin(expected.index)]
    return [name for name in matrix if compare(expected, matrix[name], atol=1e-7, rtol=1e-6)['equivalent']]


def exact_alpha20_duplicates(bundle, initial):
    import numpy as np
    import pandas as pd

    receipt = read(bundle / 'factor_metadata.json')
    if not receipt:
        return None
    if not receipt['factors']:
        return []
    path = bundle / 'generated_factors.csv'
    if digest(path) != receipt['matrix_sha256']:
        raise ValueError('The frozen matrix changed before duplicate adjudication.')
    matrix = pd.read_csv(path, parse_dates=['datetime'], dtype={'instrument': str},
                         float_precision='round_trip').set_index(['datetime', 'instrument'])
    keys = initial.index.reorder_levels(['datetime', 'instrument'])
    common = matrix.reindex(keys)
    initial_columns = [initial[name].to_numpy(dtype=float) for name in initial]
    initial_expressions = {re.sub(r'\s+', '', expression) for expression in read_alpha20().values()}
    return [name for name, spec in receipt['factors'].items()
            if (re.sub(r'\s+', '', spec.get('expression', '')) in initial_expressions
                or any(np.array_equal(common[name].to_numpy(dtype=float), baseline, equal_nan=True)
                       for baseline in initial_columns))]


def export_direct(path, run, bundle, submission, has_reference):
    selected = read(run / 'selection.json')
    cutoff = datetime.fromisoformat(read(path / 'supervisor.json')['deadline_utc'])
    complete = selected and datetime.fromisoformat(selected['finished_at_utc']) <= cutoff
    factors = [selected['factor']] if complete else []
    bundle.mkdir()
    library = {'method': 'autoquant', 'selection': 'direct_deepseek' if factors else 'alpha20_only',
               'factors': factors, 'deadline': cutoff.isoformat()}
    panel = aq_matrix(library, RESEARCH / 'qlib_cn', FEEDBACK_END) if factors else None
    save_matrix(bundle, library, panel)
    if has_reference:
        submission.mkdir()
        seed = read(run / 'seed.json')
        if seed:
            values = aq_matrix({'factors': [seed]}, RESEARCH / 'qlib_cn', FEEDBACK_END)
            save_submission(submission, values[seed['name']], {'status': 'FROZEN', 'factor': seed})
        else:
            write(submission / 'submission.json', {'status': 'NO_VALID_CANDIDATE'})


def prepare_final(path, dest, method, has_reference, seed, window, formal_task=None):
    from .prefix import audit
    from .holdout import replay

    native = method == 'rd_agent'
    if native:
        sys.path.insert(0, str(RD_SOURCE))
        os.environ.update(LITELLM_LOCAL_MODEL_COST_MAP='true', CACHE_WITH_PICKLE='false')
        from . import rd_agent_guided

        sys.modules.setdefault('rd_agent_guided', rd_agent_guided)
    run = path / ('native' if native else 'research')
    bundle = dest / 'frozen'
    submission = dest / 'seed_submission'
    if method in CORE_METHODS:
        if not (bundle / 'factor_metadata.json').is_file():
            export('rd-agent' if native else method, run, bundle,
                   alias_collisions=True, allow_completed_before_error=True)
        if has_reference and not (submission / 'submission.json').is_file():
            if formal_task:
                try:
                    freeze_seed(run, submission, method, seed, formal_task)
                except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
                    write(submission / 'submission.json', {'status': 'SEED_REPLAY_ERROR', 'error': str(exc)})
            else:
                freeze_seed(run, submission, method, seed)
    elif not (bundle / 'factor_metadata.json').is_file():
        export_direct(path, run, bundle, submission, has_reference)
    audit_file = dest / 'prefix_audit.json'
    if not audit_file.is_file():
        audit(bundle, audit_file, seed)
    proof = read(audit_file)
    if proof['status'] != 'PASS':
        raise ValueError('The frozen final library failed prefix invariance.')
    if not (dest / 'holdout_factors' / 'factor_metadata.json').is_file():
        replay(bundle, dest / 'holdout_factors', seed=seed, run=True, prefix_audit=audit_file, window=window)


def official(output, *, seed, bundle=None, control=None, window=None):
    if 'methods' in output.resolve().parts:
        raise ValueError('Independent evaluation output must be outside method workspaces.')
    result = output / 'result.json'
    cached = read(result)
    selection = 'alpha20_plus_generated' if bundle else 'rd_agent_alpha20'
    supplied = [digest(bundle / name) for name in ('generated_factors.csv', 'factor_metadata.json')] if bundle else None
    if cached.get('status') == 'COMPLETED':
        control_result = cached.get('control', {}).get('result')
        if (cached.get('profile') != 'rd_agent_common' or cached.get('factor_set') != selection
                or cached.get('dataset_sha256') != DATA_SIG or cached.get('seed_override') != seed
                or cached.get('independent_window') != window or cached.get('factor_input_sha256') != supplied
                or (control and (not control_result or Path(control_result) != control / 'result.json'))):
            raise ValueError(f'Evaluation receipt does not match the frozen inputs at {output}. Use a new attempt.')
    else:
        print(f'Evaluating {output}', flush=True)
        command = [sys.executable, '-B', '-X', 'utf8', '-m', 'app.cli', 'evaluate', '--official-pipeline',
                   '--profile', 'rd_agent_common', '--dataset-root', str(DATA), '--layout', 'native',
                   '--data-source', 'community', '--dataset-version', 'chenditc-2026-12-01',
                   '--readiness-mode', 'qlib_native_compatible', '--seed', str(seed), '--data-workers', '2',
                   '--lightgbm-threads', '12', '--output-dir', str(output)]
        if bundle:
            command += ['--factor-set', 'alpha20_plus_generated', '--features', str(bundle / 'generated_factors.csv'),
                        '--factor-metadata', str(bundle / 'factor_metadata.json'), '--compare-to', str(control)]
        else:
            command += ['--factor-set', 'rd_agent_alpha20']
        if window:
            command += ['--holdout', '--holdout-window', *window]
        with output.with_suffix('.log').open('ab') as log:
            subprocess.run(command, cwd=ROOT, env=clean_environment(seed), stdout=log, stderr=subprocess.STDOUT, check=True)
    return read(result)['metrics']['values']


def common_control(batch, split, window, seed):
    from importlib.metadata import version
    from app.cli.config import read_yaml
    from app.cli.official_qlib import load_profile

    standalone = batch / 'evaluations' / split / 'alpha20'
    standalone.parent.mkdir(parents=True, exist_ok=True)
    archive = ROOT / 'runs/hypothesis_benchmark/native-real-d002-01'
    candidate = archive / ('alpha20-holdout-seed-42' if window else 'alpha20-seed-42')
    archived_result = candidate / 'result.json'
    result = read(archived_result)
    profile, _, _ = load_profile('rd_agent_common')
    initial = read_alpha20()
    fields = (result.get('dataset_receipt') or {}).get('fields', {}).get('feature', {})
    matches = (
        result.get('status') == 'COMPLETED' and result.get('profile') == profile['profile']
        and result.get('mode') == 'autoquant' and result.get('factor_set') == 'rd_agent_alpha20'
        and result.get('workflow_sha256') == profile['workflow_sha256']
        and result.get('dataset_sha256') == DATA_SIG and result.get('dataset_source') == 'community'
        and result.get('independent_window') == window and result.get('seed_override') == seed
        and result.get('python_hash_seed') == str(seed) and fields.get('columns') == list(initial)
        and fields.get('expressions') == list(initial.values())
        and (result.get('model') or {}).get('qlib_params', {}).get('num_threads') == 12
        and result.get('dependencies') == {name: version(name) for name in
                                           ('pyqlib', 'lightgbm', 'numpy', 'pandas', 'scipy', 'mlflow')}
    )
    if matches:
        workflow = read_yaml(candidate / 'workflow.effective.yaml')
        matches = workflow['qlib_init']['kernels'] == 2
        if window:
            matches = matches and read(candidate / 'holdout_data_impact.json').get('exposure') == []
    if matches:
        baseline, metrics = candidate, result['metrics']['values']
    else:
        baseline, metrics = standalone, official(standalone, seed=seed, window=window)
    write(standalone.parent / 'control.json', {'path': str(baseline / 'result.json'),
                                               'sha256': digest(baseline / 'result.json'),
                                               'reused_archived_control': bool(matches)})
    return baseline, metrics


def freeze_batch(root, destination, tasks, methods, seed, window, *, formal=False, sources=None):
    outcomes = {}
    for task in tasks:
        identifier = task['task_id']
        for method in methods:
            source = sources[identifier, method] if sources else root
            leaf = source / 'methods' / method / identifier / f'seed-{seed}'
            dest = destination / 'evaluations' / method / identifier / f'seed-{seed}'
            recovery = leaf / 'recorder_recovery'
            if (recovery / 'recovery.json').is_file():
                leaf = recovery
            status = read(leaf / 'launch_result.json').get('status', 'PENDING')
            if status != 'PENDING' and read(leaf / 'task_input.json') != public_task(task):
                raise ValueError(f'Frozen task input differs for {identifier}/{method}.')
            outcomes[identifier, method] = (leaf, dest, status)
            summary = read(leaf / 'research/summary.json') if method == 'autoquant' else {}
            completed_before_error = (status in ('ERROR', 'UNRECOVERABLE_FAILURE') and method == 'autoquant'
                                      and summary.get('budget', {}).get('completed_experiments_in_budget', 0) > 0)
            if formal and status == 'ERROR' and method == 'rd_agent':
                completed_before_error = any(leaf.glob('native/log/*/__session__/*/*_feedback'))
            if status not in ('COMPLETED', 'BUDGET_EXHAUSTED', 'INSUFFICIENT_REMAINING_BUDGET',
                              'CORRECT_REJECTION') and not completed_before_error:
                continue
            dest.mkdir(parents=True, exist_ok=True)
            print(f'Freezing and auditing {identifier}/{method}', flush=True)
            python = RD_PYTHON if method == 'rd_agent' else sys.executable
            with (dest / 'freeze.log').open('ab') as log:
                code = subprocess.run(
                    [str(python), '-B', '-X', 'utf8', '-m', 'benchmarks.factor_research_v2.evaluation', '_freeze', str(leaf), str(dest), method,
                     'reference' if task['reference'] else 'invalid', str(seed), *window,
                     *([identifier] if formal else [])],
                    cwd=dest, env=clean_environment(seed), stdout=log, stderr=subprocess.STDOUT
                ).returncode
            if code:
                outcomes[identifier, method] = (leaf, dest, 'EVALUATION_ERROR')
    return outcomes


def native_evidence(leaf, dest, method):
    clock = read(leaf / 'supervisor.json')
    frozen = read(dest / 'frozen/best_factor_library.json')
    evidence = {'selected_native_metrics': frozen.get('native'),
                'worker_log': str(leaf / 'worker.log'), 'run_receipt': clock}
    if method == 'autoquant':
        summary = read(leaf / 'research/summary.json')
        evidence.update(reason=summary.get('decision_reason'), decision=summary.get('factor_decision'),
                        usage=summary.get('budget', {}))
        if (leaf / 'recovery.json').is_file():
            evidence['recovery'] = read(leaf / 'recovery.json')
    elif method == 'rd_agent':
        evidence.update(usage=read(dest / 'frozen/native_usage.json'),
                        feasibility=read(leaf / 'native/guided_feasibility.json'))
    elif (leaf / 'research/trajectory.json').is_file():
        import json
        rows = json.loads((leaf / 'research/trajectory.json').read_text(encoding='utf-8'))
        evidence['usage'] = {key: sum(row[key] for row in rows) for key in ('input_tokens', 'output_tokens')}
        evidence['trajectory'] = str(leaf / 'research/trajectory.json')
    return evidence


def evaluate(batch, destination, recoveries=()):
    import psutil

    process = psutil.Process()
    process.cpu_affinity(process.cpu_affinity()[:12])
    manifest = read(batch / 'task_manifest.json')
    tasks = manifest['tasks']
    seed = manifest['seed']
    if type(seed) is not int or seed not in range(42, 47):
        raise ValueError('Unsupported seed in the frozen batch.')
    if sha(tasks) != manifest.get('tasks_sha256'):
        raise ValueError('The frozen task list changed.')
    methods = manifest['methods']
    if not methods or not set(methods) <= set(METHODS):
        raise ValueError('Unknown V2 method in the frozen batch.')
    sources, source_evidence = None, None
    if recoveries:
        from .formal_registration import terminal_sources

        sources, source_evidence = terminal_sources(batch, manifest, recoveries)
    else:
        statuses = read(batch / 'pilot_status.json')
        if any(f'{task["task_id"]}/{method}' not in statuses for task in tasks for method in methods):
            raise ValueError('Finish all research workers before starting independent evaluation.')
    phase = manifest.get('split', 'development')
    window = manifest.get('holdout_window') or read(DIRECTORY / 'manifest.json')['common_evaluation']['pilot_holdout_window']
    if phase == 'formal':
        from .formal_registration import verify_freeze

        registry = read(DIRECTORY / 'manifest.json')
        if (manifest.get('formal_freeze') != verify_freeze(registry)
                or window != registry['common_evaluation']['formal_holdout_window']):
            raise ValueError('Formal evaluation inputs differ from the recorded research freeze.')
    freeze_options = {'formal': True} if phase == 'formal' else {}
    if sources:
        freeze_options['sources'] = sources
    outcomes = freeze_batch(batch, destination, tasks, methods, seed, window, **freeze_options)
    duplicate_checks = {}
    if phase == 'formal':
        initial = aq_matrix({'factors': [{'name': name, 'expression': expression}
                                        for name, expression in read_alpha20().items()]},
                            RESEARCH / 'qlib_cn', FEEDBACK_END)
        for key, (_, dest, _) in outcomes.items():
            duplicate_checks[key] = exact_alpha20_duplicates(dest / 'frozen', initial)
    blocks = {}
    for split in ('common', 'holdout'):
        holdout = split == 'holdout'
        baseline, controls = common_control(destination, split, window if holdout else None, seed)
        references = reference_bundles(destination / 'evaluations', tasks, window, holdout=holdout, split=phase)
        rows = []
        for task in tasks:
            identifier = task['task_id']
            bundle, expected = references.get(identifier, (None, None))
            seed_metrics, seed_error = None, None
            if bundle is not None:
                try:
                    seed_metrics = official(bundle.parent / 'evaluation', seed=seed, bundle=bundle,
                                            control=baseline, window=window if holdout else None)
                except (OSError, ValueError, subprocess.CalledProcessError) as exc:
                    seed_error = str(exc)
            for method in methods:
                leaf, dest, status = outcomes[identifier, method]
                frozen = read(dest / 'frozen/best_factor_library.json')
                selected_count = len(frozen.get('factors', []))
                final, error = None, None
                verified_before_error = (status in ('ERROR', 'UNRECOVERABLE_FAILURE')
                                         and read(dest / 'prefix_audit.json').get('status') == 'PASS'
                                         and (dest / 'holdout_factors/factor_metadata.json').is_file())
                if status in ('COMPLETED', 'BUDGET_EXHAUSTED', 'INSUFFICIENT_REMAINING_BUDGET',
                              'CORRECT_REJECTION') or verified_before_error:
                    factor_input = dest / ('holdout_factors' if holdout else 'frozen')
                    try:
                        final = (official(dest / split, seed=seed, bundle=factor_input, control=baseline,
                                          window=window if holdout else None) if selected_count else controls)
                    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
                        error, status = str(exc), 'EVALUATION_ERROR'
                accuracy = None if holdout else adjudicate_seed(dest / 'seed_submission', expected)
                duplicates = duplicate_checks.get((identifier, method), [])
                distinct_count = selected_count - len(duplicates) if duplicates is not None else 0
                score_status = {'INSUFFICIENT_REMAINING_BUDGET': 'BUDGET_EXHAUSTED',
                                'CORRECT_REJECTION': 'COMPLETED'}.get(status, status)
                results = score(controls, seed_metrics, final, status=score_status, selected_count=distinct_count,
                                seed_accuracy=accuracy)
                results['execution_status'] = status
                if task['category'] in ('invalid', 'redundancy_and_negative_controls'):
                    results['effective_discovery'] = None
                if seed_error or error:
                    results['evaluation_errors'] = {'seed': seed_error, 'final': error}
                row = {'task_id': identifier, 'category': task['category'], 'method': method,
                       'random_seed': seed, 'selected_count': selected_count, split: results}
                if not holdout:
                    row['native'] = native_evidence(leaf, dest, method)
                    if sources:
                        row['research_batch'] = sources[identifier, method].name
                    if phase == 'formal':
                        row['exact_alpha20_duplicates'] = duplicates
                        row['seed_submission_status'] = read(dest / 'seed_submission/submission.json').get('status')
                    if identifier == 'D003':
                        duplicates = selected_seed_duplicates(dest / 'frozen', expected)
                        row['duplicate_rejected'] = duplicates == [] if duplicates is not None else None
                        row['selected_seed_duplicates'] = duplicates
                rows.append(row)
        blocks[split] = rows
        write(destination / f'{split}_results.json', rows)
    results = [{**common, 'holdout': holdout['holdout']} for common, holdout
               in zip(blocks['common'], blocks['holdout'], strict=True)]
    paired = paired_arr(results, 'autoquant', 'rd_agent')
    observed = {(row['task_id'], row['method']) for row in results
                if row['common']['execution_success'] and row['holdout']['execution_success']
                and row['common']['seed'] is not None and row['holdout']['seed'] is not None
                and (row['task_id'] == 'D003' or row['common']['seed_accuracy'] is not None)}
    pilot_passed = {(task, method) for task in ('D001', 'D002', 'D003') for method in CORE_METHODS} <= observed
    rates = {}
    for method in methods:
        group = [row['holdout'] for row in results if row['method'] == method]
        normal = [row['holdout'] for row in results
                  if row['method'] == method and row['category'] not in ('invalid', 'redundancy_and_negative_controls')]
        rates[method] = {'scheduled': len(group), 'execution_successes': sum(row['execution_success'] for row in group),
                         'normal_scheduled': len(normal),
                         'normal_holdout_observed': sum(row['effective_discovery'] is not None for row in normal),
                         'effective_discoveries': sum(row['effective_discovery'] is True for row in normal)}
    write(destination / 'evaluation_summary.json', {
        'holdout_window': window, 'scope': 'formal' if phase == 'formal' else 'development_replay_of_previous_holdout_window',
        **({'research_sources': source_evidence} if source_evidence else {}),
        'llm': read_model_receipt(manifest),
        'research_mode': manifest.get('research_mode', 'adaptive'),
        'statuses': dict(Counter(row['holdout']['execution_status'] for row in results)),
        'pilot_passed': pilot_passed, 'paired': paired, 'rates': rates, 'results': results,
    })


def main(argv=None):
    from filelock import FileLock

    add_backend_path()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('batch', type=Path)
    parser.add_argument('--attempt', help='Write a fresh evaluation under reevaluations/<attempt>.')
    parser.add_argument('--recovery', type=Path, nargs='+', default=(),
                        help='Read terminal executions from the named formal recovery batches.')
    args = parser.parse_args(argv)
    root = args.batch.resolve(strict=True)
    if not root.is_relative_to(OUTPUT):
        parser.error('Choose a V2 run directory.')
    if args.attempt and not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_-]{0,79}', args.attempt):
        parser.error('Invalid evaluation attempt ID.')
    destination = root / 'reevaluations' / args.attempt if args.attempt else root
    with FileLock(str(OUTPUT / 'native.lock'), timeout=0):
        destination.resolve().relative_to(root)
        if args.attempt:
            destination.mkdir(parents=True, exist_ok=False)
        evaluate(root, destination, tuple(path.resolve(strict=True) for path in args.recovery))


if __name__ == '__main__':
    if sys.argv[1:2] != ['_freeze']:
        raise SystemExit('Use python -m benchmarks.factor_research_v2.')
    add_backend_path()
    leaf, dest, method, category, seed, start, end, *formal = sys.argv[2:]
    prepare_final(Path(leaf), Path(dest), method, category == 'reference', int(seed),
                  [start, end], formal[0] if formal else None)
