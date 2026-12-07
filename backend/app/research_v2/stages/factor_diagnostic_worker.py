"""Deterministic measurements on the exact index of the approved experiment."""

import hashlib
from collections import Counter

import numpy as np
import pandas as pd

from app.integrations.qlib.labels import label_fingerprint

from ..analysis_worker import load_predictions
from ..capabilities import dataset
from ..contracts import ResearchError
from .factor_diagnostics import DiagnosticInput, Factor, NeutralizationInput, Volatility, VolatilityCount


def check_dataset(inp):
    data, dates = dataset(inp.market, inp.pool, inp.fields)
    if data['fingerprint'] != inp.dataset_fingerprint:
        raise ResearchError('INCOMPATIBLE_DATASET', '行情、日历、标的池或字段目录已变化，请重新提交审批。')
    return dates


def read_scores(inp, calendar):
    calendar = pd.DatetimeIndex(calendar)
    experiment = {'group_results': [recorder.model_dump() for recorder in inp.recorders]}
    predictions = load_predictions(experiment, validation=inp.validation_records)
    dates = predictions.index.get_level_values('datetime')
    recorder_window = inp.recorder_window or inp.signal_window
    start, end = (pd.Timestamp(value) for value in (recorder_window.start, recorder_window.end))
    if not (dates.isin(calendar) & (dates >= start) & (dates <= end)).all():
        raise ResearchError('DATA_LEAKAGE_RISK', 'Recorder 含冻结窗口以外或不在交易日历上的信号日期。')
    if inp.label_fingerprint and label_fingerprint(predictions.label, inp.label_horizon_days) != inp.label_fingerprint:
        raise ResearchError('INCOMPATIBLE_ARTIFACT', 'Recorder 标签与实验提交的样本指纹不一致。')
    # Native benchmark recorders include the split tail. Verify the unmodified
    # source first, then exclude rows whose exit close belongs to another split.
    eligible = predictions.loc[(dates >= pd.Timestamp(inp.signal_window.start))
                               & (dates <= pd.Timestamp(inp.signal_window.end))]
    if eligible.empty:
        raise ResearchError('INSUFFICIENT_COVERAGE', 'Recorder 在标签边界内没有配对样本。')
    return eligible


def read_panel(inp, factors, *, include_scores=False):
    from qlib.data import D

    predictions = read_scores(inp, check_dataset(inp))
    instruments = predictions.index.get_level_values('instrument').unique().tolist()
    expressions = list(dict.fromkeys(factor.expression for factor in factors))
    values = D.features(instruments, expressions, start_time=str(inp.signal_window.start),
                        end_time=str(inp.signal_window.end), freq='day')
    if (set(values.index.names) != {'datetime', 'instrument'} or not values.index.is_unique
            or list(values.columns) != expressions):
        raise ResearchError('INCOMPATIBLE_DATASET', 'Qlib 因子面板的字段、日期和标的索引不匹配。')
    order = predictions.index.names
    values = values.reorder_levels(order).reindex(predictions.index)
    panel = pd.DataFrame({factor.key: values[factor.expression] for factor in factors}, dtype='float64')
    panel['label'] = predictions.label
    if include_scores:
        panel[['control', 'experiment']] = predictions[['control', 'experiment']]
    return panel.replace([np.inf, -np.inf], np.nan)


def corr(left, right):
    left, right = np.asarray(left, dtype=float), np.asarray(right, dtype=float)
    for values in (left, right):
        if np.ptp(values) <= 16 * np.finfo(float).eps * np.max(np.abs(values)):
            return None
    left, right = left - left.mean(), right - right.mean()
    norm = np.linalg.norm(left) * np.linalg.norm(right)
    return float(np.clip(left @ right / norm, -1, 1)) if norm > 0 else None


def coverage(parts, measured, excluded):
    return {
        'available_days': len(parts), 'available_rows': sum(len(part) for _, part in parts),
        'valid_days': len(measured), 'valid_rows': sum(rows for _, rows in measured),
        'observed': {'start': str(measured[0][0].date()), 'end': str(measured[-1][0].date())} if measured else None,
        'excluded_days': dict(excluded),
    }


