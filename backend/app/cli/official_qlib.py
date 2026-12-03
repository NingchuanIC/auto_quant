"""Headless entry point for pinned Microsoft Qlib benchmarks."""

import asyncio
import hashlib
import json
import logging
import os
from datetime import date, datetime, timezone
from importlib.metadata import version
from pathlib import Path
from uuid import uuid4

import yaml

from .config import BACKEND, PROFILE_FILE, read_yaml, write_json

PROFILES = ('qlib_alpha158_lightgbm', 'qlib_alpha360_lightgbm', 'rd_agent_common')
FEATURE_SETS = ('alpha158', 'alpha360', 'rd_agent_alpha20', 'rd_agent_generated',
                'autoquant_generated', 'alpha158_plus_autoquant', 'alpha20_plus_generated')
LAYOUTS = ('auto', 'native', 'field-first')
DATA_SOURCES = ('unspecified', 'original', 'community', 'user')


def load_profile(name):
    if name not in PROFILES:
        raise ValueError('Select a Qlib official profile with --profile.')
    directory = BACKEND / 'configs' / 'benchmark'
    profile = read_yaml(directory / f'{name}.yaml')
    source = (directory / profile['workflow']).read_bytes()
    if hashlib.sha256(source).hexdigest() != profile['workflow_sha256']:
        raise ValueError('Pinned Qlib workflow SHA-256 does not match the profile.')
    # Use the ISO dates accepted by Qlib and keep the worker envelope JSON serializable.
    workflow = json.loads(json.dumps(yaml.safe_load(source), default=str))
    return profile, source, workflow


def matrix_for(args, workflow, dataset_sha256):
    base = workflow['task']['dataset']['kwargs']['handler']['class'].lower()
    selection = args.factor_set or ('rd_agent_alpha20' if args.profile == 'rd_agent_common' else base)
    append = selection == 'alpha158_plus_autoquant'
    append_alpha20 = selection == 'alpha20_plus_generated'
    generated = selection in ('rd_agent_generated', 'autoquant_generated', 'alpha158_plus_autoquant',
                              'alpha20_plus_generated')
    if generated:
        from app.integrations.qlib.external_features import load_matrix

        if not (args.features and args.factor_metadata):
            raise ValueError('Generated factor sets require --features and --factor-metadata.')
        if append and base != 'alpha158':
            raise ValueError('alpha158_plus_autoquant requires the Alpha158 protocol.')
        if append_alpha20 and args.profile != 'rd_agent_common':
            raise ValueError('alpha20_plus_generated requires the RD-Agent Common protocol.')
        _, metadata, hashes = load_matrix(args.features, args.factor_metadata)
        declared = metadata.get('dataset_sha256')
        if declared is not None and declared != dataset_sha256:
            raise ValueError('Factor metadata dataset_sha256 does not match the evaluation dataset.')
        matrix = {
            'path': str(args.features.resolve()), 'metadata': str(args.factor_metadata.resolve()),
            'sha256': hashes, 'append': append, 'source': metadata['source'], 'dataset_sha256': declared,
        }
        if append_alpha20:
            matrix.update(base_expressions=read_yaml(PROFILE_FILE)['alpha20'], append=True)
        return selection, matrix
    if args.features or args.factor_metadata:
        raise ValueError('Matrix files require a generated --factor-set.')
    if selection == base:
        return selection, None
    if selection == 'rd_agent_alpha20':
        expressions = read_yaml(PROFILE_FILE)['alpha20']
    else:
        from qlib.contrib.data.handler import Alpha158
        from qlib.contrib.data.loader import Alpha360DL

        formulas, names = (Alpha158.get_feature_config(None) if selection == 'alpha158'
                           else Alpha360DL.get_feature_config())
        expressions = dict(zip(names, formulas, strict=True))
    return selection, {'expressions': expressions, 'append': False}


def apply_matrix(workflow, matrix):
    dataset = workflow['task']['dataset']
    dataset['class'] = 'AlignedDataset'
    dataset['module_path'] = 'app.integrations.qlib.official_dataset'
    dataset['kwargs']['matrix'] = matrix


async def run_split(plan, output):
    from app.contracts.base import ExecutionContext
    from app.core.events import InMemoryEventBus
    from app.integrations.qlib.evaluation import QlibEvaluationBackend
    from app.integrations.qlib.experiment import QlibExperimentBackend

    identifier = str(uuid4())
    context = ExecutionContext(run_id=identifier, iteration_id='iteration-1', correlation_id=identifier)
    events = InMemoryEventBus()
    try:
        trained = await QlibExperimentBackend(events).execute_official(plan, context)
        result = await QlibEvaluationBackend(events).execute_official(plan, trained, context)
        result['dataset_receipt'] = json.loads((Path(output) / 'dataset_receipt.json').read_text(encoding='utf-8'))
        return result
    finally:
        (Path(output) / 'worker.log').write_text(
            '\n'.join(event.message for event in events.replay(identifier)) + '\n', encoding='utf-8')


