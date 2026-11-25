from qlib.data.dataset.processor import Processor


class ControlFeatureSelector(Processor):
    """Drop experiment-only columns while retaining the shared sample index."""
    def __init__(self, count, only=None):
        self.count = count
        self.only = only

    def __call__(self, frame):
        only = getattr(self, 'only', None)
        columns = range(self.count) if only is None else (only,)
        return frame.drop(columns=[('feature', f'NEW_{i + 1}') for i in columns])
