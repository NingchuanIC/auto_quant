"""Durable, account-local walkthrough of a fixed experiment on synthetic prices."""
from uuid import NAMESPACE_URL, uuid4, uuid5

from .contracts import ResearchError
from .example_studies import EXAMPLES, example_result
from .store import Records, now
from .runtime import checksum

BRIEF = '过去 10 个交易日涨幅靠前的股票，接下来 5 个交易日的收益是否更高？'
FORMULA = '$close / Ref($close, 10) - 1'
LIMITATION = '价格由固定种子生成。两组按收盘价等权计算，未计入费用、滑点与停牌。结果只描述本次模拟。'
NEXT = '保留 10 日排名和 5 日持有规则，换一组独立生成的模拟价格，收益差的方向还一样吗？'
SEED, STOCKS, DAYS, LOOKBACK, HOLD = 7608, 50, 252, 10, 5
STAGES = (
    ('hypothesis', '定义十日涨幅与持有规则', '把问题写成可计算的信号和收益。'),
    ('preparation', '生成并固定模拟收盘价', '两组将使用同一张模拟价格表。'),
    ('experiment', '逐期排名并计算两组收益', '按同一天的十日涨幅分组，再比较下一收盘起的五日收益。'),
    ('evaluation', '检验早期和预留后段的表现', '用固定规则分别统计全部窗口、前段及后段。'),
    ('report', '整理收益差与胜出期数', '记录两组的平均五日收益、差距及解释范围。'),
    ('reflection', '检查差距方向是否稳定', '比较前后两段，判断假设在这批模拟股票中是否稳定。'),
    ('iteration', '保存本轮结论与下一轮问题', '整理已确认的规则和下一次可检验的问题。'),
)
TOTAL = len(STAGES) * 3
SENSITIVITY = ('diagnostic', '检验单期极端收益的影响', '前后段收益差方向相反，逐段剔除绝对收益差最大的一期，再检查方向。')


def _prices():
    state = SEED

    def random():
        nonlocal state
        state = (1664525 * state + 1013904223) % 2**32
        return state / 2**32

    def cents(value):
        return int(value * 100 + 0.5) / 100

    prices = {f'模拟股 {i + 1:02d}': [cents(30 + 60 * random())] for i in range(STOCKS)}
    for _ in range(1, DAYS):
        market = (random() - 0.5) * 0.012
        for closes in prices.values():
            change = market + (random() - 0.5) * 0.048
            closes.append(cents(closes[-1] * (1 + change)))
    return prices


def _mean(values):
    return sum(values) / len(values)


