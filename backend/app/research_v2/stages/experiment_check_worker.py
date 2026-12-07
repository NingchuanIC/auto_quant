"""Read-only calculations on approved experiment samples."""

from collections import Counter
from math import erfc, sqrt
from statistics import mean

import numpy as np
import pandas as pd

from ..contracts import ResearchError
from .experiment_checks import AblationInput, RobustnessInput, SensitivityInput
from .factor_diagnostic_worker import (
    check_dataset, corr, coverage, neutralization_sample, read_panel, read_scores, report_context, risk_controls,
)
from .factor_diagnostics import DiagnosticInput, NeutralizationInput


def sample_dates(all_dates, window):
    return pd.DatetimeIndex([day for day in all_dates if window.start <= day <= window.end])


def day_parts(frame, days):
    by_day = dict(iter(frame.groupby(level='datetime', sort=False)))
    empty = frame.iloc[:0]
    return [(day, by_day.get(day, empty)) for day in days]


def score_days(frame, days, min_instruments):
    parts = day_parts(frame, days)
    scores, measured, excluded = [], [], Counter()
    for day, part in parts:
        valid = part.dropna()
        if len(valid) < min_instruments:
            excluded['共同标的或有效标签不足'] += 1
            continue
        ranks = valid.rank(method='average')
        values = {key: (corr(valid[key], valid.label), corr(ranks[key], ranks.label))
                  for key in valid.columns if key != 'label'}
        if any(ic is None or rank_ic is None for ic, rank_ic in values.values()):
            excluded['某组预测或标签无截面变异'] += 1
            continue
        scores.append((day, len(valid), values))
        measured.append((day, len(valid)))
    return scores, coverage(parts, measured, excluded)


def summarize(scores, sample, minimum, first='control', second='experiment'):
    ic_a = ic_b = ric_a = ric_b = None
    if len(scores) >= minimum:
        ic_a, ric_a = (mean(record[2][first][position] for record in scores) for position in (0, 1))
        ic_b, ric_b = (mean(record[2][second][position] for record in scores) for position in (0, 1))
    return dict(coverage=sample, control_ic=ic_a, experiment_ic=ic_b, ic_delta=None if ic_a is None else ic_b - ic_a,
                control_rank_ic=ric_a, experiment_rank_ic=ric_b, rank_ic_delta=None if ric_a is None else ric_b - ric_a)


def context(scope, frame, limitations=()):
    result = report_context(scope, frame)
    result['limitations'] = [
        '比较使用已冻结方案及共同有效样本，样本筛选可能影响代表性。',
        '验证期证据可用于迭代；测试期只用于评议冻结方案。',
        *(['原生 Recorder 的尾部信号已排除。源模型仍按原实验的训练与早停区间拟合。'] if scope.recorder_window else []),
        *limitations,
    ]
    return result


SIGNAL_METHOD = '逐日同标的计算 Pearson IC 和 Spearman Rank IC，再按交易日等权平均。增量为实验组减对照组。'


def signal_result(result, comparison, name, method=SIGNAL_METHOD):
    gain = comparison['rank_ic_delta']
    summary = f'{name}的平均配对 Rank IC 差为 {gain:+.4f}。' if gain is not None else '共同有效交易日少于审批门槛。'
    return dict(result, status='complete' if gain is not None else 'insufficient',
                summary=summary, method=method, comparison=comparison)


def run_sensitivity(inp):
    reference = next(variant for variant in inp.variants if variant.scope.source_artifact_ids == [inp.reference_experiment_id])
    scope = reference.scope
    calendar = check_dataset(scope)
    label, rows = None, {}
    for index, variant in enumerate(inp.variants):
        predictions = read_scores(variant.scope, calendar)
        if label is None:
            label = predictions.label
        elif not label.equals(predictions.label):
            raise ResearchError('INCOMPATIBLE_ARTIFACT', '各参数实验的验证日、标的或标签不完全一致。')
        rows[f'control_{index}'] = predictions.control
        rows[f'experiment_{index}'] = predictions.experiment
    frame = pd.DataFrame({**rows, 'label': label})
    daily, sample = score_days(frame, sample_dates(calendar, scope.signal_window), scope.min_instruments)
    comparisons = []
    for index, variant in enumerate(inp.variants):
        comparison = summarize(daily, sample, scope.min_valid_days, f'control_{index}', f'experiment_{index}')
        comparisons.append(dict(comparison, experiment_id=variant.scope.source_artifact_ids[0], value=variant.value))
    ref_gain = next(row['rank_ic_delta'] for row in comparisons if row['experiment_id'] == inp.reference_experiment_id)
    for row in comparisons:
        row['gap_vs_reference'] = None if ref_gain is None else row['rank_ic_delta'] - ref_gain
    result = context(scope, frame, [
        '比较只覆盖已审批的离散参数取值。已用作早停或调参的验证期可能高估增量。',
        '已核对冻结训练设置及逐行验证标签。旧实验未保存训练特征快照，训练行情历史修订无法由本报告核对。',
    ])
    result['source_artifact_ids'] = [row['experiment_id'] for row in comparisons]
    gains = [row['rank_ic_delta'] for row in comparisons]
    summary = (f'{len(gains)} 个取值的平均 Rank IC 增量范围为 {min(gains):+.4f} 至 {max(gains):+.4f}。'
               if ref_gain is not None else '全部参数实验共享的有效交易日少于审批门槛。')
    check_dataset(scope)
    return dict(result, method_id='parameter_sensitivity', status='complete' if ref_gain is not None else 'insufficient',
                summary=summary, parameter=inp.parameter, reference_experiment_id=inp.reference_experiment_id,
                method=SIGNAL_METHOD + ' 所有取值使用相同日期、标的与标签，同时报告相对参考取值的增量变化。',
                comparisons=comparisons)


