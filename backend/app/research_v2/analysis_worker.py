"""Isolated Qlib factor checks and analysis on committed Recorder data."""
import json
import math
import os
import sys

from app.core.config import FUTURE_DATA_ROOT, MLRUNS_ROOT, STOCK_DATA_ROOT
from app.integrations.qlib.feature_store import feature_provider_options
from app.research_v2.contracts import ResearchError


def init_qlib(market):
    import qlib

    root = FUTURE_DATA_ROOT if market == 'future' else STOCK_DATA_ROOT
    os.environ.setdefault('MLFLOW_ALLOW_FILE_STORE', 'true')
    qlib.init(
        provider_uri=str(root / 'qlib_cn'), region='cn', kernels=1,
        exp_manager={'class': 'MLflowExpManager', 'module_path': 'qlib.workflow.expm',
                     'kwargs': {'uri': MLRUNS_ROOT.as_uri(), 'default_exp_name': 'research'}},
        **feature_provider_options(root / 'qlib_cn', root / 'features'),
    )
    return qlib.__version__


def check_factor(payload):
    import numpy as np
    from qlib.data import D
    from app.integrations.qlib.expressions import compile_expression

    expression = compile_expression(payload['factor']['expression'], payload['market'])
    start, end = payload['window']['start'], payload['window']['end']
    instruments = D.instruments(payload['pool'])
    # Keep dynamic membership. A fixed list exposes non-member days.
    selection = D.list_instruments(instruments, start_time=start, end_time=end, freq='day')
    sample = dict(list(selection.items())[:payload['sample_size']])
    if not sample:
        raise ResearchError('INSUFFICIENT_COVERAGE', '所选时间窗没有股票池或期货池成员')
    frame = D.features(sample, [expression], start_time=start, end_time=end, freq='day')
    valid = frame[np.isfinite(frame.iloc[:, 0])]
    if valid.empty:
        raise ResearchError('INSUFFICIENT_COVERAGE', '因子在抽样标的及所选窗口中没有有限值')
    return {'finite_rows': len(valid), 'total_rows': len(frame),
            'instruments': valid.index.get_level_values('instrument').nunique(),
            'trading_days': valid.index.get_level_values('datetime').nunique()}


def load_predictions(experiment, *, validation=False):
    import numpy as np
    import pandas as pd
    from qlib.workflow import R

    scores, labels = {}, {}
    for group in experiment['group_results']:
        key = group['group']
        recorder = R.get_recorder(experiment_id=group['experiment_id'], recorder_id=group['recorder_id'])
        prefix = 'validation_' if validation else ''
        pred = recorder.load_object(prefix + 'pred.pkl')
        label = recorder.load_object(prefix + 'label.pkl')
        for frame in (pred, label):
            if frame.empty or frame.shape[1] != 1 or set(frame.index.names) != {'datetime', 'instrument'} or not frame.index.is_unique:
                raise ValueError(f'{key} 预测或标签的日期与标的索引无效')
        scores[key], labels[key] = pred.iloc[:, 0].sort_index(), label.iloc[:, 0].sort_index()
        if not np.isfinite(scores[key]).all() or not scores[key].index.equals(labels[key].index):
            raise ValueError(f'{key} 的预测存在非有限值，或预测与标签索引不匹配')
    if set(scores) != {'control', 'experiment'} or not labels['control'].equals(labels['experiment']):
        raise ValueError('对照组和实验组的预测日期、标的或标签不一致')
    return pd.DataFrame({**scores, 'label': labels['control']})


def measure(frame):
    import numpy as np
    import pandas as pd

    # Use the same dates and securities for both groups and both statistics.
    frame = frame[np.isfinite(frame.label)]
    rows, days = 0, []
    for date, part in frame.groupby(level='datetime', sort=True):
        if len(part) < 2 or (part.nunique() < 2).any():
            continue
        metrics = {}
        for key in ('control', 'experiment'):
            metrics[key] = (part[key].corr(part.label), part[key].corr(part.label, method='spearman'))
        if not np.isfinite(list(metrics.values())).all():
            continue
        rows += len(part)
        days.append((date, metrics))
    if not days:
        raise ResearchError('INSUFFICIENT_COVERAGE', '所选窗口没有可计算两组 IC 的共同有效样本')
    scores = {}
    for key in ('control', 'experiment'):
        daily = pd.DataFrame([sample[key] for _, sample in days], columns=['ic', 'rank_ic'])
        summary = {}
        for name, values in daily.items():
            sd = values.std()
            summary[name] = float(values.mean())
            summary[name + 'ir'] = float(values.mean() / sd) if math.isfinite(sd) and sd > 0 else None
        scores[key] = summary
    return {'window': {'start': str(days[0][0].date()), 'end': str(days[-1][0].date())},
            'shared_rows': rows, 'days': len(days), 'scores': scores,
            'rank_ic_delta': scores['experiment']['rank_ic'] - scores['control']['rank_ic']}