def _window(prices, signal):
    ranking = sorted(prices, key=lambda key: (-(prices[key][signal] / prices[key][signal - LOOKBACK] - 1), key))
    entry, exit_day = signal + 1, signal + 1 + HOLD
    returns = [prices[key][exit_day] / prices[key][entry] - 1 for key in ranking]
    cut = max(1, len(ranking) // 5)
    top, rest = _mean(returns[:cut]), _mean(returns[cut:])
    return {'signal_day': signal + 1, 'entry_day': entry + 1, 'exit_day': exit_day + 1,
            'top_ids': ranking[:cut], 'top_return': top, 'rest_return': rest, 'gap': top - rest}


def _statistics(windows):
    top = _mean([item['top_return'] for item in windows])
    rest = _mean([item['rest_return'] for item in windows])
    return {'window_count': len(windows), 'positive_windows': sum(item['gap'] > 0 for item in windows),
            'top_return': top, 'rest_return': rest, 'gap': top - rest}


def _gap(value):
    return f'{value * 100:+.2f} 个百分点'


def _facts(**values):
    return [{'label': label, 'value': str(value)} for label, value in values.items()]


def _result(records, stage):
    def content(key):
        return records.get('artifact', key + '-result')['content']

    if stage == 'hypothesis':
        return {'summary': '以当日收盘价除以十个交易日前的收盘价，再减一。按这个涨幅给同日的所有股票排名。',
                'formula': FORMULA, 'facts': _facts(研究问题=BRIEF, 靠前组='涨幅最高的 20%', 对照组='同日剩余的 80%')}
    if stage == 'preparation':
        prices = _prices()
        records.put('demo_prices', {'id': 'close', 'prices': prices})
        return {'summary': '已生成并固定模拟收盘价。所有后续步骤使用这份数据，规则在查看结果前确定。',
                'facts': _facts(模拟股票=len(prices), 每只股票交易日=len(next(iter(prices.values()))),
                                随机种子=SEED, 数据总量=f'{sum(map(len, prices.values()))} 个收盘价'),
                'generator': 'lcg-1664525-1013904223-v1', 'price_digest': checksum(prices)}
    if stage == 'experiment':
        prices = records.get('demo_prices', 'close')['prices']
        windows = [_window(prices, i) for i in range(LOOKBACK, DAYS - HOLD - 1, HOLD)]
        first = windows[0]
        return {'summary': '每期在排名日之后的下一个收盘价买入，五个交易日后的收盘价卖出。两组各自等权。',
                'facts': _facts(总窗口=len(windows), 每期靠前组=f'{len(first["top_ids"])} 只',
                                每期对照组=f'{len(prices) - len(first["top_ids"])} 只',
                                首期交易=f'第 {first["entry_day"]} 日收盘买入，第 {first["exit_day"]} 日收盘卖出'),
                'rows': {'columns': ['信号日', '入场日', '退出日', '靠前组收益', '其余组收益'],
                         'values': [[str(w['signal_day']), str(w['entry_day']), str(w['exit_day']),
                                     f'{w["top_return"]:.2%}', f'{w["rest_return"]:.2%}'] for w in windows[:3]]},
                'windows': windows}
    if stage == 'evaluation':
        windows = content('experiment')['windows']
        split = len(windows) * 2 // 3
        stats = {key: _statistics(items) for key, items in
                 (('overall', windows), ('early', windows[:split]), ('later', windows[split:]))}
        return {'summary': '先按时间划分持有期，再比较两组在全体、前段及预留后段的平均五日收益。',
                'facts': _facts(前段窗口=split, 预留后段窗口=len(windows) - split, 统计口径='各窗口等权的算术平均'),
                'rows': {'columns': ['区间', '靠前组', '其余组', '收益差'],
                         'values': [[label, f'{s["top_return"]:.2%}', f'{s["rest_return"]:.2%}', _gap(s['gap'])]
                                    for label, s in zip(('全部', '前段', '预留后段'), stats.values())]},
                'statistics': stats}
    stats = content('evaluation')['statistics']
    all_periods, early, later = stats['overall'], stats['early'], stats['later']
    if stage == 'diagnostic':
        windows = content('experiment')['windows']
        split = early['window_count']
        rows = []
        for label, segment in [('前段', windows[:split]), ('预留后段', windows[split:])]:
            largest = max(segment, key=lambda period: abs(period['gap']))
            remaining = [period for period in segment if period['signal_day'] != largest['signal_day']]
            rows.append([label, str(largest['signal_day']), _gap(_statistics(segment)['gap']), _gap(_statistics(remaining)['gap'])])
        return {'summary': '分段检查了单个极端持有期对平均收益差的影响。该结果仅用于解释本次模拟。',
                'facts': _facts(分段数=len(rows), 每段剔除窗口=1),
                'rows': {'columns': ['区间', '剔除的信号日', '原平均收益差', '剔除后收益差'], 'values': rows}}
    if stage == 'report':
        return {'summary': f'共比较 {all_periods["window_count"]} 个五日持有期。靠前组减其余组的平均收益差为'
                           f'{_gap(all_periods["gap"])}，有 {all_periods["positive_windows"]} 期靠前组收益更高。',
                'facts': _facts(靠前组平均收益=f'{all_periods["top_return"]:.2%}', 其余组平均收益=f'{all_periods["rest_return"]:.2%}',
                                预留后段收益差=_gap(later['gap']), 解释范围=LIMITATION), 'statistics': stats}
    if stage == 'reflection':
        direction = '相反' if early['gap'] * later['gap'] < 0 else '一致或持平'
        return {'summary': f'前段和预留后段的平均收益差方向{direction}。单批模拟价格不足以判断真实市场中的动量效应。',
                'facts': _facts(前段收益差=_gap(early['gap']), 后段收益差=_gap(later['gap']), 预留后段领先期数=later['positive_windows'],
                                下一轮问题=NEXT), 'next_question': NEXT}
    return {'summary': '第一轮已完成。下一轮可保留同一排名与交易规则，改变模拟样本，再比较结论。',
            'formula': FORMULA, 'facts': _facts(本轮结论=content('reflection')['summary'], 下一轮研究问题=content('reflection')['next_question']),
            'completed_iteration': 1, 'next_question': NEXT}


def _message(records, key, role, content):
    message = {'id': key, 'role': role, 'content': content, 'created_at': now(), 'provenance': 'workflow_demo'}
    records.put('message', message)
    records.event('agent.message', message)


def start_example(runtime, example_id: str, restart_of: str | None = None):
    if example_id not in EXAMPLES:
        raise ResearchError('UNKNOWN_EXAMPLE', '没有这个研究示例。', 404)
    study = EXAMPLES[example_id]
    # One writer chooses a new run. Concurrent clicks and retries see that persisted choice.
    with runtime.store.transaction() as owner:
        if restart_of:
            previous = Records(owner.conn, restart_of).session().get('workflow_demo') or {}
            if previous.get('example_id') != example_id or not previous.get('finished'):
                raise ResearchError('INVALID_DEMO_RESTART', '只能重新演示同一类型的已完成示例。', 409)
        existing = owner.conn.execute(
            """SELECT session_id FROM records WHERE kind='session'
               AND json_extract(body,'$.workflow_demo.example_id')=?
               AND (? IS NULL OR json_extract(body,'$.workflow_demo.restart_of')=?)
               ORDER BY rowid DESC LIMIT 1""", (example_id, restart_of, restart_of),
        ).fetchone()
        if existing:
            return Records(owner.conn, existing[0]).session()
        records = Records(owner.conn, 'workbench-demo-example-' + uuid4().hex)
        records.create_session('模拟示例 · ' + study['title'], 'stock', study['brief'],
                               approval_mode='auto', maximum_iterations=1)
        demo = {'session_id': records.session_id, 'source_id': None, 'example_id': example_id,
                'source_brief': None, 'example_brief': study['brief'], 'restart_of': restart_of,
                'step': 0, 'total_steps': TOTAL, 'completed_stages': 0, 'stage': 'origin', 'phase': 'origin',
                'finished': False, 'data_source': 'synthetic', 'seed': SEED}
        records.update_session(workflow_demo=demo)
        _message(records, 'brief', 'user', study['brief'])
        _message(records, 'introduction', 'assistant', '这项示例使用模拟股票数据。你可以跟随各阶段查看审批、计算和结果。')
        return records.session()


def start_demo(runtime, source_id: str | None, restart_of: str | None = None):
    if source_id is not None and (not isinstance(source_id, str) or not source_id.strip()):
        raise ResearchError('INVALID_DEMO_SOURCE', '请选择一项已有研究。')
    identity = 'home' if source_id is None else 'source/' + source_id
    base = 'auto-quant/workflow-demo/v1/' + identity
    first_id = 'workbench-demo-' + uuid5(NAMESPACE_URL, base).hex
    with runtime.store.transaction(first_id) as index_records:
        conn = index_records.conn
        source = Records(conn, source_id).session() if source_id else None
        if source and source.get('workflow_demo'):
            raise ResearchError('INVALID_DEMO_SOURCE', '请从原研究或首页打开演示。', 409)
        index = index_records.items('demo_index')
        latest_id = index[0]['latest_id'] if index else first_id
        demo_id = latest_id
        if restart_of is not None:
            previous = Records(conn, restart_of).session().get('workflow_demo')
            if not previous or previous.get('example_id') or previous['source_id'] != source_id or not previous['finished']:
                raise ResearchError('INVALID_DEMO_RESTART', '只能为同一来源的已完成演示开始新一轮。', 409)
            # One deterministic successor per completed record, including delayed client retries.
            demo_id = 'workbench-demo-' + uuid5(NAMESPACE_URL, base + '/after/' + restart_of).hex
        records = Records(conn, demo_id)
        existing = records.items('session')
        if existing:
            demo = existing[0].get('workflow_demo')
            if not demo or demo['source_id'] != source_id:
                raise ResearchError('INVALID_DEMO', '此记录不是对应的流程演示。', 409)
            return demo
        if restart_of is not None and latest_id != restart_of:
            raise ResearchError('INVALID_DEMO_RESTART', '此演示不是当前来源最新的一轮。', 409)
        source_brief = source['brief'] if source else None
        brief = source_brief or BRIEF
        records.create_session('流程演示 · 十日涨幅与五日收益', 'stock', brief)
        demo = {'session_id': demo_id, 'source_id': source_id, 'source_brief': source_brief, 'example_brief': BRIEF,
                'step': 0, 'total_steps': TOTAL, 'completed_stages': 0, 'stage': 'origin', 'phase': 'origin',
                'finished': False, 'data_source': 'synthetic', 'seed': SEED, 'restart_of': restart_of, 'adaptive': True}
        records.update_session(workflow_demo=demo)
        index_records.put('demo_index', {'id': 'latest', 'latest_id': demo_id}, update=bool(index))
        _message(records, 'brief', 'user', brief)
        context = '已保留来源研究的原始问题。以下步骤实际计算固定的十日涨幅示例。' if source_brief else '这次演示检验十日涨幅与后续五日收益的关系。'
        _message(records, 'introduction', 'assistant', context + '数据是 50 只虚构股票的模拟收盘价。')
        return demo


def _propose(records, stage, title, reason, brief):
    nodes = records.items('node')
    previous = nodes[-1] if nodes else None
    inputs = previous['output_artifact_ids'] if previous else []
    evidence = [key for artifact_id in inputs for key in records.get('artifact', artifact_id)['evidence_ids']]
    proposal = {'id': stage + '-proposal', 'version': 1, 'status': 'pending', 'created_at': now(),
                'title': title, 'capability_id': 'stage.' + stage, 'skill': 'workflow-demo',
                'research_question': brief, 'rationale': reason, 'parameters': {'seed': SEED},
                'preflight': {'iteration': 1, 'stage_input': {'seed': SEED, 'study': brief}},
                'parent_node_ids': [previous['id']] if previous else [], 'input_artifact_ids': inputs,
                'input_versions': {key: 1 for key in inputs}, 'evidence_refs': evidence, 'preserved_settings': [],
                'changed_conditions': [], 'expected_outputs': [title], 'success_criteria': [reason],
                'limitations': ['演示仅使用模拟数据。'], 'failure_criteria': []}
    proposal['digest'] = checksum({'session_id': records.session_id, **proposal})
    records.put('proposal', proposal)
    records.event('proposal.created', proposal, proposal_id=proposal['id'])
    _message(records, stage + '-proposed', 'assistant', '待审批：' + title + '。' + reason)


def _begin(runtime, records, stage):
    proposal = records.get('proposal', stage + '-proposal')
    timestamp = now()
    node_id, execution_id = stage + '-node', stage + '-execution'
    proposal.update(status='approved', execution_id=execution_id)
    records.put('proposal', proposal, update=True)
    runtime._record_approval(records, proposal, 'approved', '按演示脚本批准当前步骤。', source='demo')
    node = {'id': node_id, 'session_id': records.session_id, 'proposal_id': proposal['id'],
            'execution_id': execution_id, 'capability_id': proposal['capability_id'], 'title': proposal['title'],
            'parent_node_ids': proposal['parent_node_ids'], 'input_artifact_ids': proposal['input_artifact_ids'],
            'output_artifact_ids': [], 'iteration': 1, 'status': 'running', 'created_at': timestamp, 'updated_at': timestamp}
    execution = {'id': execution_id, 'node_id': node_id, 'proposal_id': proposal['id'], 'status': 'running',
                 'progress': {'message': '执行模拟步骤：' + proposal['title']}, 'error': None, 'created_at': timestamp}
    records.put('node', node)
    records.put('execution', execution)
    records.event('node.created', node, node_id=node_id, proposal_id=proposal['id'])
    records.event('execution.started', execution['progress'], execution_id=execution_id, node_id=node_id)


def _complete(records, stage, demo):
    node = records.get('node', stage + '-node')
    execution = records.get('execution', node['execution_id'])
    if example_id := demo.get('example_id'):
        result = example_result(records, example_id, stage)
    else:
        result = _result(records, stage)
    timestamp = now()
    artifact_id = stage + '-result'
    evidence_id = stage + '-evidence'
    artifact = {'id': artifact_id, 'type': 'Stage' + stage.title(), 'node_id': node['id'],
                'market': 'stock', 'quality': 'synthetic', 'version': 1, 'schema_version': 1,
                'evidence_ids': [evidence_id], 'content': result, 'files': [], 'created_at': timestamp,
                'metadata': {'demo': True, 'iteration': 1, 'stage_input': {'seed': SEED, 'study': demo['example_brief']},
                             'stage_lineage': {n['capability_id'].removeprefix('stage.'): n['output_artifact_ids'][0]
                                               for n in records.items('node') if n['output_artifact_ids']}},
                'provenance': {'source': 'synthetic', 'seed': SEED, 'input_artifact_ids': node['input_artifact_ids']}}
    records.put('artifact', artifact)
    records.put('evidence', {'id': evidence_id, 'artifact_id': artifact_id, 'node_id': node['id'],
                             'kind': artifact['type'], 'observations': {'source': 'synthetic', 'seed': SEED,
                             'facts': result['facts']}})
    node.update(status='completed', output_artifact_ids=[artifact_id], updated_at=timestamp)
    execution.update(status='completed', progress={'message': result['summary']}, completed_at=timestamp)
    records.put('execution', execution, update=True)
    records.put('node', node, update=True)
    records.event('artifact.committed', {'type': artifact['type']}, artifact_id=artifact_id, node_id=node['id'])
    records.event('execution.completed', {'message': result['summary']}, execution_id=execution['id'], node_id=node['id'])
    _message(records, stage + '-completed', 'assistant', result['summary'])


def advance_demo(runtime, demo_id, expected_step: int):
    with runtime.store.transaction(demo_id) as records:
        session = records.session()
        demo = session.get('workflow_demo')
        if not demo or demo['session_id'] != demo_id:
            raise ResearchError('NOT_DEMO', '只能推进独立的流程演示。', 409)
        if type(expected_step) is not int or not 0 <= expected_step <= TOTAL:
            raise ResearchError('INVALID_DEMO_STEP', '演示步骤无效。')
        if expected_step > demo['step']:
            raise ResearchError('FUTURE_DEMO_STEP', '请刷新后再继续演示。', 409)
        if expected_step < demo['step'] or demo['finished']:
            return demo
        index, phase_index = divmod(expected_step, 3)
        if example_id := demo.get('example_id'):
            stage, title, reason = EXAMPLES[example_id]['stages'][index]
        else:
            stage, title, reason = STAGES[index]
            if demo.get('adaptive') and stage == 'report':
                stats = records.get('artifact', 'evaluation-result')['content']['statistics']
                if stats['early']['gap'] * stats['later']['gap'] < 0:
                    stage, title, reason = SENSITIVITY
        if phase_index == 0:
            _propose(records, stage, title, reason, demo['example_brief'])
        elif phase_index == 1:
            _begin(runtime, records, stage)
        else:
            _complete(records, stage, demo)
        step = expected_step + 1
        demo = {**demo, 'step': step, 'completed_stages': step // 3, 'stage': stage,
                'phase': ('pending', 'running', 'completed')[phase_index], 'finished': step == TOTAL}
        records.update_session(workflow_demo=demo)
        records.event('workflow_demo.advanced', {'step': step, 'stage': stage, 'phase': demo['phase']})
        return demo