def run_robustness(scope, frame, calendar):
    windows = []
    for window in scope.windows:
        signals = sample_dates(calendar, window.signal_window) if window.signal_window else []
        daily, sample = score_days(frame, signals, scope.min_instruments)
        windows.append(dict(window.model_dump(mode='json'), comparison=summarize(daily, sample, scope.min_valid_days)))
    deltas = [row['comparison']['rank_ic_delta'] for row in windows if row['comparison']['rank_ic_delta'] is not None]
    positive = sum(delta > 0 for delta in deltas)
    result = context(scope, frame, ['三窗用于描述时间稳定性，样本来自同一次模型训练，不能替代滚动重训或独立样本检验。'])
    return dict(result, status='complete' if len(deltas) == 3 else 'partial' if deltas else 'insufficient',
                summary=f'{len(deltas)}/3 个子窗达到覆盖门槛，其中 {positive} 个 Rank IC 增量为正。',
                method='按交易日将冻结区间均分为三个连续子窗，各窗剔除标签越界信号。' + SIGNAL_METHOD,
                windows=windows)


def hac_test(daily, days, min_days, horizon):
    """Bartlett HAC on trading-day lags, retaining actual gaps in the calendar."""
    failure = dict(bandwidth=None, standard_error=None, ci95=None, p_value=None, verdict='insufficient')
    if len(daily) < max(30, min_days) or len(daily) * 5 < len(days) * 4:
        return dict(failure, gap='显著性需要至少 30 个配对日、达到审批门槛且覆盖至少 80% 的合格交易日。')
    differences = np.asarray([scores['experiment'][1] - scores['control'][1] for _, _, scores in daily])
    observed_mean = float(differences.mean())
    centered = np.zeros(len(days))
    centered[days.get_indexer([day for day, _, _ in daily])] = differences - observed_mean
    bandwidth = max(horizon - 1, int(4 * (len(daily) / 100) ** (2 / 9)))
    variance = float(centered @ centered)
    for lag in range(1, bandwidth + 1):
        variance += 2 * (1 - lag / (bandwidth + 1)) * float(centered[lag:] @ centered[:-lag])
    if np.ptp(differences) <= 1e-12 or variance <= 0:
        return dict(failure, bandwidth=bandwidth, gap='日度 Rank IC 差无可估计时序方差。')
    se = sqrt(variance) / len(daily)
    half_width = 1.959963984540054 * se
    low, high = observed_mean - half_width, observed_mean + half_width
    verdict = 'positive' if low > 0 else 'negative' if high < 0 else 'inconclusive'
    return dict(bandwidth=bandwidth, standard_error=se, ci95=(low, high),
                p_value=erfc(abs(observed_mean) / (sqrt(2) * se)), verdict=verdict, gap=None)


def run_significance(scope, frame, days, daily, comparison):
    test = hac_test(daily, days, scope.min_valid_days, scope.label_horizon_days)
    summary = {
        'positive': '本样本的平均配对 Rank IC 增量显著为正。',
        'negative': '本样本的平均配对 Rank IC 增量显著为负。',
        'inconclusive': '本样本未能拒绝平均配对 Rank IC 增量为零。',
        'insufficient': '样本或时序方差不足，无法评定显著性。',
    }[test['verdict']]
    result = context(scope, frame, [
        '区间和 p 值为渐近近似，覆盖筛选可能影响推断。日期缺失按实际交易日间隔配对滞后项，未补造日度观测。',
        '单一主要指标为 Rank IC。验证期早停、重复筛选与多次运行均未校正，不能据此声明独立确认或交易收益显著。',
    ])
    return dict(result, **test, status='insufficient' if test['gap'] else 'complete', summary=summary, comparison=comparison,
                method='对日度配对 Rank IC 差的均值做双侧 Newey–West 检验，零假设为均值为零，α=0.05。'
                       ' Bartlett 滞后取标签持有天数减一与 ⌊4(n/100)^(2/9)⌋ 中较大者。',
                daily_rank_ic=[{'date': str(day.date()), 'control': scores['control'][1],
                                'experiment': scores['experiment'][1], 'rows': n}
                               for day, n, scores in daily])


