"""Execution of the pinned Qlib task, either together or via AutoQuant's two workers."""

import copy
import os
from importlib.metadata import version
from pathlib import Path

from app.cli.config import write_json
from app.cli.metrics import QLIB_KEYS, finite


def initialization_options(plan):
    from .guarded_ops import GUARDED_OPERATORS

    options = dict(plan['workflow']['qlib_init'])
    options['custom_ops'] = [*GUARDED_OPERATORS, *(options.get('custom_ops') or [])]
    if plan['dataset']['layout'] == 'field-first':
        from .feature_store import feature_provider_config

        options['feature_provider'] = feature_provider_config(plan['dataset']['feature_root'])
    options['exp_manager'] = {
        'class': 'MLflowExpManager', 'module_path': 'qlib.workflow.expm',
        'kwargs': {'uri': Path(plan['tracking']).as_uri(), 'default_exp_name': plan['profile']},
    }
    return options


def initialize(plan):
    if version('pyqlib') != plan['qlib_version']:
        raise ValueError(f'Official profiles require pyqlib=={plan["qlib_version"]}.')
    os.environ.setdefault('MLFLOW_ALLOW_FILE_STORE', 'true')
    import qlib
    from .recorder_store import ensure_experiment

    ensure_experiment(plan['tracking'], plan['profile'])
    qlib.init(**initialization_options(plan))


def train(plan, *, split=False):
    initialize(plan)
    from qlib.model.trainer import task_train

    task = copy.deepcopy(plan['workflow']['task'])
    if split:
        task['record'] = [record for record in task['record'] if record['class'] == 'SignalRecord']
    if split or plan.get('fixture') or plan.get('audit_dataset'):
        task['record'].append({
            'class': 'DatasetReceipt', 'module_path': 'app.integrations.qlib.official_dataset',
            'kwargs': {'dataset': '<DATASET>', 'capture_panels': bool(plan.get('fixture')),
                       'fingerprint_features': bool(plan.get('audit_dataset'))},
        })
    rec = task_train(task, experiment_name=plan['profile'])
    ids = {'experiment_id': rec.experiment_id, 'recorder_id': rec.id}
    return ids if split else {**ids, **summarize(rec, capture=bool(plan.get('fixture') or plan.get('audit_dataset')))}


def evaluate(plan, trained):
    initialize(plan)
    from qlib.utils import init_instance_by_config
    from qlib.workflow import R

    ids = {key: trained[key] for key in ('experiment_id', 'recorder_id')}
    # The trained recorder is already persisted. Restarting it would call
    # MLflow log_param for cmd-sys.argv again with the evaluation worker's argv.
    rec = R.get_recorder(**ids)
    for record in copy.deepcopy(plan['workflow']['task']['record']):
        if record['class'] != 'SignalRecord':
            init_instance_by_config(record, recorder=rec).generate()
    result = summarize(rec, capture=False)
    # Keep the feature coverage report out of the bounded JSON-lines worker pipe.
    write_json(Path(plan['tracking']).parent / 'dataset_receipt.json', rec.load_object('dataset_receipt.pkl'))
    result.pop('dataset_receipt')
    return {**ids, **result}


def summarize(rec, *, capture):
    native = rec.list_metrics()
    missing = set(QLIB_KEYS.values()) - native.keys()
    if missing:
        raise ValueError(f'Qlib Recorder did not emit required metrics: {sorted(missing)}')
    model = rec.load_object('params.pkl')
    raw = {key: finite(native[key]) for key in QLIB_KEYS.values()}
    artifact_paths = rec.list_artifacts()
    for directory in ('sig_analysis', 'portfolio_analysis'):
        artifact_paths.extend(rec.list_artifacts(directory))
    return {
        'metrics': {'values': {name: raw[key] for name, key in QLIB_KEYS.items()}, 'raw_metrics': raw,
                    'raw_keys': QLIB_KEYS, 'annualization_factor': 238, 'risk_analysis_mode': 'sum'},
        'artifacts': sorted(artifact_paths),
        'model': {'qlib_params': model.params, 'booster_params': model.model.params,
                  'num_boost_round': model.num_boost_round, 'early_stopping_rounds': model.early_stopping_rounds,
                  'best_iteration': model.model.best_iteration},
        'dataset_receipt': rec.load_object('dataset_receipt.pkl') if capture else None,
    }
