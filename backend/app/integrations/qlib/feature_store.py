"""Qlib-compatible reader for the field-first local feature store."""
from pathlib import Path
from qlib.data.storage.file_storage import FileFeatureStorage


class FieldFirstFeatureStorage(FileFeatureStorage):
    def __init__(self, instrument, field, freq, feature_root, **kwargs):
        super().__init__(instrument, field, freq, **kwargs)
        self.feature_root = Path(feature_root)
        self.file_name = f'{field.lower()}.{freq.lower()}/{instrument.lower()}.bin'

    @property
    def uri(self):
        return self.feature_root / self.file_name


def feature_provider_config(feature_root):
    return {'class': 'LocalFeatureProvider', 'module_path': 'qlib.data.data', 'kwargs': {
        'backend': {'class': 'FieldFirstFeatureStorage', 'module_path': 'app.integrations.qlib.feature_store',
                    'kwargs': {'feature_root': str(feature_root)}}}}


def feature_provider_options(provider, feature_root):
    if (Path(provider) / 'features' / 'sh000300' / 'close.day.bin').is_file():
        return {}
    return {'feature_provider': feature_provider_config(feature_root)}
