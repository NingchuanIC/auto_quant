import numpy as np
from qlib.data.dataset.processor import Processor

from .factor_values import InvalidFactorValues, numeric_values


class CandidateNumericValidity(Processor):
    def __init__(self, columns, train_start, train_end):
        self.columns = columns
        self.train_start = train_start
        self.train_end = train_end

    def __call__(self, frame):
        if not self.columns:
            return frame
        features = [('feature', key) for key in self.columns]
        values = frame.loc[:, features]
        dates = frame.index.get_level_values('datetime')
        training = values.loc[(dates >= self.train_start) & (dates <= self.train_end)].to_numpy()
        observed = np.isfinite(training).any(axis=0)
        if not observed.all():
            invalid = ', '.join(key for key, usable in zip(self.columns, observed) if not usable)
            raise InvalidFactorValues(f'训练窗内候选因子无有限值：{invalid}')
        if not np.isinf(values.to_numpy()).any():
            return frame
        frame = frame.copy()
        frame[features] = numeric_values(values)
        return frame

    def is_readonly(self):
        return True


class ControlFeatureSelector(Processor):
    """Drop experiment-only columns while retaining the shared sample index."""
    def __init__(self, count, only=None):
        self.count = count
        self.only = only

    def __call__(self, frame):
        only = getattr(self, 'only', None)
        columns = range(self.count) if only is None else (only,)
        return frame.drop(columns=[('feature', f'NEW_{i + 1}') for i in columns])
