from qlib.data.dataset.processor import Processor


class ControlFeatureSelector(Processor):
    """Drop experiment-only columns while retaining the shared sample index."""
    def __init__(self, count):
        self.count = count

    def __call__(self, frame):
        return frame.drop(columns=[('feature', f'NEW_{i + 1}') for i in range(self.count)])
