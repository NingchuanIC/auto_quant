"""Run Qlib native signal and portfolio records in an isolated process."""
import json
import math
import copy
import os
import sys
from pathlib import Path
from uuid import UUID

def emit(kind, **payload): print(json.dumps({"kind":kind, **payload}, ensure_ascii=False, allow_nan=False), flush=True)
def safe(value):
    try:
        v=float(value)
        return v if math.isfinite(v) else None
    except (TypeError, ValueError): return None


def check_signal_window(pred, label, window):
    if not pred.index.sort_values().equals(label.index.sort_values()):
        raise ValueError('预测和标签的日期或标的不一致')
    dates = pred.index.get_level_values('datetime')
    if (dates.empty or str(dates.min().date()) < window['start']
            or str(dates.max().date()) > window['end']):
        raise ValueError('预测或标签超出评估区间')


def development_coverage(signals, window):
    """Identify uncomparable in-window observations. Invalid contracts still fail."""
    import numpy as np
    dates, indices = [], []
    issues = []
    for pred, label in signals.values():
        for frame in (pred, label):
            if set(frame.index.names) != {'datetime', 'instrument'} or not frame.index.is_unique:
                raise ValueError('预测和标签必须使用唯一的交易日、标的索引')
            days = frame.index.get_level_values('datetime')
            if days.hasnans:
                raise ValueError('预测或标签包含无效日期')
            if len(days):
                dates.extend([days.min().date().isoformat(), days.max().date().isoformat()])
        index = pred.index.sort_values()
        indices.append(index)
        if not index.equals(label.index.sort_values()):
            issues.append('预测和标签的日期或标的不一致')
        if pred.empty or not np.isfinite(pred.iloc[:, 0]).all():
            issues.append('预测缺失或包含非有限值')
        if label.empty or not np.isfinite(label.iloc[:, 0]).any():
            issues.append('缺少可用收益标签')
    if not dates or min(dates) < window['start'] or max(dates) > window['end']:
        raise ValueError('缺少区间内日期，或预测、标签超出批准的评估区间')
    if not indices[0].equals(indices[1]):
        issues.append('两组预测的日期或标的不一致')
    if issues:
        return {'split': 'validation', 'start': min(dates), 'end': max(dates)}, '本轮无法公平回测：' + '；'.join(dict.fromkeys(issues))
    return None


def finish_evaluation(payload, charts, groups, series, benchmark, config):
    window = payload['window']
    dates = [row['date'] for rows in series.values() for row in rows]
    start, end = min(dates), max(dates)
    if not window['start'] <= start <= end <= window['end']:
        raise ValueError('评估曲线超出批准的区间')
    path = charts / f"{payload['iteration_id']}.json"
    path.write_text(json.dumps(series, ensure_ascii=False, allow_nan=False), encoding='utf-8')
    emit('result', groups=groups, benchmark=benchmark, config=config, series_file=str(path),
         evaluation_window={'split': window['split'], 'start': start, 'end': end})


def future_simulation(payload, tracking, charts, signals):
    """Research-only equal-weight forward-return study, not a futures backtest."""
    import numpy as np
    import pandas as pd
    from qlib.workflow import R
    groups, series, common = [], {}, None
    for group in payload['groups']:
        name = group['group']
        emit('progress', group=name, message='正在计算期货信号和研究性收益模拟')
        with R.start(experiment_id=group['experiment_id'], recorder_id=group['recorder_id'], resume=True):
            recorder = R.get_recorder()
            pred, label = signals[name] if signals else (recorder.load_object('pred.pkl'), recorder.load_object('label.pkl'))
            pred = pred.iloc[:, 0].rename('pred')
            label = label.iloc[:, 0].rename('label')
            check_signal_window(pred, label, payload['window'])
            if pred.empty or pred.isna().any(): raise ValueError(f'{name} 的预测为空或包含缺失值')
            index = pred.index.sort_values()
            if common is None: common = index
            elif not common.equals(index): raise ValueError('实验组与对照组的预测日期或标的不一致，无法公平比较')
            frame = pd.concat([pred, label], axis=1).replace([np.inf, -np.inf], np.nan)
            daily, ic, rank_ic = [], [], []
            for date, part in frame.groupby(level='datetime', sort=True):
                valid = part.dropna(subset=['pred', 'label'])
                if len(valid) >= 2:
                    ic.append(valid.pred.corr(valid.label))
                    rank_ic.append(valid.pred.corr(valid.label, method='spearman'))
                top = part.sort_values('pred', ascending=False).head(max(1, int(np.ceil(len(part) * .2))))
                daily.append((date, top.label.mean()))
            returns = pd.Series({date: value for date, value in daily}, dtype=float).dropna()
            if returns.empty: raise ValueError('期货评估区间没有可计算的前瞻收益')
            nav = (1 + returns).cumprod()
            dd = nav / nav.cummax().clip(lower=1.0) - 1
            sd = returns.std()
            def ratio(values):
                values = pd.Series(values, dtype=float).dropna()
                return safe(values.mean() / values.std()) if len(values) > 1 and values.std() else None
            metrics = {'cumulative_return': safe(nav.iloc[-1] - 1), 'annualized_return': safe(nav.iloc[-1] ** (252 / len(returns)) - 1) if nav.iloc[-1] > 0 else None,
                       'max_drawdown': safe(dd.min()), 'risk_adjusted_return': safe(returns.mean() / sd * np.sqrt(252)) if sd else None,
                       'excess_information_ratio': None, 'ic': safe(pd.Series(ic, dtype=float).mean()), 'icir': ratio(ic),
                       'rank_ic': safe(pd.Series(rank_ic, dtype=float).mean()), 'rank_icir': ratio(rank_ic),
                       'average_turnover': None, 'total_cost': None, 'days': len(returns)}
            series[name] = [{'date': str(date.date()), 'cumulative_return': safe(nav.loc[date]-1), 'benchmark_return': None,
                             'relative_return': None, 'drawdown': safe(dd.loc[date]), 'daily_return': safe(returns.loc[date]), 'turnover': None}
                            for date in returns.index]
            groups.append({'group': name, 'metrics': metrics, 'recorder_id': group['recorder_id'], 'experiment_id': group['experiment_id'], 'artifacts': []})
    finish_evaluation(payload, charts, groups, series, '无', {'type': 'future_signal_research', 'top_fraction': .2})

