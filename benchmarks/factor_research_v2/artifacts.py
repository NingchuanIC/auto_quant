"""Freeze a completed benchmark choice and export its new factors for Common Qlib."""

import csv
from datetime import datetime, timezone
import math
import os
from pathlib import Path
import pickle
from tempfile import TemporaryDirectory
import uuid

from .data_view import sha256_file as digest


from .common import RESEARCH, ROOT, add_backend_path, read, write

DATA = ROOT / 'datasets/stock/qlib_cn'
DATA_SIG = '8a56dc5f1c1543ac782ee9d777439f78b895416eee1d28567d49918d252697b1'


def aq_recovered(run):
    """Rebuild export inputs from committed records after a supervisor stopped the worker."""
    import sqlite3
    import yaml
    add_backend_path()
    from app.cli.artifacts import redact
    from app.cli.result import Results
    from app.research_v2.seed_lineage import seed_study
    from app.research_v2.store import Records

    stop = read(run.parent / 'supervisor.json')
    if stop['status'] not in ('BUDGET_EXHAUSTED', 'CANCELLED', 'UNRECOVERABLE_FAILURE'):
        raise ValueError('Missing summary for a run without a terminal supervisor record.')
    cutoff = datetime.fromisoformat(stop['deadline_utc'])
    frozen = yaml.safe_load((run / 'config.yaml').read_bytes())
    results = Results(frozen, run / 'outputs')
    candidates, errors, studies = [], [], []
    connection = sqlite3.connect((run / 'research.sqlite3').resolve(strict=True).as_uri()+'?mode=ro', uri=True)
    try:
        connection.execute('BEGIN')
        for sid, in connection.execute("SELECT session_id FROM records WHERE kind='session' ORDER BY rowid"):
            records = Records(connection, sid)
            results.ingest(records, cutoff)
            if study := seed_study(records):
                studies.append(study)
            candidates.extend({'session_id':sid, 'hypothesis_id':a['id'], 'factors':a['content']['factor_specifications']}
                              for a in records.items('artifact') if a['type'] == 'StageHypothesis')
            errors.extend(e for e in records.items('execution') if e['status'] in ('failed','canceled'))
    finally:
        connection.close()
    return {'status':stop['status'], 'budget':{'deadline_utc':cutoff.isoformat()},'best_experiment':results.best,
            'factor_decision':'ACCEPTED' if results.best else 'UNDETERMINED',
            'initial':frozen['initial_factors'],'batches':list(results.batches.values()),
            'candidates':candidates,'errors':errors,'seed_studies':redact(studies)}


def aq_library(run, *, allow_completed_before_error=False):
    summary = read(run / 'summary.json') if (run / 'summary.json').is_file() else aq_recovered(run)
    recoverable = (allow_completed_before_error and summary['status'] in ('ERROR', 'UNRECOVERABLE_FAILURE')
                   and (summary.get('budget') or {}).get('completed_experiments_in_budget', 0) > 0)
    if summary['status'] not in ('COMPLETED', 'BUDGET_EXHAUSTED', 'CANCELLED',
                                 'INSUFFICIENT_REMAINING_BUDGET', 'CORRECT_REJECTION') and not recoverable:
        raise ValueError('The AutoQuant run has no final benchmark result')
    best = summary.get('best_experiment')
    initial = summary['initial'] if 'initial' in summary else read(run / 'initial_factors.json')
    if not best:
        return {'method': 'autoquant', 'selection': 'alpha20_only', 'initial': initial, 'factors': []}
    cutoff = datetime.fromisoformat(summary['budget']['deadline_utc'])
    if not best['in_budget'] or datetime.fromisoformat(best['finished_at']) > cutoff:
        raise ValueError('Selected AutoQuant factor batch ended after the cutoff')
    names = {item['name'] for item in initial}
    discovered = [{'name': entry['name'], 'expression': entry['expression'], 'fields': entry['required_fields'],
                   'source_experiment': entry['source']} for entry in best['baseline'] if entry['name'] not in names]
    for item in best['factors']:
        factor = {'name': item['factor_name'], 'expression': item['qlib_expression'],
                  'fields': item['required_fields'], 'source_experiment': best['experiment_id']}
        if lineage := best.get('factor_lineage', {}).get(item.get('factor_id')):
            factor['lineage'] = lineage
        discovered.append(factor)
    return {'method': 'autoquant', 'selection': best['experiment_id'], 'initial': initial, 'factors': discovered,
            'completed_at': best['finished_at'], 'deadline': cutoff, 'native': best['comparable']['experiment']}