def volatility_regimes(frame, payload):
    import numpy as np
    import pandas as pd
    from qlib.data import D

    start, end = payload['window']['start'], payload['window']['end']
    lookback = payload['lookback']
    before = [day for day in D.calendar(end_time=start, freq='day') if day < pd.Timestamp(start)]
    if len(before) < lookback:
        raise ResearchError('INSUFFICIENT_COVERAGE', '所选窗口之前的交易日不足以计算滞后波动率')
    proxy = D.features(
        D.instruments(payload['pool']), ['$close/Ref($close, 1)-1'],
        start_time=str(before[-lookback].date()), end_time=end, freq='day',
    ).iloc[:, 0]
    proxy = proxy.replace([np.inf, -np.inf], np.nan).groupby(level='datetime').mean()
    daily = D.calendar(start_time=str(before[-lookback].date()), end_time=end, freq='day')
    volatility = proxy.reindex(daily).rolling(lookback, min_periods=lookback).std().shift(1)
    eligible = volatility.reindex(frame.index.get_level_values('datetime').unique()).dropna()
    if len(eligible) < 4:
        raise ResearchError('INSUFFICIENT_COVERAGE', '有效滞后波动率的信号日不足')
    threshold = float(eligible.quantile(payload['split_quantile']))
    dates = frame.index.get_level_values('datetime')
    regimes = {key: measure(frame[dates.isin(values.index)]) for key, values in (
        ('low_volatility', eligible[eligible <= threshold]), ('high_volatility', eligible[eligible > threshold]),
    )}
    return {'method': 'lagged_universe_volatility', 'lookback': lookback,
            'split_quantile': payload['split_quantile'], 'threshold': threshold, 'regimes': regimes,
            'limitations': ['使用标的池等权日收益的前置滚动波动率；分位阈值在所选验证窗内估计，仅作描述性诊断。']}


def analyze(payload):
    import pandas as pd
    from app.integrations.qlib.labels import label_fingerprint

    frame = load_predictions(payload['experiment'], validation=payload.get('validation_records', False))
    dates = frame.index.get_level_values('datetime')
    if payload['operation'] == 'verify_predictions':
        window = payload['window']
        if dates.min() < pd.Timestamp(window['start']) or dates.max() > pd.Timestamp(window['end']):
            raise ValueError('Recorder 预测超出已批准的验证区间')
        return {'rows': len(frame), 'instruments': frame.index.get_level_values('instrument').nunique(),
                'sample_fingerprint': label_fingerprint(frame.label, payload['experiment']['training_metadata']['settings'].get('label_horizon_days', 1))}
    window = payload['window']
    frame = frame[(dates >= pd.Timestamp(window['start'])) & (dates <= pd.Timestamp(window['end']))]
    result = {'window': window, 'overall': measure(frame)}
    if payload['operation'] == 'regime':
        result.update(volatility_regimes(frame, payload))
    if payload['operation'] == 'robustness':
        observed_dates = sorted(frame.index.get_level_values('datetime').unique())
        if len(observed_dates) < 2:
            raise ResearchError('INSUFFICIENT_COVERAGE', '分窗稳健性需要至少两个交易日')
        midpoint = observed_dates[len(observed_dates) // 2]
        dates = frame.index.get_level_values('datetime')
        result['subperiods'] = [measure(frame[dates < midpoint]), measure(frame[dates >= midpoint])]
    return result


def main():
    payload = json.loads(sys.stdin.readline())
    version = init_qlib(payload['market'])
    if payload['operation'] == 'factor':
        return {'qlib_version': version, **check_factor(payload)}
    if payload['operation'] == 'prepare':
        from app.contracts.base import ExecutionContext
        from app.modules.preparation.contracts import PreparationInput
        from app.integrations.qlib.preparation import QlibPreparationBackend

        return QlibPreparationBackend()._prepare(
            PreparationInput.model_validate(payload['input']), ExecutionContext.model_validate(payload['context']),
        ).model_dump(mode='json')
    if payload['operation'] in {'verify_predictions', 'signal', 'robustness', 'regime'}:
        return analyze(payload)
    if payload['operation'] == 'factor_diagnostic':
        from app.research_v2.stages.factor_diagnostic_worker import analyze_diagnostic

        return analyze_diagnostic(payload['method'], payload['input'])
    if payload['operation'] == 'experiment_check':
        from app.research_v2.stages.experiment_check_worker import analyze_check

        return analyze_check(payload['method'], payload['input'])
    raise ValueError('工作进程操作无效')


if __name__ == '__main__':
    try:
        print(json.dumps({'kind': 'result', 'value': main()}, allow_nan=False), flush=True)
    except Exception as error:
        code = error.code if isinstance(error, ResearchError) else 'WORKER_VALIDATION_FAILED'
        print(json.dumps({'kind': 'error', 'code': code, 'message': str(error)[:700]},
                         ensure_ascii=False), flush=True)
        sys.exit(1)
