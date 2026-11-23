"""Runnable teaching studies with planted patterns and measured, reproducible outcomes."""
from math import exp
from random import Random
from statistics import fmean, stdev

from .runtime import checksum

SEED = 7608
DAYS = 252
STOCKS = 50
HOLD = 5

EXAMPLES = {
    'momentum': {
        'title': '十日涨幅与下周收益', 'brief': '过去十天涨得最多的股票，下一周还会领涨吗？',
        'rule': '按过去 10 个交易日的涨幅排序，选涨幅最高的 10 只股票。',
        'formula': '$close / Ref($close, 10) - 1', 'lookback': 10,
        'group': '涨幅靠前组', 'metric': '五日收益',
        'pattern': '给不同股票设置持续一段时间的上涨或下跌趋势，并加入每天的随机波动。',
        'next': '如果把趋势持续时间缩短，十日涨幅还有同样的区分能力吗？',
    },
    'volume': {
        'title': '异常放量与下周收益', 'brief': '成交量比平时放大得最多的股票，下一周涨得更多吗？',
        'rule': '把当天成交量除以前 20 日平均成交量，选放大倍数最高的 10 只股票。',
        'formula': '$volume / Ref(Mean($volume, 20), 1)', 'lookback': 20,
        'group': '放量靠前组', 'metric': '五日收益',
        'pattern': '随机给部分股票加入成交量突增事件，并让事件带来的价格推动在随后几天逐渐减弱。',
        'next': '如果放量只说明换手增加、对后续价格没有推动，原来的收益差还在吗？',
    },
    'stability': {
        'title': '低波动与下周回撤', 'brief': '过去二十天波动小的股票，下一周从高点跌下来的幅度也更小吗？',
        'rule': '按过去 20 个交易日日收益的标准差排序，选波动最小的 10 只股票。',
        'formula': 'Std($close / Ref($close, 1) - 1, 20)', 'lookback': 20,
        'group': '低波动组', 'metric': '五日最大回撤',
        'pattern': '为每只股票设置持续的日波动水平，再随机生成每日涨跌。',
        'next': '如果股票的波动水平突然变化，过去二十天还能找出下周回撤小的股票吗？',
    },
}

for study in EXAMPLES.values():
    study['stages'] = (
        ('hypothesis', '确定分组规则', study['rule']),
        ('preparation', '生成教学行情', study['pattern']),
        ('experiment', '按历史数据分组', '逐期锁定分组，再读取随后五日的行情。'),
        ('evaluation', '比较两组表现', '分别计算全期、前段和留出的最后三分之一样本。'),
        ('report', '生成对比报告', '记录两组的差距，以及多少个窗口符合预期。'),
        ('reflection', '检查结果的适用范围', '比较前后两段的结果，检查模拟设定对结论的影响。'),
        ('iteration', '保存结论和下一轮问题', study['next']),
    )


def generate_market(example_id):
    rng = Random(SEED)
    market = {}
    for stock in range(STOCKS):
        close = [50 + rng.random() * 20]
        volume = []
        base_volume = rng.randint(200_000, 1_000_000)
        volatility = rng.uniform(0.003, 0.035)
        strength = 0.0
        trend = rng.uniform(-0.0045, 0.0045)
        for day in range(DAYS):
            if day:
                if example_id == 'momentum':
                    if rng.random() < 0.016:
                        trend = rng.uniform(-0.0045, 0.0045)
                    change = trend + rng.gauss(0, 0.006)
                elif example_id == 'volume':
                    change = 0.006 * strength + rng.gauss(0, 0.008)
                else:
                    change = rng.gauss(0, volatility)
                close.append(round(close[-1] * exp(change), 4))
            if example_id == 'volume':
                event = rng.random() < 0.10
                volume.append(round(base_volume * rng.uniform(0.85, 1.15) * (4 if event else 1)))
                strength = 0.76 * strength + int(event)
        series = {'close': close}
        if volume:
            series['volume'] = volume
        market[f'模拟股 {stock + 1:02d}'] = series
    return market


def _score(example_id, series, day):
    close = series['close']
    if example_id == 'momentum':
        return close[day] / close[day - 10] - 1
    if example_id == 'volume':
        return series['volume'][day] / fmean(series['volume'][day - 20:day])
    return stdev(close[i] / close[i - 1] - 1 for i in range(day - 19, day + 1))


def _outcome(example_id, price):
    if example_id != 'stability':
        return price[-1] / price[0] - 1
    peak = price[0]
    deepest = 0.0
    for close in price[1:]:
        peak = max(close, peak)
        deepest = max(deepest, 1 - close / peak)
    return deepest


def measure_windows(example_id, market):
    """Rank with past information; each non-overlapping outcome starts at the next close."""
    windows = []
    low_first = example_id == 'stability'
    for t in range(EXAMPLES[example_id]['lookback'], DAYS - HOLD - 1, HOLD):
        direction = 1 if low_first else -1
        order = sorted(market, key=lambda key: (direction * _score(example_id, market[key], t), key))
        entry, end = t + 1, t + 1 + HOLD
        outcomes = [_outcome(example_id, market[key]['close'][entry:end + 1]) for key in order]
        cut = len(order) // 5
        selected, other = fmean(outcomes[:cut]), fmean(outcomes[cut:])
        windows.append(dict(signal_day=t + 1, entry_day=entry + 1, exit_day=end + 1,
                            selected=selected, other=other, gap=selected - other, top_ids=order[:cut]))
    return windows