def rd_library(run, output):
    clock = read(run / 'benchmark_budget.json')
    start, cutoff = (datetime.fromisoformat(clock[key]) for key in ('started_at_utc', 'deadline_utc'))
    checkpoints = sorted((file for file in run.glob('log/*/__session__/*/*_feedback')
                          if file.is_file() and not file.is_symlink() and file.resolve().is_relative_to(run)
                          and datetime.fromtimestamp(file.stat().st_mtime, timezone.utc) <= cutoff),
                         key=lambda file: (int(file.parent.name), file.stat().st_mtime_ns))
    if not checkpoints:
        return {'method': 'rd-agent', 'selection': 'alpha20_only', 'factors': []}, None
    # The source is a local RD-Agent checkpoint. Generated code runs in an isolated container and cannot write it.
    with checkpoints[-1].open('rb') as stream:
        checkpoint = pickle.load(stream)
    trace = checkpoint.trace
    save_rd_progress(output, checkpoint, start)
    _, best = trace.get_sota_hypothesis_and_experiment()
    if best is None:
        return {'method': 'rd-agent', 'selection': 'alpha20_only', 'factors': []}, None
    import pandas as pd
    generated = (best.experiment_workspace.workspace_path / 'combined_factors_df.parquet').resolve()
    if not generated.is_relative_to(run) or not generated.is_file():
        raise ValueError('RD-Agent SOTA has no local frozen factor matrix')
    frame = pd.read_parquet(generated)
    if isinstance(frame.columns, pd.MultiIndex):
        frame = frame['feature']
    implementations = {}
    for experiment in [*best.based_experiments, best]:
        for task, workspace in zip(experiment.sub_tasks, experiment.sub_workspace_list):
            if workspace and 'factor.py' in workspace.file_dict:
                implementations[task.factor_name] = (task, workspace.file_dict['factor.py'])
    scripts = output / 'python'
    scripts.mkdir()
    collected = []
    for index, name in enumerate(frame.columns):
        task, code = implementations[name]
        src = scripts / f'{index:03d}.py'
        src.write_text(code, encoding='utf-8')
        collected.append({'name': name, 'implementation': src.relative_to(output).as_posix(),
                          'source_sha256': digest(src), 'fields_declared': task.variables,
                          'input_schema': ['open', 'close', 'high', 'low', 'volume', 'factor']})
    receipt = {'method': 'rd-agent', 'selection': str(generated.relative_to(run)), 'factors': collected,
               'checkpoint_sha256': digest(checkpoints[-1]), 'deadline': cutoff,
               'native': best.result.to_dict(), 'native_matrix_sha256': digest(generated)}
    return receipt, frame


def save_rd_progress(output, checkpoint, start):
    metrics = {'ic': 'IC', 'rank_ic': 'Rank IC',
               'arr': '1day.excess_return_with_cost.annualized_return',
               'ir': '1day.excess_return_with_cost.information_ratio'}
    timeline = [(index, step.end) for index, entries in sorted(checkpoint.loop_trace.items())
                for step in entries if checkpoint.steps[step.step_idx] == 'feedback']
    if len(timeline) != len(checkpoint.trace.hist):
        raise ValueError('Native feedback checkpoints and loop timestamps do not align')
    fields = ['elapsed_seconds', 'research_task_id', 'loop_id', 'candidate_count', 'completed_experiments',
              'training_attempts', 'decision', *[f'current_{key}' for key in metrics],
              'best_experiment_id', 'best_ic', 'best_arr', 'cumulative_tokens', 'cumulative_cost']
    best = {}
    completed = 0
    with (output / 'progress.csv').open('x', newline='', encoding='utf-8') as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        for (loop, finished), (experiment, feedback) in zip(timeline, checkpoint.trace.hist, strict=True):
            result = experiment.result
            current = {key: result.get(name) if result is not None else None for key, name in metrics.items()}
            completed += int(result is not None)
            if feedback.decision and result is not None:
                best = {'best_experiment_id': loop, 'best_ic': current['ic'], 'best_arr': current['arr']}
            writer.writerow({'elapsed_seconds': (finished - start).total_seconds(), 'research_task_id': loop,
                             'loop_id': loop, 'candidate_count': len(experiment.sub_tasks),
                             'completed_experiments': completed, **best,
                             'decision': ('FAILED' if result is None else 'ACCEPTED' if feedback.decision else 'REJECTED'),
                             **{f'current_{key}': value for key, value in current.items()}})


