"""Read native Qlib Recorder metrics using the RD-Agent v0.7.0 keys."""

import math
import os
import re
from importlib.metadata import version
from pathlib import Path

PREFIX = '1day.excess_return_with_cost.'
QLIB_KEYS = {'IC': 'IC', 'ICIR': 'ICIR', 'Rank IC': 'Rank IC', 'Rank ICIR': 'Rank ICIR',
             'ARR': PREFIX + 'annualized_return', 'IR': PREFIX + 'information_ratio',
             'MDD': PREFIX + 'max_drawdown'}
RD_KEYS = QLIB_KEYS
APP_KEYS = {'IC': 'ic', 'ICIR': 'icir', 'Rank IC': 'rank_ic', 'Rank ICIR': 'rank_icir',
            'ARR': 'annualized_return', 'IR': 'excess_information_ratio', 'MDD': 'max_drawdown'}


def finite(number):
    try:
        result = float(number)
        return result if math.isfinite(result) else None
    except (TypeError, ValueError):
        return None


def normalize(metrics, keys):
    values = {name: finite(metrics.get(key)) for name, key in keys.items()}
    arr, drawdown = values['ARR'], values['MDD']
    values['CR'] = finite(arr / abs(drawdown)) if arr is not None and drawdown else None
    return values


def recorder_path(root, group):
    experiment_id, recorder_id = group['experiment_id'], group['recorder_id']
    if not all(isinstance(item, str) and re.fullmatch(r'[a-zA-Z0-9_-]+', item)
               for item in (experiment_id, recorder_id)):
        raise ValueError('无效的 Recorder 标识。')
    result = (root / 'mlruns' / experiment_id / recorder_id).resolve()
    if not result.is_relative_to(Path(root).resolve()):
        raise ValueError('Recorder 路径离开了运行产物目录。')
    return result


def read_rd_metrics(root, group, *, qlib_version, evaluation_window, signal_window=None):
    """Mirror read_exp_res.py and preserve the subset consumed by feedback.py."""
    from mlflow.exceptions import MlflowException
    from mlflow.tracking import MlflowClient
    from qlib.contrib.evaluate import risk_analysis
    import pandas as pd

    path = recorder_path(root, group)
    if not path.is_dir():
        raise ValueError('找不到已提交的原生 Qlib metrics 目录。')
    os.environ.setdefault('MLFLOW_ALLOW_FILE_STORE', 'true')
    client = MlflowClient(tracking_uri=(Path(root).resolve() / 'mlruns').as_uri())
    try:
        run = client.get_run(group['recorder_id'])
    except MlflowException as exc:
        raise ValueError('原生 Recorder 无法读取。') from exc
    if run.info.experiment_id != group['experiment_id']:
        raise ValueError('Recorder 实验 ID 与冻结评估不符。')
    native = {key: finite(run.data.metrics[key]) for key in RD_KEYS.values() if key in run.data.metrics}
    # Determine the native day scaler via the same library used to generate the Recorder.
    scaler = None
    if qlib_version == version('pyqlib'):
        sample = pd.Series([0.001, 0.002])
        scaler = finite(risk_analysis(sample, freq='day')['risk']['annualized_return'] / sample.mean())
    return {
        'values': normalize(native, RD_KEYS), 'raw_metrics': native, 'raw_keys': RD_KEYS,
        'metadata': {
            'portfolio_cost_deducted': True, 'portfolio_benchmark_deducted': True,
            'risk_analysis_mode': 'sum', 'annualization_factor': round(scaler) if scaler is not None else None,
            'signal_annualization_factor': None, 'qlib_version': qlib_version,
            'evaluation_window': evaluation_window, 'signal_window': signal_window,
            'cr_formula': 'ARR / abs(MDD)',
        },
    }
