"""Caches private to one benchmark output directory and one verified input view."""

import hashlib
import json
import os
from importlib.metadata import version
from pathlib import Path
from uuid import uuid4

import pandas as pd
from qlib.data.dataset.loader import DataLoader, QlibDataLoader


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()


def checksum(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def panel_digest(frame):
    # Parquet round trips can canonicalize NaN payload bits. LightGBM sees the
    # same missing value; keep every index, column and finite bit in the key.
    values = pd.util.hash_pandas_object(frame.mask(frame.isna()), index=True).to_numpy(dtype='<u8')
    return digest([list(frame.columns), list(map(str, frame.dtypes)), hashlib.sha256(values).hexdigest()])


def cache_identity(fingerprint, settings, protocol, segments, baseline, label):
    from lightgbm.basic import _LIB

    return digest([fingerprint, settings.model_dump(mode='json'), protocol.model_dump(mode='json'),
                   segments, baseline, label, os.environ.get('PYTHONHASHSEED'),
                   checksum(Path(_LIB._name)),
                   {name: version(name) for name in ('pyqlib', 'lightgbm', 'numpy', 'pandas', 'pyarrow')},
                   {name: checksum(Path(__file__).with_name(name)) for name in
                    ('research_cache.py', 'train_worker.py', 'processors.py', 'expressions.py',
                     'labels.py', 'evaluation_worker.py')}])


class SharedLoader(DataLoader):
    """Load immutable base fields once. Both handlers receive independent copies."""

    def __init__(self, root, key, base, names, additions, label):
        self.root, self.key = root, key
        self.base = QlibDataLoader(config={'feature': (base, names), 'label': ([label], ['LABEL0'])})
        self.extra = QlibDataLoader(config=(additions, [f'NEW_{i+1}' for i in range(len(additions))]))
        self.panel = None

    def load(self, instruments=None, start_time=None, end_time=None):
        if self.panel is None:
            scope = (instruments, start_time, end_time)
            path = self.root / (digest([self.key, scope]) + '.parquet')
            stamp = path.with_suffix('.sha256')
            if stamp.is_file() and path.is_file() and stamp.read_text() == checksum(path):
                base = pd.read_parquet(path)
            else:
                base = self.base.load(*scope)
                temporary = path.with_suffix('.' + uuid4().hex + '.tmp')
                base.to_parquet(temporary)
                fingerprint = checksum(temporary)
                temporary.replace(path)
                stamp_tmp = temporary.with_suffix('.sum')
                stamp_tmp.write_text(fingerprint)
                stamp_tmp.replace(stamp)
            extra = self.extra.load(*scope)
            self.panel = pd.concat({'feature': pd.concat([base['feature'], extra], axis=1),
                                    'label': base['label']}, axis=1).sort_index()
        return self.panel.copy()


def control_files(tracking, group):
    artifacts = tracking / group['experiment_id'] / group['recorder_id'] / 'artifacts'
    return {name: checksum(artifacts / name) for name in
            ('model.pkl', 'dataset_config.pkl', 'pred.pkl', 'label.pkl', 'validation_pred.pkl', 'validation_label.pkl')}


def completed_control(path, tracking):
    import yaml

    if path.is_file():
        try:
            receipt = json.loads(path.read_text(encoding='utf-8'))
            group = receipt['group']
            meta = yaml.safe_load((tracking / group['experiment_id'] / group['recorder_id'] / 'meta.yaml').read_bytes())
            if meta['status'] != 3 or not meta['end_time'] or meta['lifecycle_stage'] != 'active':
                return None
            if control_files(tracking, receipt['group']) == receipt['files']:
                return receipt
        except (OSError, KeyError, TypeError, ValueError, yaml.YAMLError):
            return None


def publish_control(path, tracking, group, label):
    receipt = {'group': group, 'label': label, 'files': control_files(tracking, group)}
    tmp = path.with_suffix('.' + uuid4().hex + '.tmp')
    tmp.write_text(json.dumps(receipt), encoding='utf-8')
    tmp.replace(path)