def _stats(windows, low_first):
    positive = sum((row['gap'] < 0 if low_first else row['gap'] > 0) for row in windows)
    return dict(selected=fmean(row['selected'] for row in windows), other=fmean(row['other'] for row in windows),
                gap=fmean(row['gap'] for row in windows), expected_windows=positive, window_count=len(windows))


def _pp(value):
    return f'{value * 100:+.2f} 个百分点'


def _facts(items):
    return [dict(label=key, value=str(value)) for key, value in items]


def example_result(records, example_id, stage):
    spec = EXAMPLES[example_id]
    group, metric = spec['group'], spec['metric']
    low_first = example_id == 'stability'

    def result(key):
        return records.get('artifact', key + '-result')['content']

    def content(summary, facts, **values):
        return dict(summary=summary, facts=_facts(facts), **values)

    if stage == 'hypothesis':
        outcome = '每只股票在持有期内从最高收盘价到后续最低收盘价的最大跌幅，再取组内平均；越小越好。' if low_first else '用卖出收盘价除以买入收盘价减一，再取组内平均。'
        return content(spec['rule'] + '用同一天的其余 40 只股票作比较。',
                       [('比较指标', metric), ('计算方法', outcome), ('持有时间', '信号后第 1 个交易日收盘至第 6 日收盘')],
                       formula=spec['formula'], formula_label='分组指标')
    if stage == 'preparation':
        market = generate_market(example_id)
        records.put('demo_prices', {'id': 'example-market', 'series': market})
        return content('已生成 50 只虚构股票、252 个交易日的教学行情。' + spec['pattern'],
                       [('数据来源', '本地固定种子模拟'), ('随机种子', SEED),
                        ('可用行情', '收盘价、成交量' if example_id == 'volume' else '收盘价'),
                        ('预留检验', '最后三分之一的窗口分开统计')], price_digest=checksum(market))
    if stage == 'experiment':
        windows = measure_windows(example_id, records.get('demo_prices', 'example-market')['series'])
        return content(f'完成 {len(windows)} 次比较。每次先按历史行情分组，再观察两组在随后五个交易日的表现。',
                       [('每组数量', '靠前组 10 只，其余组 40 只'), ('观察频率', '每五个交易日分组一次')],
                       rows={'caption': '前三个窗口的实际计算结果', 'columns': ['信号日', group, '其余股票'],
                             'values': [[str(w['signal_day']), f"{w['selected']:.2%}", f"{w['other']:.2%}"] for w in windows[:3]]},
                       windows=windows)
    if stage == 'evaluation':
        windows = result('experiment')['windows']
        split = len(windows) * 2 // 3
        segments = {'overall': windows, 'early': windows[:split], 'later': windows[split:]}
        stats = {key: _stats(rows, low_first) for key, rows in segments.items()}
        return content('用相同分组规则核对前段和预留后段。' + ('回撤越小，表示在这五天里从高点跌得越浅。' if low_first else '收益越高，表示这五天内涨得越多。'),
                       [('指标', metric), ('差值方向', f'{group}减去其余组')],
                       rows={'caption': f'各时段的平均{metric}', 'columns': ['区间', group, '其余股票', '差值'],
                             'values': [[label, f"{s['selected']:.2%}", f"{s['other']:.2%}", _pp(s['gap'])]
                                        for label, s in zip(('全部', '前段', '预留后段'), stats.values())]}, statistics=stats)
    stats = result('evaluation')['statistics']
    a, b = stats['overall'], stats['later']
    comparison = {'metric': metric, 'selected_label': group, 'selected': a['selected'], 'other': a['other']}
    if stage == 'report':
        direction = '低' if a['gap'] < 0 else '高' if a['gap'] > 0 else '相同'
        difference = f"比其余股票{direction} {abs(a['gap']) * 100:.2f} 个百分点" if a['gap'] else '与其余股票相同'
        return content(f"在这批模拟数据里，{group}平均{metric}为 {a['selected']:.2%}，{difference}。",
                       [(group, f"{a['selected']:.2%}"), ('其余股票', f"{a['other']:.2%}"),
                        ('符合预期的窗口', f"{a['expected_windows']} / {a['window_count']}"),
                        ('预留后段差值', _pp(b['gap'])), ('解释范围', '模拟器事先设置了这种规律；未计交易成本。')], statistics=stats, comparison=comparison)
    if stage == 'reflection':
        same = stats['early']['gap'] * b['gap'] > 0
        return content('前段和预留后段的差值方向' + ('一致。' if same else '存在差异。') + spec['pattern'],
                       [('前段差值', _pp(stats['early']['gap'])), ('预留后段差值', _pp(b['gap'])),
                        ('真实市场是否也有此规律', '需要用独立真实行情重新检验')], next_question=spec['next'])
    if stage == 'iteration':
        return content('本轮教学研究已完成。' + result('report')['summary'],
                       [('下一轮可验证的问题', spec['next']), ('本轮比较', spec['brief'])],
                       completed_iteration=1, next_question=spec['next'], comparison=comparison)
    raise ValueError(f'Unknown teaching stage: {stage}')
