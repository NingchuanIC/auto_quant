"""Forward close-to-close targets on the trading calendar used by Qlib."""
from typing import Literal

LabelHorizon = Literal[1, 5]


def label_expression(horizon_days: LabelHorizon) -> str:
    if type(horizon_days) is not int or horizon_days not in (1, 5):
        raise ValueError('预测目标仅支持 1 或 5 个交易日。')
    return f'Ref($close, -{1 + horizon_days})/Ref($close, -1)-1'


def label_description(horizon_days: LabelHorizon) -> str:
    return f't+1 收盘至 t+{1 + horizon_days} 收盘的{("单日" if horizon_days == 1 else "五日")}收益'


def last_signal_day(calendar, horizon_days: LabelHorizon):
    # The entry is the next close. The exit must still belong to the same split.
    if len(calendar) < horizon_days + 2:
        raise ValueError(f'此区间至少需要 {horizon_days + 2} 个交易日才能计算完整的 {horizon_days} 日收益标签。')
    return calendar[-(horizon_days + 2)]


def label_fingerprint(labels, horizon_days):
    import hashlib
    import pandas as pd

    values = pd.util.hash_pandas_object(labels.sort_index()).values.tobytes()
    return hashlib.sha256(label_expression(horizon_days).encode() + b'\0' + values).hexdigest()