def main():
    payload=json.loads(sys.stdin.readline())
    run_id = str(UUID(payload['run_id']))
    iteration_id = payload['iteration_id']
    if not iteration_id.startswith('iteration-') or not iteration_id[10:].isdigit(): raise ValueError('Invalid iteration ID')
    os.environ.setdefault('MLFLOW_ALLOW_FILE_STORE','true')
    import qlib
    from qlib.workflow import R
    from qlib.workflow.record_temp import SigAnaRecord, PortAnaRecord
    from qlib.contrib.evaluate import risk_analysis
    from app.integrations.qlib.preparation import DATA_DIR
    from app.core.config import FUTURE_DATA_ROOT, MLRUNS_ROOT, CHARTS_ROOT
    from app.integrations.qlib.feature_catalog import FEATURE_ROOT, FUTURE_FEATURE_ROOT
    from app.integrations.qlib.feature_store import feature_provider_config
    tracking = MLRUNS_ROOT
    charts = CHARTS_ROOT / run_id
    charts.mkdir(parents=True, exist_ok=True)
    settings=payload['settings']
    is_future = settings.get('asset_type', 'stock') == 'future'
    data_dir = FUTURE_DATA_ROOT / 'qlib_cn' if is_future else DATA_DIR
    qlib.init(provider_uri=str(data_dir), region='cn', kernels=1, feature_provider=feature_provider_config(FUTURE_FEATURE_ROOT if is_future else FEATURE_ROOT), exp_manager={'class':'MLflowExpManager','module_path':'qlib.workflow.expm','kwargs':{'uri':tracking.as_uri(),'default_exp_name':'research'}})
    signals = {}
    if payload.get('paired_development_check') and payload['window']['split'] == 'validation':
        for group in payload['groups']:
            source = R.get_recorder(experiment_id=group['experiment_id'], recorder_id=group['recorder_id'])
            signals[group['group']] = (source.load_object('pred.pkl'), source.load_object('label.pkl'))
        coverage = development_coverage(signals, payload['window'])
        if coverage:
            observed, reason = coverage
            # Save coverage and a missing return, never a fabricated zero-return curve.
            path = charts / f"{iteration_id}.json"
            path.write_text(json.dumps({name: [] for name in signals}), encoding='utf-8')
            groups = [{**group, 'metrics': {'cumulative_return': None}, 'artifacts': []} for group in payload['groups']]
            emit('result', groups=groups, evaluation_window=observed, coverage_issue=reason,
                 series_file=str(path), config={}, benchmark='无')
            return
    if is_future:
        future_simulation(payload, tracking, charts, signals)
        return
    if payload.get('isolate_recorder'):
        isolated = []
        for group in payload['groups']:
            if signals:
                pred, label = signals[group['group']]
            else:
                source = R.get_recorder(experiment_id=group['experiment_id'], recorder_id=group['recorder_id'])
                pred, label = source.load_object('pred.pkl'), source.load_object('label.pkl')
            with R.start(experiment_name=f'analysis-{run_id}'):
                recorder = R.get_recorder()
                recorder.save_objects(**{'pred.pkl': pred, 'label.pkl': label})
                isolated.append({**group, 'experiment_id': recorder.experiment_id, 'recorder_id': recorder.id})
        payload['groups'] = isolated
    benchmark='SH000905' if settings['market']=='csi500' else 'SH000300'
    config={'strategy':{'class':'TopkDropoutStrategy','module_path':'qlib.contrib.strategy.signal_strategy','kwargs':{'signal':'<PRED>','topk':50,'n_drop':5}},'executor':{'class':'SimulatorExecutor','module_path':'qlib.backtest.executor','kwargs':{'time_per_step':'day','generate_portfolio_metrics':True}},'backtest':{'start_time':payload['window']['start'],'end_time':payload['window']['end'],'account':100000000,'benchmark':benchmark,'exchange_kwargs':{'freq':'day','limit_threshold':0.095,'deal_price':'close','open_cost':0.0005,'close_cost':0.0015,'min_cost':5}}}
    groups=[]; series={}; common_codes=None; common_index=None
    for group in payload['groups']:
        group_name=group['group']
        emit('progress',group=group_name,message='正在计算信号分析和组合回测')
        with R.start(experiment_id=group['experiment_id'],recorder_id=group['recorder_id'],resume=True):
            recorder=R.get_recorder()
            pred=recorder.load_object('pred.pkl')
            check_signal_window(pred, recorder.load_object('label.pkl'), payload['window'])
            if pred.empty or pred.iloc[:, 0].isna().any(): raise ValueError(f'{group_name} 的预测为空或包含缺失值')
            index=pred.index.sort_values()
            if common_index is None: common_index=index
            elif not index.equals(common_index): raise ValueError('实验组与对照组的预测日期或标的不一致，无法公平比较')
            codes=sorted(str(code) for code in pred.index.get_level_values('instrument').unique())
            if not codes: raise ValueError(f'{group_name} 的预测标的为空')
            if common_codes is None: common_codes=codes
            elif codes != common_codes: raise ValueError('实验组与对照组的预测标的范围不一致，无法公平比较')
            group_config=copy.deepcopy(config)
            group_config['backtest']['exchange_kwargs']['codes']=codes
            SigAnaRecord(recorder).generate()
            PortAnaRecord(recorder, group_config, risk_analysis_freq='day').generate()
            report=recorder.load_object('portfolio_analysis/report_normal_1day.pkl')
            if report.empty: raise ValueError(f'{group_name} 的回测报告为空')
            ic=recorder.load_object('sig_analysis/ic.pkl')
            ric=recorder.load_object('sig_analysis/ric.pkl')
            raw_return=report['return'].fillna(0)
            cost=report['cost'].fillna(0)
            benchmark_return=report['bench'].fillna(0)
            net=raw_return-cost
            nav=(1+net).cumprod()
            bench_nav=(1+benchmark_return).cumprod()
            # Include the initial account value as a peak, including on a losing first day.
            drawdown=nav/nav.cummax().clip(lower=1.0)-1
            net_risk=risk_analysis(net, freq='day', mode='product')['risk']
            relative_risk=risk_analysis(net-benchmark_return, freq='day')['risk']
            metrics={'cumulative_return':safe(nav.iloc[-1]-1), 'benchmark_cumulative_return':safe(bench_nav.iloc[-1]-1), 'annualized_return':safe(net_risk['annualized_return']), 'max_drawdown':safe(drawdown.min()), 'risk_adjusted_return':safe(net_risk['information_ratio']), 'excess_information_ratio':safe(relative_risk['information_ratio']), 'ic':safe(ic.mean()), 'icir':safe(ic.mean()/ic.std()), 'rank_ic':safe(ric.mean()), 'rank_icir':safe(ric.mean()/ric.std()), 'average_turnover':safe(report['turnover'].mean()) if 'turnover' in report else None, 'total_cost':safe(cost.sum()), 'days':int(len(report))}
            records=[]
            for date in report.index:
                records.append({'date':str(date.date()),'cumulative_return':safe(nav.loc[date]-1),'benchmark_return':safe(bench_nav.loc[date]-1),'relative_return':safe(nav.loc[date]-bench_nav.loc[date]),'drawdown':safe(drawdown.loc[date]),'daily_return':safe(net.loc[date]),'turnover':safe(report.loc[date,'turnover']) if 'turnover' in report else None})
            if not any(row['cumulative_return'] is not None for row in records): raise ValueError(f'{group_name} 回测收益不可用')
            series[group_name]=records
            groups.append({'group':group_name,'metrics':metrics,'recorder_id':group['recorder_id'],'experiment_id':group['experiment_id'],'artifacts':['sig_analysis/ic.pkl','sig_analysis/ric.pkl','portfolio_analysis/report_normal_1day.pkl','portfolio_analysis/port_analysis_1day.pkl']})
            emit('progress',group=group_name,message='回测完成')
    finish_evaluation(payload, charts, groups, series, benchmark, config)

if __name__ == '__main__':
    try: main()
    except Exception as exc:
        emit('error',message=f'{type(exc).__name__}: {str(exc)[:500]}')
        sys.exit(1)