def rd_log_files(run, tag, cutoff):
    return sorted((path for path in (run / 'log').glob(f'**/{tag}/**/*.pkl')
                   if path.is_file() and not path.is_symlink() and path.resolve().is_relative_to(run)
                   and datetime.fromtimestamp(path.stat().st_mtime, timezone.utc) <= cutoff),
                  key=lambda path: (path.stat().st_mtime_ns, str(path)))


def save_rd_usage(run, output):
    clock = read(run / 'benchmark_budget.json')
    cutoff = datetime.fromisoformat(clock['deadline_utc'])

    end_of_time = datetime.max.replace(tzinfo=timezone.utc)
    usage_paths = rd_log_files(run, 'benchmark_provider_usage', end_of_time)
    usage, unreadable = [], []
    for path in usage_paths:
        try:
            item = pickle.loads(path.read_bytes())
        except (EOFError, pickle.UnpicklingError):
            unreadable.append(path.relative_to(run).as_posix())
            continue
        items = {key: item.get(key) for key in ('actual_model', 'input_tokens', 'output_tokens',
                                                'input_cache_hit_tokens', 'input_cache_miss_tokens', 'api_cost')}
        usage.append({**items, 'completed_at': datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat()})
    receipt = {'provider_completed_requests': len(usage),
               'provider_completed_requests_in_budget': sum(
                   datetime.fromisoformat(item['completed_at']) <= cutoff for item in usage),
               'training_attempts': len(rd_log_files(run, 'benchmark_qrun_started', end_of_time)),
               'training_attempts_in_budget': len(rd_log_files(run, 'benchmark_qrun_started', cutoff)),
               'unreadable_usage_receipts': unreadable, 'provider_usage': usage}
    for key in ('input_tokens', 'output_tokens', 'input_cache_hit_tokens', 'input_cache_miss_tokens'):
        values = [item.get(key) for item in usage]
        receipt[key] = sum(values) if values and all(type(value) is int and value >= 0 for value in values) else None
    amounts = [item.get('api_cost') for item in usage]
    receipt['reported_provider_cost'] = (sum(amounts) if amounts and
        all(type(value) in (int, float) and math.isfinite(value) and value >= 0 for value in amounts) else None)
    if (output / 'progress.csv').exists():
        with (output / 'progress.csv').open(encoding='utf-8', newline='') as stream:
            rows = list(csv.DictReader(stream))
        receipt.update(iterations=len(rows), candidate_count=sum(int(row['candidate_count']) for row in rows))
    write(output / 'native_usage.json', receipt)


def aq_matrix(library, dataset, end):
    add_backend_path()
    import qlib
    from qlib.data import D
    from app.integrations.qlib.expressions import compile_expression
    from app.integrations.qlib.guarded_ops import GUARDED_OPERATORS
    factors = library['factors']
    qlib.init(provider_uri=str(dataset), region='cn', kernels=1, expression_cache=None, dataset_cache=None,
              custom_ops=list(GUARDED_OPERATORS))
    frame = D.features(D.instruments('csi300'), [compile_expression(item['expression']) for item in factors],
                       start_time='2008-01-01', end_time=end, freq='day')
    return frame.set_axis([item['name'] for item in factors], axis='columns')


def save_matrix(output, library, frame, workflow='research'):
    initial_names = [*read_alpha20()]
    names = [factor['name'] for factor in library['factors']]
    if len(names) != len(set(names)) or set(names) & set(initial_names):
        raise ValueError('A frozen generated factor collides with Alpha20 or another factor')
    write(output / 'best_factor_library.json', {**library, 'initial_factor_names': initial_names,
                                               'dataset_sha256': DATA_SIG})
    matrix = output / 'generated_factors.csv'
    if frame is None:
        matrix.write_text('datetime,instrument\n', encoding='utf-8')
    else:
        if not frame.index.is_unique or set(frame.index.names) != {'datetime', 'instrument'} or list(frame.columns) != names:
            raise ValueError('Frozen factor panel has invalid keys or columns')
        frame.reorder_levels(['datetime', 'instrument']).sort_index().to_csv(matrix, float_format='%.17g')
    metadata = {'source': library['method'], 'dataset_sha256': DATA_SIG, 'matrix_sha256': digest(matrix),
                'window': workflow, 'selection': library['selection'],
                'factors': {item['name']: item for item in library['factors']}}
    if 'evaluation_window' in library:
        metadata['evaluation_window'] = library['evaluation_window']
    write(output / 'factor_metadata.json', metadata)