def measure_pair(parts, candidate, baseline, inp):
    daily, measured, excluded = [], [], Counter()
    for day, part in parts:
        valid = part[[candidate.key, baseline.key, 'label']].dropna()
        if len(valid) < inp.min_instruments:
            excluded['共同有限值样本不足'] += 1
            continue
        if (valid.nunique() < 2).any():
            excluded['因子或标签当日无截面变异'] += 1
            continue
        left, right, label = valid.to_numpy().T
        left_rank, right_rank = valid[[candidate.key, baseline.key]].rank(method='average').to_numpy().T
        tail = len(valid) // 5
        top, bottom = [], []
        for ranks in (left_rank, right_rank):
            top.append(label[ranks > len(valid) - tail])
            bottom.append(label[ranks <= tail])
        if any(not len(side) for side in top + bottom):
            excluded['并列排序使至少一侧组合为空'] += 1
            continue
        spreads = [high.mean() - low.mean() for high, low in zip(top, bottom)]
        daily.append((corr(left_rank, right_rank), corr(left, label), corr(right, label), *spreads))
        measured.append((day, len(valid)))
    value = ic = spread = None
    gaps = []
    if len(daily) >= inp.min_valid_days:
        values, ic_left, ic_right, spread_left, spread_right = np.asarray(daily).T
        value, ic, spread = float(values.mean()), corr(ic_left, ic_right), corr(spread_left, spread_right)
        if ic is None:
            gaps.append('至少一条逐日 IC 序列无变异。')
        if spread is None:
            gaps.append('至少一条理论分组收益序列无变异。')
    else:
        gaps.append('共同有效交易日未达到审批门槛。')
    return dict(candidate=candidate.model_dump(), baseline=baseline.model_dump(), coverage=coverage(parts, measured, excluded),
                mean_daily_value_rank_correlation=value, daily_ic_correlation=ic, forward_spread_correlation=spread, gaps=gaps)


def risk_controls(risk):
    if risk == 'lagged_volatility':
        return [Factor(key='volatility', name='滞后 20 日实现波动率', expression=Volatility),
                Factor(key='volatility_count', name='历史收益有效数门槛（非回归项）', expression=VolatilityCount)]
    return [Factor(key='industry', name='历史行业分类', expression='$industry_code'),
            Factor(key='size', name='总市值（回归取对数）', expression='$total_mv')]


def neutralization_sample(panel, risk):
    if risk == 'lagged_volatility':
        return panel.loc[panel.volatility_count == 20].drop(columns='volatility_count')
    industry = panel.industry
    eligible = (industry > 0) & (industry <= 2**24) & (industry % 1 == 0) & (panel['size'] > 0)
    panel = panel.loc[eligible].copy()
    panel['size'] = np.log(panel['size'])
    return panel


def control_matrix(valid, controls, risk):
    if risk == 'industry_and_size':
        counts = valid.industry.value_counts()
        if len(counts) < 2 or counts.min() < 2 or valid['size'].nunique() < 2:
            return None
        groups = pd.get_dummies(valid.industry, drop_first=True, dtype=float)
        return np.column_stack((valid['size'], groups))
    return valid[controls].to_numpy()


def measure_residual(parts, candidate, controls, inp, risk):
    daily, measured, excluded = [], [], Counter()
    dependent_days = 0
    for day, part in parts:
        valid = part[[candidate.key, 'label', *controls]].dropna()
        if len(valid) < inp.min_instruments:
            excluded['共同有限值或风险暴露覆盖不足'] += 1
            continue
        signal, label = valid[candidate.key].to_numpy(), valid.label.to_numpy()
        if valid[candidate.key].nunique() < 2 or valid.label.nunique() < 2:
            excluded['原因子或标签当日无截面变异'] += 1
            continue
        matrix = control_matrix(valid, controls, risk)
        if matrix is None:
            excluded['行业或规模在该日无法识别'] += 1
            continue
        varying = np.ptp(matrix, axis=0) > 0
        matrix = matrix - matrix.mean(axis=0)
        norms = np.linalg.norm(matrix, axis=0)
        matrix = matrix[:, varying] / norms[varying]
        if not matrix.shape[1]:
            excluded['控制变量当日均无截面变异'] += 1
            continue
        centered = signal - signal.mean()
        try:
            beta, _, rank, _ = np.linalg.lstsq(matrix, centered, rcond=1e-10)
        except np.linalg.LinAlgError:
            excluded['最小二乘求解失败'] += 1
            continue
        dependent_days += int(rank < len(norms))
        if len(valid) < rank + 3:
            excluded['残差自由度少于两个'] += 1
            continue
        residual = centered - matrix @ beta
        residual -= residual.mean()
        scale, remaining = np.linalg.norm(centered), np.linalg.norm(residual)
        if remaining <= scale * 1e-10:
            excluded['剩余因子无可评分变异'] += 1
            continue
        prior_exposure = min(1., float(np.abs(matrix.T @ centered / scale).max()))
        post_exposure = float(np.abs(matrix.T @ residual / remaining).max())
        if post_exposure > 1e-7:
            excluded['残差暴露超出数值容差'] += 1
            continue
        ranks = pd.DataFrame({'original': signal, 'residual': np.round(residual / remaining, 12), 'label': label}).rank()
        daily.append((corr(signal, label), corr(residual, label), corr(ranks.original, ranks.label),
                      corr(ranks.residual, ranks.label), prior_exposure, post_exposure,
                      float(np.clip(1 - (remaining / scale)**2, 0, 1))))
        measured.append((day, len(valid)))
    result = dict(factor=candidate.model_dump(), coverage=coverage(parts, measured, excluded),
                  dependent_control_days=dependent_days)
    if len(daily) < inp.min_valid_days:
        return dict(result, before=None, after=None, ic_delta=None, rank_ic_delta=None,
                    mean_explained_variance=None, gap='可配对评分的有效交易日未达到审批门槛。')
    ic, residual_ic, rank_ic, residual_rank_ic, prior, post, variance = np.asarray(daily).T
    return dict(result, before=dict(ic=float(ic.mean()), rank_ic=float(rank_ic.mean()), max_abs_exposure=float(prior.max())),
                after=dict(ic=float(residual_ic.mean()), rank_ic=float(residual_rank_ic.mean()), max_abs_exposure=float(post.max())),
                ic_delta=float((residual_ic - ic).mean()), rank_ic_delta=float((residual_rank_ic - rank_ic).mean()),
                mean_explained_variance=float(variance.mean()), gap=None)


