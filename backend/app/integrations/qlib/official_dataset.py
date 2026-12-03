"""Adapters for alternate factor sets in the unchanged official sample protocol."""

import hashlib

import pandas as pd
from qlib.data.dataset import DatasetH
from qlib.data.dataset.handler import DataHandlerLP
from qlib.data.dataset.loader import DataLoader, QlibDataLoader
from qlib.utils import init_instance_by_config

from .external_features import align_official_matrix, load_matrix


class MatrixLoader(DataLoader):
    def __init__(self, base, matrix, segments):
        self.base, self.matrix, self.segments = base, matrix, segments
        self.fields = dict(base.fields)
        self.alignment = None

    def load(self, instruments=None, start_time=None, end_time=None):
        panel = self.base.load(instruments, start_time, end_time)
        scope = (instruments, start_time, end_time)
        baseline = self.matrix.get('base_expressions')
        source_fields = self.base.fields['feature']
        if baseline:
            source_fields = (list(baseline.values()), list(baseline))
            base_frame = QlibDataLoader(config=source_fields).load(*scope)
            panel, _ = align_official_matrix(panel, base_frame, append=False, segments=self.segments)
        expressions = self.matrix.get('expressions')
        if expressions:
            names, formulas = list(expressions), list(expressions.values())
            frame = QlibDataLoader(config=(formulas, names)).load(*scope)
        else:
            frame, _, _ = load_matrix(self.matrix['path'], self.matrix['metadata'], self.matrix['sha256'])
            names, formulas = list(frame), [None] * len(frame.columns)
        append = self.matrix['append']
        panel, self.alignment = align_official_matrix(panel, frame, append=append, segments=self.segments)
        base_formulas, base_names = source_fields if append else ([], [])
        self.fields['feature'] = ([*base_formulas, *formulas], [*base_names, *names])
        return panel


class AlignedDataset(DatasetH):
    def __init__(self, handler, segments, matrix, **kwargs):
        config = {**handler, 'kwargs': {**handler['kwargs'], 'init_data': False}}
        native = init_instance_by_config(config)
        native.data_loader = MatrixLoader(native.data_loader, matrix, segments)
        native.setup_data()
        super().__init__(handler=native, segments=segments, **kwargs)


def _fingerprint(obj, *, index):
    values = pd.util.hash_pandas_object(obj, index=index).to_numpy(dtype='<u8')
    return hashlib.sha256(values.tobytes()).hexdigest()


class DatasetReceipt:
    """Record the actual dataset seen by the model. Full frames are fixture-only."""

    def __init__(self, dataset, recorder, capture_panels=False, fingerprint_features=False):
        self.dataset, self.recorder, self.capture_panels = dataset, recorder, capture_panels
        self.fingerprint_features = fingerprint_features

    def generate(self):
        handler = self.dataset.handler
        loader = handler.data_loader
        receipt = {
            'fields': {group: {'expressions': list(expressions), 'columns': list(names)}
                       for group, (expressions, names) in loader.fields.items()},
            'handler': type(handler).__name__, 'process_type': handler.process_type,
            'infer_processors': [type(p).__name__ for p in handler.infer_processors],
            'learn_processors': [type(p).__name__ for p in handler.learn_processors],
            'matrix_alignment': getattr(loader, 'alignment', None), 'samples': {},
        }
        panels = {}
        for segment in self.dataset.segments:
            receipt['samples'][segment] = {}
            for key in (DataHandlerLP.DK_R, DataHandlerLP.DK_I, DataHandlerLP.DK_L):
                frame = self.dataset.prepare(segment, col_set=['feature', 'label'], data_key=key)
                receipt['samples'][segment][key] = {
                    'rows': len(frame), 'index_sha256': _fingerprint(frame.index, index=False),
                    'label_sha256': _fingerprint(frame['label'], index=True),
                    'feature_coverage': {
                        name: float(coverage) for name, coverage in frame['feature'].notna().mean().dropna().items()
                    },
                }
                if self.capture_panels:
                    panels[f'{segment}/{key}'] = frame
                if self.fingerprint_features:
                    receipt['samples'][segment][key]['feature_sha256'] = _fingerprint(frame['feature'], index=True)
        artifacts = {'dataset_receipt.pkl': receipt}
        if self.capture_panels:
            artifacts['fixture_panels.pkl'] = panels
        self.recorder.save_objects(**artifacts)