def read_alpha20():
    import yaml
    path = ROOT / 'backend/configs/benchmark/rd_agent_factor.yaml'
    return yaml.safe_load(path.read_bytes())['alpha20']


def aq_explicit_batches(run, output=None):
    summary = read(run / 'summary.json') if (run / 'summary.json').is_file() else aq_recovered(run)
    if output and 'candidates' in summary:
        write(output / 'candidate_factors.json', summary['candidates'])
        write(output / 'recovery.json', {'source':'committed_sqlite_read_only','status':summary['status'],
                                        'errors':summary['errors'],'batches':summary['batches']})
        if summary.get('seed_studies'):
            write(output / 'recovered_seed_lineage.json', {'schema_version': 1, 'studies': summary['seed_studies']})
    cutoff = datetime.fromisoformat(summary['budget']['deadline_utc'])
    batches = []
    documents = ([summary['batches']] if 'batches' in summary else
                 (read(path) for path in (run / 'iterations').rglob('metrics.json')))
    for entries in documents:
        for entry in entries:
            if entry['in_budget']:
                batches.append({**entry, 'finished_at': datetime.fromisoformat(entry['finished_at']),
                                'factors': [{'name': f['factor_name'], 'expression': f['qlib_expression'],
                                             'fields': f['required_fields'],
                                             **({'lineage': lineage} if (lineage := entry.get('factor_lineage', {}).get(f.get('factor_id'))) else {})}
                                            for f in entry['factors']],
                                'native': entry['comparable'].get('experiment', {})})
    return batches, cutoff, summary.get('factor_decision', 'UNDETERMINED')


def rd_explicit_batches(run, output):
    import pandas as pd

    clock = read(run / 'benchmark_budget.json')
    start, cutoff = (datetime.fromisoformat(clock[key]) for key in ('started_at_utc', 'deadline_utc'))
    save_rd_usage(run, output)
    candidates = []
    for path in rd_log_files(run, 'experiment generation', datetime.max.replace(tzinfo=timezone.utc)):
        source = path.relative_to(run).as_posix()
        try:
            tasks = pickle.loads(path.read_bytes())
        except (EOFError, pickle.UnpicklingError):
            candidates.append({'source': source, 'error': 'Truncated native candidate receipt'})
        else:
            candidates.append({'source': source,
                               'factors': [task.get_task_information_and_implementation_result() for task in tasks]})
    write(output / 'candidate_factors.json', candidates)
    checkpoints = sorted((path for path in (run / 'log').glob('*/__session__/*/*_feedback')
                          if path.is_file() and not path.is_symlink() and path.resolve().is_relative_to(run)
                          and datetime.fromtimestamp(path.stat().st_mtime, timezone.utc) <= cutoff),
                         key=lambda path: (int(path.parent.name), path.stat().st_mtime_ns))
    if not checkpoints:
        gate = run / 'guided_feasibility.json'
        return [], cutoff, 'REJECTED' if gate.is_file() and read(gate).get('decision') == 'reject' else 'UNDETERMINED'
    checkpoint = pickle.loads(checkpoints[-1].read_bytes())
    save_rd_progress(output, checkpoint, start)
    save_rd_usage(run, output)
    timeline = [(index, step.end) for index, entries in sorted(checkpoint.loop_trace.items())
                for step in entries if checkpoint.steps[step.step_idx] == 'feedback']
    batches = []
    for (loop, finished), (experiment, feedback) in zip(timeline, checkpoint.trace.hist, strict=True):
        if experiment.result is None or not experiment.sub_tasks:
            continue
        matrix = (experiment.experiment_workspace.workspace_path / 'combined_factors_df.parquet').resolve()
        if not matrix.is_relative_to(run) or not matrix.is_file():
            raise ValueError(f'Completed RD-Agent loop {loop} has no local evaluated factor panel.')
        columns = pd.read_parquet(matrix).columns
        if isinstance(columns, pd.MultiIndex):
            columns = columns.get_level_values(-1)
        factors = []
        for task, workspace in zip(experiment.sub_tasks, experiment.sub_workspace_list, strict=True):
            if task.factor_name in columns and workspace and 'factor.py' in workspace.file_dict:
                factors.append({'name': task.factor_name, 'formula': task.factor_formulation,
                                'fields_declared': task.variables, 'code': workspace.file_dict['factor.py']})
        batches.append({'experiment_id': str(loop), 'finished_at': finished, 'factors': factors,
                        'decision': 'ACCEPTED' if feedback.decision else 'REJECTED',
                        'native': experiment.result.to_dict(), 'reason': feedback.reason})
    decision = ('ACCEPTED' if any(batch['decision'] == 'ACCEPTED' for batch in batches) else
                'REJECTED' if batches else 'UNDETERMINED')
    return batches, cutoff, decision