def compare_contract(previous, current):
    for key in ('protocol_version', 'workflow_sha256', 'dataset_sha256', 'dependencies', 'seed_override', 'python_hash_seed'):
        if previous.get(key) != current.get(key):
            raise ValueError(f'Control run differs at {key}.')
    if previous['model']['qlib_params'] != current['model']['qlib_params']:
        raise ValueError('Control run differs at actual model parameters.')
    control, experiment = previous['dataset_receipt'], current['dataset_receipt']
    if not control or not experiment:
        raise ValueError('Comparisons require two AutoQuant official pipeline results with dataset receipts.')
    for key in ('handler', 'process_type', 'infer_processors', 'learn_processors'):
        if control[key] != experiment[key]:
            raise ValueError(f'Control run differs at dataset {key}.')
    for segment in ('train', 'valid', 'test'):
        for data_key in ('raw', 'infer', 'learn'):
            for property_name in ('rows', 'index_sha256', 'label_sha256'):
                if control['samples'][segment][data_key][property_name] != experiment['samples'][segment][data_key][property_name]:
                    raise ValueError(f'Control run differs at {segment}/{data_key}/{property_name}.')


def check_data(args):
    from app.integrations.qlib.official_data import inspect_dataset

    _, _, workflow = load_profile(args.profile)
    window = holdout_window(args)
    if args.holdout:
        if args.profile != 'rd_agent_common' or args.market != 'csi300':
            raise ValueError('Independent Holdout data audit uses Common CSI300.')
        apply_independent_window(workflow, window)
    if args.market == 'csi500':
        workflow['market'], workflow['benchmark'] = 'csi500', 'SH000905'
    report = inspect_dataset(args.dataset_root, workflow, layout=args.layout, source=args.data_source,
                             data_version=args.dataset_version, mode=args.readiness_mode)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report['ready'] else 2


def holdout_window(args):
    window = getattr(args, 'holdout_window', None)
    if window and not args.holdout:
        raise ValueError('--holdout-window requires --holdout.')
    return window or ('2023-01-01', '2024-12-31')


def apply_independent_window(workflow, window=('2023-01-01', '2024-12-31')):
    start, end = (date.fromisoformat(value).isoformat() for value in window)
    feedback_end = workflow['task']['dataset']['kwargs']['segments']['test'][1]
    if not feedback_end < start <= end:
        raise ValueError('Independent Holdout must follow the original research feedback window.')
    workflow['data_handler_config']['end_time'] = end
    workflow['port_analysis_config']['backtest'].update(start_time=start, end_time=end)
    dataset = workflow['task']['dataset']['kwargs']
    dataset['handler']['kwargs']['end_time'] = end
    dataset['segments']['test'] = [start, end]
    for record in workflow['task']['record']:
        if record['class'] == 'PortAnaRecord':
            record['kwargs']['config']['backtest'].update(start_time=start, end_time=end)
    return [start, end]