def industry_ratio(scores, industries):
    between = scores.groupby(industries).transform('mean') - scores.mean()
    total = scores - scores.mean()
    return float(np.clip(np.linalg.norm(between) / np.linalg.norm(total), 0, 1))


def measure_exposure(parts, feature, minimum_days, min_instruments):
    series, measured, excluded = [], [], Counter()
    industry = feature.key == 'industry'
    for day, part in parts:
        valid = part[['control', 'experiment', feature.key]].dropna()
        if len(valid) < min_instruments:
            excluded['共同标的或风险数据不足'] += 1
            continue
        risk = valid[feature.key]
        if (valid.nunique() < 2).any() or (industry and risk.value_counts().min() < 2):
            excluded['预测或风险暴露退化'] += 1
            continue
        statistic = industry_ratio if industry else corr
        values = [statistic(valid[key], risk) for key in ('control', 'experiment')]
        if any(value is None for value in values):
            excluded['预测或风险暴露退化'] += 1
            continue
        series.append(values)
        measured.append((day, len(valid)))
    control = experiment = control_abs = experiment_abs = None
    if len(series) >= minimum_days:
        left, right = np.asarray(series).T
        control, experiment = float(left.mean()), float(right.mean())
        control_abs, experiment_abs = float(np.abs(left).mean()), float(np.abs(right).mean())
    return dict(name=feature.name, expression=feature.expression, statistic='correlation_ratio' if industry else 'pearson',
                coverage=coverage(parts, measured, excluded), control_mean=control, experiment_mean=experiment,
                control_mean_abs=control_abs, experiment_mean_abs=experiment_abs,
                abs_delta=None if control_abs is None else experiment_abs - control_abs)


def run_risk(inp, calendar):
    features = risk_controls(inp.risk)
    frame = read_panel(inp, features, include_scores=True)
    panel = neutralization_sample(frame, inp.risk).reindex(frame.index)
    parts = day_parts(panel, sample_dates(calendar, inp.signal_window))
    exposures = [measure_exposure(parts, row, inp.min_valid_days, inp.min_instruments)
                 for row in features if row.key != 'volatility_count']
    available = sum(row['abs_delta'] is not None for row in exposures)
    result = context(inp, frame, ['暴露衡量模型评分的截面关系，组合持仓和风险归因需要实际权重及组合层面的风险数据。'])
    return dict(result, risk=inp.risk, exposures=exposures,
                status='complete' if available == len(exposures) else 'partial' if available else 'insufficient',
                summary=f'{available}/{len(exposures)} 项风险暴露达到共同样本门槛。',
                method='在同日同标的样本比较两组评分。连续暴露用截面 Pearson 相关，行业用相关比 η（组间平方和占比的平方根）。'
                       '报告逐日等权的均值与平均绝对值，并给出绝对暴露的配对增量。')


def analyze_check(method, payload):
    if method == 'parameter_sensitivity':
        return run_sensitivity(SensitivityInput.model_validate(payload))
    ablation = AblationInput.model_validate(payload) if method == 'ablation' else None
    schema = {'risk_exposure': NeutralizationInput, 'robustness': RobustnessInput}.get(method, DiagnosticInput)
    scope = ablation.scope if ablation else schema.model_validate(payload)
    calendar = check_dataset(scope)
    if method == 'risk_exposure':
        report = run_risk(scope, calendar)
    else:
        frame = read_scores(scope, calendar)
        days = sample_dates(calendar, scope.signal_window)
        if method == 'robustness':
            report = run_robustness(scope, frame, calendar)
        else:
            daily, sample = score_days(frame, days, scope.min_instruments)
            comparison = summarize(daily, sample, scope.min_valid_days)
            if method == 'statistical_significance':
                report = run_significance(scope, frame, days, daily, comparison)
            elif ablation:
                result = context(scope, frame, ['增量仅对应当前因子集合中这个因子的留一比较，因子间交互可能影响差值。'])
                report = signal_result(result, comparison, '全量模型相对移除单因子组',
                                       '固定全量数据加载与训练配置，逐组重训。对照移除指定因子，实验组使用全量因子。' + SIGNAL_METHOD)
                report.update(factor_id=ablation.factor_id, factor_name=ablation.factor_name,
                              recorders=[item.model_dump() for item in scope.recorders])
            elif method == 'marginal_contribution':
                result = context(scope, frame, ['多新增因子时，增量属于整组；单因子归因应使用对应的消融比较。'])
                report = signal_result(result, comparison, '实验组相对基准', SIGNAL_METHOD)
                report['candidates'] = [item.model_dump() for item in scope.candidates]
            else:
                raise ValueError('实验检验方法无效')
    check_dataset(scope)
    return dict(report, method_id=method)