def research_python_matrix(code, name, output, seed):
    import pandas as pd
    from .candidate import execute

    from .common import INPUTS

    projection = INPUTS / 'full'
    manifest = read(INPUTS / 'projection.json')
    expected = next(item['sha256'] for item in manifest['files']
                    if item['path'].replace('\\', '/').endswith('/full/daily_pv.h5'))
    if digest(projection / 'daily_pv.h5') != expected:
        raise ValueError('Research Python projection differs from the frozen manifest.')
    with TemporaryDirectory(dir=output.parent) as folder:
        work = Path(folder)
        result = work / 'factor.h5'
        source = work / 'factor.py'
        source.write_bytes(code.read_bytes())
        os.environ.update(RD_BENCH_RUN_ROOT=folder, RD_BENCH_RUN_ID=uuid.uuid4().hex,
                          PYTHONHASHSEED=str(seed),
                          FACTOR_CoSTEER_DATA_FOLDER=str(projection), FACTOR_CoSTEER_DATA_FOLDER_DEBUG=str(projection))
        execute(source, projection, result, 600, name)
        return pd.read_hdf(result)


def save_submission(output, series, submission):
    if not series.index.is_unique or set(series.index.names) != {'datetime', 'instrument'}:
        raise ValueError('Task submission has invalid index keys.')
    path = output / 'submitted_factor.csv'
    series.reorder_levels(['datetime', 'instrument']).sort_index().to_csv(path, float_format='%.17g', header=True)
    write(output / 'submission.json', {**submission, 'column': series.name, 'matrix_sha256': digest(path)})


def alias_colliding_factors(library):
    """Give duplicate column names distinct evaluation identities while preserving their formulas."""
    used = set(read_alpha20())
    reserved = used | {factor['name'] for factor in library['factors']}
    factors = []
    for index, factor in enumerate(library['factors'], 1):
        name = factor['name']
        if name in used:
            alias = f'V2_SELECTED_{index:03d}'
            while alias in reserved:
                alias += '_'
            factor = {**factor, 'original_name': name, 'name': alias}
            reserved.add(alias)
        used.add(factor['name'])
        factors.append(factor)
    return {**library, 'factors': factors}


def export(method, run, output, *, alias_collisions=False,
           allow_completed_before_error=False):
    if output.is_relative_to(run):
        raise ValueError('Export to an independent directory outside research state')
    output.mkdir(parents=True, exist_ok=False)
    if method == 'rd-agent':
        library, frame = rd_library(run, output)
        gate = run / 'guided_feasibility.json'
        if gate.is_file():
            library['guided_feasibility'] = read(gate)
            save_rd_usage(run, output)
        if alias_collisions:
            library = alias_colliding_factors(library)
            if frame is not None:
                frame = frame.set_axis([factor['name'] for factor in library['factors']], axis='columns')
    else:
        library = aq_library(run, allow_completed_before_error=allow_completed_before_error)
        if alias_collisions:
            library = alias_colliding_factors(library)
        if not (run / 'summary.json').is_file():
            recovered = aq_recovered(run)
            write(output/'candidate_factors.json', recovered['candidates'])
            write(output/'recovery.json', {key: recovered[key] for key in ('status','batches','errors')})
        research = RESEARCH / 'qlib_cn'
        frame = aq_matrix(library, research, '2020-08-01') if library['factors'] else None
        if (run / 'progress.csv').is_file():
            (output / 'progress.csv').write_bytes((run / 'progress.csv').read_bytes())
    save_matrix(output, library, frame)