def evaluate_official(args):
    from app.integrations.qlib.official_data import inspect_dataset
    from app.integrations.qlib.official_workflow import initialization_options, train

    if not args.dataset_root or args.run or args.experiment_id or args.retrain:
        raise ValueError('Official evaluation requires --dataset-root and uses its own Recorder directory.')
    window = holdout_window(args)
    if args.holdout and (args.profile != 'rd_agent_common' or not args.official_pipeline
                         or args.factor_set not in ('rd_agent_alpha20', 'alpha20_plus_generated')):
        raise ValueError('Independent Holdout requires the Common pipeline and explicitly frozen Alpha20 factors.')
    if args.profile == 'rd_agent_common' and args.native_qlib:
        raise ValueError('Use --official-pipeline for the RD-Agent Common Evaluation protocol.')
    if args.native_qlib and any((args.factor_set, args.features, args.factor_metadata, args.compare_to)):
        raise ValueError('Factor set and control comparisons use --official-pipeline.')
    profile, source, workflow = load_profile(args.profile)
    if version('pyqlib') != profile['qlib_version']:
        raise ValueError(f'Official profiles require pyqlib=={profile["qlib_version"]}.')
    if args.seed is not None and not 0 <= args.seed <= 2147483647:
        raise ValueError('--seed must be in the range 0 to 2147483647.')
    if args.data_workers is not None and args.data_workers < 1:
        raise ValueError('--data-workers must be positive.')
    report = inspect_dataset(args.dataset_root, workflow, layout=args.layout, source=args.data_source,
                             data_version=args.dataset_version, mode=args.readiness_mode)
    if not report['ready']:
        raise ValueError('Dataset readiness failed. Run check-qlib-data for details. ' + ' | '.join(report['errors'][:4]))
    evaluation_window = apply_independent_window(workflow, window) if args.holdout else None
    if args.holdout and args.factor_metadata:
        metadata = json.loads(args.factor_metadata.read_text(encoding='utf-8-sig'))
        if metadata.get('window') != 'independent_holdout_recomputed':
            raise ValueError('Independent Holdout requires a separately recomputed factor matrix.')
        if getattr(args, 'holdout_window', None) and metadata.get('evaluation_window') != evaluation_window:
            raise ValueError('The recomputed factor matrix must match the requested Holdout window.')
    holdout_audit = None
    if args.holdout:
        holdout_audit = inspect_dataset(args.dataset_root, workflow, layout=args.layout, source=args.data_source,
                                        data_version=args.dataset_version, mode=args.readiness_mode)
        if not holdout_audit['ready']:
            raise ValueError('Independent Holdout readiness failed. ' + ' | '.join(holdout_audit['errors'][:4]))
    selection, matrix = matrix_for(args, workflow, report['sha256'])
    if matrix:
        apply_matrix(workflow, matrix)
    name = f'{args.profile}_{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}_{uuid4().hex[:6]}'
    output = (args.output_dir or Path('runs') / name).resolve()
    output.mkdir(parents=True, exist_ok=False)
    (output / 'workflow.upstream.yaml').write_bytes(source)
    write_json(output / 'dataset_readiness.json', report)
    if holdout_audit:
        write_json(output / 'holdout_dataset_readiness.json', holdout_audit)
    workflow['qlib_init']['provider_uri'] = report['provider_uri']
    if args.data_workers is not None:
        workflow['qlib_init']['kernels'] = args.data_workers
    threads = getattr(args, 'lightgbm_threads', None)
    if threads is not None:
        if threads < 1 or workflow['task']['model']['class'] != 'LGBModel':
            raise ValueError('A positive thread count and a LightGBM workflow are required.')
        workflow['task']['model']['kwargs']['num_threads'] = threads
    if args.seed is not None:
        workflow['task']['model']['kwargs']['seed'] = args.seed
    plan = {
        'profile': profile['profile'], 'qlib_version': profile['qlib_version'], 'workflow': workflow,
        'tracking': str(output / 'mlruns'), 'dataset': report, 'audit_dataset': args.audit_dataset,
    }
    effective = {**workflow, 'qlib_init': initialization_options(plan)}
    (output / 'workflow.effective.yaml').write_text(
        yaml.safe_dump(effective, sort_keys=False), encoding='utf-8', newline='\n')
    manifest = {
        'status': 'STARTED', 'mode': 'native' if args.native_qlib else 'autoquant',
        **profile, 'dataset_sha256': report['sha256'], 'dataset_source': args.data_source,
        'factor_set': selection, 'seed_override': args.seed, 'tracking_uri': (output / 'mlruns').as_uri(),
        'python_hash_seed': os.environ.get('PYTHONHASHSEED'),
        'evaluation_window_kind': 'independent_holdout' if evaluation_window else 'research_feedback',
        'independent_window': evaluation_window,
        'factor_input_sha256': matrix.get('sha256') if matrix else None,
        'dependencies': {name: version(name) for name in ('pyqlib', 'lightgbm', 'numpy', 'pandas', 'scipy', 'mlflow')},
    }
    write_json(output / 'result.json', manifest)
    logging.basicConfig(filename=output / 'run.log', encoding='utf-8', level=logging.INFO)
    import time

    started = time.monotonic()
    try:
        result = train(plan) if args.native_qlib else asyncio.run(run_split(plan, output))
        manifest.update(result)
        if holdout_audit and holdout_audit['compatibility_exception']:
            from .holdout_impact import audit_holdout_positions
            impact = audit_holdout_positions(output, result, holdout_audit['audited_anomalies']['missing_change_with_close'])
            write_json(output / 'holdout_data_impact.json', impact)
            if impact['exposure']:
                raise ValueError('The audited listing-day exception affected actual holdings, valuation or fills.')
        if args.profile == 'rd_agent_common':
            from .metrics import normalize

            metrics = manifest['metrics']
            metrics['values'] = normalize(metrics['raw_metrics'], metrics['raw_keys'])
            metrics['cr_formula'] = 'ARR / abs(MDD)'
        if args.compare_to:
            control_path = args.compare_to.resolve()
            if control_path.is_dir():
                control_path = control_path / 'result.json'
            control = json.loads(control_path.read_text(encoding='utf-8'))
            if control.get('status') != 'COMPLETED':
                raise ValueError('Control run must be complete.')
            compare_contract(control, manifest)
            manifest['control'] = {'result': str(control_path), 'sample_alignment': 'MATCHED'}
    except BaseException as exc:
        manifest['elapsed_seconds'] = time.monotonic() - started
        manifest['status'] = 'CANCELLED' if isinstance(exc, KeyboardInterrupt) else 'ERROR'
        write_json(output / 'result.json', manifest)
        raise
    manifest['status'] = 'COMPLETED'
    manifest['elapsed_seconds'] = time.monotonic() - started
    write_json(output / 'result.json', manifest)
    print(json.dumps({'output': str(output), 'metrics': result['metrics']['values']}, ensure_ascii=False))
    return 0