def report_context(inp, panel):
    sha = hashlib.sha256(pd.util.hash_pandas_object(panel).values.tobytes()).hexdigest()
    return dict(
        **inp.model_dump(mode='json', include={'source_artifact_ids', 'split', 'window', 'signal_window', 'pool',
                                              'recorder_window',
                                              'label_horizon_days', 'dataset_fingerprint', 'min_valid_days',
                                              'min_instruments', 'expected_signal_days'}),
        sample_purpose='iteration' if inp.split == 'validation' else 'assessment_only',
        sample_sha256=sha,
        limitations=[
            '因子值按冻结公式在提交的 Recorder 样本索引上由当前本地行情重算，源实验未保存训练时的因子值快照。',
            '仅报告描述性样本统计。共同有效样本筛选可能改变代表性，相邻信号的持有期可能重叠。',
            '验证期证据可用于迭代；测试结果仅供评议已冻结方案，重复审批不会提供独立的新测试样本。',
            *(['原生 Recorder 的尾部信号已排除。源模型仍按原实验的训练与早停区间拟合。'] if inp.recorder_window else []),
        ],
    )


def analyze_diagnostic(method, payload):
    inp = (NeutralizationInput if method == 'neutralization' else DiagnosticInput).model_validate(payload)
    risk = inp.risk if isinstance(inp, NeutralizationInput) else None
    controls = risk_controls(risk) if risk else inp.baseline
    panel = read_panel(inp, [*inp.candidates, *controls])
    result = report_context(inp, panel)
    prepared = neutralization_sample(panel, risk) if risk else panel
    # Preserve the original denominator when rejecting incomplete risk exposures.
    parts = list(prepared.reindex(panel.index).groupby(level='datetime', sort=True))
    if method == 'factor_correlation':
        comparisons = [measure_pair(parts, candidate, baseline, inp) for candidate in inp.candidates for baseline in inp.baseline]
        complete = sum(not row['gaps'] for row in comparisons)
        available = sum(row['mean_daily_value_rank_correlation'] is not None for row in comparisons)
        summary = f'{complete}/{len(comparisons)} 对因子具备三项相关性，{available} 对具备因子值相关性。'
        result['method'] = ('新增因子逐一对比冻结基准。每个因子对按交易日取两因子和标签的共同有限样本，'
                            '等权平均每日截面 Spearman。逐日分别计算两因子与标签的截面 Pearson IC，再对两条 IC 序列算 Pearson。'
                            '按并列平均名次取上下两端，各端目标数量取样本数的 20% 向下取整，计算等权标签差，再对两条差值序列算 Pearson。'
                            '数值精度内无变异的时序相关记为缺失。')
        result['limitations'].append('分组收益为按信号日排列的理论前瞻收益差，未计交易、换手或成本。')
    else:
        columns = [item.key for item in controls if item.key != 'volatility_count']
        comparisons = [measure_residual(parts, candidate, columns, inp, risk) for candidate in inp.candidates]
        complete = available = sum(row['after'] is not None for row in comparisons)
        summary = f'{complete}/{len(comparisons)} 个新增因子具备同样本的残差化前后比较。'
        result['controls'] = [item.model_dump() for item in controls]
        result['method'] = ('逐日在共同有限样本上，用带截距的等权最小二乘进行截面残差化。回归项中心化并按 L2 范数缩放，'
                            '采用 1e-10 相对截断；残差对有效回归项的最大绝对 Pearson 相关须 ≤ 1e-7。'
                            '前后用同批标的与标签计算截面 Pearson IC 和 Spearman Rank IC，再逐日等权平均并报告解释方差比例。'
                            '残差排序前按其 L2 范数缩放并保留 12 位小数，避免浮点误差打破并列。')
        if risk == 'industry_and_size':
            result['method'] += ' 回归项为截至信号收盘可得的历史行业虚拟变量和对数总市值，每日至少两个行业且各行业至少两个标的。'
        elif risk == 'lagged_volatility':
            result['method'] += ' 回归项为截至前一交易日、含 20 个有效日收益的实现波动率。'
        if risk:
            result['risk'] = risk
        result['limitations'].append('残差刻画指定控制变量的线性暴露，结果来自因子级信号诊断，未重训模型或重跑回测。')
    check_dataset(inp)
    status = 'complete' if complete == len(comparisons) else 'partial' if available else 'insufficient'
    return dict(result, method_id=method, status=status, summary=summary, comparisons=comparisons)
