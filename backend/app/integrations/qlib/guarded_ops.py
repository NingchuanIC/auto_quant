"""Qlib operators for causal numeric guards and complete rolling windows."""

import numpy as np
from pandas import Series
from qlib.data.base import Expression
from qlib.data.ops import ElemOperator, NpElemOperator, PairOperator, Rolling


class IsFinite(NpElemOperator):
    def __init__(self, feature):
        super().__init__(feature, 'isfinite')


class FiniteOrZero(ElemOperator):
    def _load_internal(self, instrument, start_index, end_index, *args):
        values = self.feature.load(instrument, start_index, end_index, *args)
        return values.where(np.isfinite(values), 0)


class Float64(ElemOperator):
    def _load_internal(self, instrument, start_index, end_index, *args):
        return self.feature.load(instrument, start_index, end_index, *args).astype('float64')


class PositiveDiv(PairOperator):
    def _load_internal(self, instrument, start_index, end_index, *args):
        numerator, denominator = (
            item.load(instrument, start_index, end_index, *args) if isinstance(item, Expression) else item
            for item in (self.feature_left, self.feature_right)
        )
        valid = np.isfinite(denominator) & (denominator > 0)
        if isinstance(denominator, Series):
            denominator = denominator.where(valid)
        elif not valid:
            denominator = np.nan
        with np.errstate(divide='ignore', invalid='ignore', over='ignore'):
            result = np.divide(numerator, denominator)
        return result.where(np.isfinite(result))


class CompleteWindow(Rolling):
    def __init__(self, feature, window):
        super().__init__(feature, window, self.method)

    def _load_internal(self, instrument, start_index, end_index, *args):
        values = self.feature.load(instrument, start_index, end_index, *args)
        window = values.where(np.isfinite(values)).rolling(self.N, min_periods=self.N)
        return getattr(window, self.func)()


class FullMean(CompleteWindow):
    method = 'mean'


class FullStd(CompleteWindow):
    method = 'std'


class FullSum(CompleteWindow):
    method = 'sum'


GUARDED_OPERATORS = tuple({'class': operator.__name__, 'module_path': __name__} for operator in (
    IsFinite, FiniteOrZero, Float64, PositiveDiv, FullMean, FullStd, FullSum,
))
