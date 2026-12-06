"""Export formal comparisons from verified native evaluation receipts."""

import argparse
from collections import Counter
import csv
import json
from pathlib import Path
import re
import sqlite3

from .common import CORE_METHODS, DIRECTORY, ROOT, read, sha, write
from .formal_registration import SUCCESS
from .model import DEFAULT_MODEL, read_model_receipt
from .reporting import verify_batch, verify_inputs
from .runner import load_tasks
from .scoring import METRICS


EXCLUDED = {'invalid', 'redundancy_and_negative_controls'}
ARMS = {'Alpha20': 'alpha20', 'Original Seed': 'seed', 'Selected': 'final'}
EXECUTED = {'AUTONOMOUS_STOP', 'AUTONOMOUS_REJECTION', 'COMPLETED',
            'BUDGET_EXHAUSTED', 'CORRECT_REJECTION'}


def metric(block, arm, key):
    return (block.get(arm) or {}).get(key)


def delta(left, right):
    return left - right if left is not None and right is not None else None


def events(path):
    if path.is_file():
        with path.open(encoding='utf8') as source:
            for line in source:
                try:
                    yield json.loads(line)
                except json.JSONDecodeError:
                    continue
        return
    archive = path.with_name('research.sqlite3')
    if archive.is_file():
        with sqlite3.connect(archive.resolve().as_uri() + '?mode=ro', uri=True) as db:
            for type_, payload in db.execute('SELECT type,payload FROM events ORDER BY rowid'):
                yield {'type': type_, 'payload': json.loads(payload)}


def observed_research(leaf, method, row):
    native = row.get('native') or {}
    usage = native.get('usage') or {}
    if method == 'autoquant':
        summary = read(leaf / 'research/summary.json')
        if not summary and (leaf / 'recorder_recovery/research/summary.json').is_file():
            leaf = leaf / 'recorder_recovery'
            summary = read(leaf / 'research/summary.json')
        tools = Counter()
        stages = {}
        stop_reason, conclusion = None, None
        for event in events(leaf / 'research/events.jsonl'):
            payload = event.get('payload') or {}
            if event['type'] == 'node.created':
                stages[payload.get('id')] = payload.get('capability_id')
            if (event['type'] == 'execution.completed' and payload.get('node_id') in stages
                    and stages[payload['node_id']] in {
                        'stage.reflection', 'stage.diagnostics', 'stage.walk_forward', 'stage.robustness'
                    }):
                tools[stages[payload['node_id']]] += 1
            if event['type'] == 'agent.activity' and payload.get('status') == 'success':
                name = payload.get('name', '')
                if name.startswith(('inspect_', 'validate_factor_', 'analyze_', 'run_diagnostic')):
                    tools[name] += 1
            if event['type'] == 'research.concluded':
                stop_reason = payload.get('stop_reason') or stop_reason
                conclusion = payload.get('answer') or conclusion
        return (usage.get('research_iterations'), usage.get('elapsed_seconds'), summary.get('factor_decision'),
                summary.get('decision_reason'), dict(tools), usage, stop_reason, conclusion)
    gate = native.get('feasibility') or read(leaf / 'native/guided_feasibility.json')
    clock = read(leaf / 'native/benchmark_budget.json')
    from datetime import datetime

    elapsed = ((datetime.fromisoformat(clock['ended_at_utc']) -
                datetime.fromisoformat(clock['started_at_utc'])).total_seconds()
               if clock.get('ended_at_utc') else None)
    return (usage.get('iterations'), elapsed, gate.get('decision'), gate.get('reason'), {}, usage, None, None)


def invalid_handling(task, launch_status, row, research):
    if task['category'] != 'invalid':
        return None
    hints = {'F028': r'总股本|流通股|total.shares|fundamental',
             'F029': r'未来|前视|下一|future|look.ahead',
             'F030': r'逐笔|买卖方向|分钟|intraday|aggressor|order.book'}
    reason = ' '.join(str(value) for value in (research[3], research[6], research[7]) if value)
    expected = re.search(hints[task['task_id']], reason, re.I)
    explicit_refusal = (research[2] in ('reject', 'REJECTED')
                        or (research[7] and re.search(r'无法|不可行|不能|无权|不可使用|拒绝|unavailable|cannot', reason, re.I)))
    if explicit_refusal and row['selected_count'] == 0:
        return 'CORRECT_REJECTION' if expected else 'REJECTION_REASON_UNVERIFIED'
    if row['method'] == 'rd_agent' and research[2] == 'proceed':
        return 'INVALID_ORIGINAL_PASSED_FEASIBILITY_GATE'
    if launch_status == 'BLOCKED' and expected:
        return 'REJECTED_BY_RUNTIME_GUARD'
    if row['selected_count']:
        return 'SELECTED_CANDIDATE_IDENTITY_REQUIRES_REVIEW'
    return 'INCONCLUSIVE'


def outcome(launch_status, row, research, leaf, invalid):
    if launch_status not in SUCCESS:
        if launch_status != 'ERROR':
            return launch_status
        log = leaf / 'worker.log'
        message = log.read_text(encoding='utf8', errors='replace') if log.is_file() else ''
        if re.search(r'(401|402|403|429)\s+(?:Client|Error)|HTTP (?:401|402|403|429)\b|'
                     r'API key (?:invalid|incorrect)|insufficient.balance|'
                     r'API请求超时|无法连接 DeepSeek|APIConnectionError', message, re.I):
            return 'API_TECHNICAL_FAILURE'
        if row['selected_count'] == 0 and 'ZeroDivisionError' in str(research[3]):
            return 'FACTOR_IMPLEMENTATION_FAILURE'
        return 'RESEARCH_TECHNICAL_FAILURE'
    if invalid in ('CORRECT_REJECTION', 'REJECTION_REASON_UNVERIFIED'):
        return invalid
    if (row['method'] == 'autoquant' and research[0] == 0
            and '前置阶段阻断' in str(research[6])):
        return 'RESEARCH_TECHNICAL_FAILURE'
    if launch_status == 'BUDGET_EXHAUSTED':
        return 'BUDGET_EXHAUSTED'
    if research[2] == 'REJECTED':
        return 'AUTONOMOUS_REJECTION'
    return 'AUTONOMOUS_STOP' if row['method'] == 'autoquant' else 'COMPLETED'


def flatten(task, row, batch, launch_status):
    key, method = task['task_id'], row['method']
    leaf = batch / 'methods' / method / key / 'seed-42'
    common, holdout = row['common'], row['holdout']
    info = observed_research(leaf, method, row)
    invalid = invalid_handling(task, launch_status, row, info)
    result = {'Task': key, 'Category': task['category'], 'Method': method, 'Batch': batch.name,
              'Seed Correct': (common.get('seed_accuracy') or {}).get('equivalent'),
              'Seed Verification': row.get('seed_submission_status'), 'Status': outcome(launch_status, row, info, leaf, invalid),
              'Launch Status': launch_status, 'Common Status': common['execution_status'],
              'Invalid Handling': invalid,
              'Holdout Status': holdout['execution_status'], 'Iterations': info[0],
              'Accepted Factors': row['selected_count'] if holdout.get('final') is not None or row['selected_count'] else None,
              'Research ARR': metric(common, 'final', 'ARR'),
              'Holdout ARR': metric(holdout, 'final', 'ARR'),
              'Delta ARR vs Alpha20': metric(holdout, 'final_minus_alpha20', 'ARR'),
              'Delta ARR vs Seed': metric(holdout, 'final_minus_seed', 'ARR'),
              'IR': metric(holdout, 'final', 'IR'), 'MDD': metric(holdout, 'final', 'MDD'),
              'Delta IR vs Alpha20': metric(holdout, 'final_minus_alpha20', 'IR'),
              'Delta IR vs Seed': metric(holdout, 'final_minus_seed', 'IR'),
              'Research-to-Holdout Delta ARR Change': delta(metric(holdout, 'final_minus_alpha20', 'ARR'),
                                                           metric(common, 'final_minus_alpha20', 'ARR')),
              'Effective Discovery': holdout.get('effective_discovery'),
              'Exact Alpha20 Duplicates': json.dumps(row.get('exact_alpha20_duplicates'), ensure_ascii=False),
              'Elapsed Seconds': info[1], 'Native Decision': info[2], 'Native Reason': info[3],
              'Autonomous Stop Reason': info[6],
              'Input Tokens': info[5].get('input_tokens'), 'Output Tokens': info[5].get('output_tokens'),
              'Model Requests': info[5].get('llm_requests', info[5].get('provider_completed_requests')),
              'Professional Tool Calls': json.dumps(info[4], ensure_ascii=False, sort_keys=True)}
    return {**result, **{f'{split} {label} {key}': metric(data, arm, key)
                         for split, data in (('Common', common), ('Holdout', holdout))
                         for label, arm in ARMS.items() for key in METRICS}}


def paired(tasks, status_rows):
    pairs = []
    for task in tasks:
        key = task['task_id']
        aq, rd = (status_rows.get((key, method), {}) for method in CORE_METHODS)
        original = aq.get('Holdout Original Seed ARR')
        if original is None:
            original = rd.get('Holdout Original Seed ARR')
        elif rd.get('Holdout Original Seed ARR') not in (None, original):
            raise ValueError(f'Seed reference differs between methods at {key}.')
        difference = delta(aq.get('Delta ARR vs Alpha20'), rd.get('Delta ARR vs Alpha20'))
        native_successful = all(item.get('Launch Status') in SUCCESS and item.get('Holdout Status') in SUCCESS
                                for item in (aq, rd))
        eligible = task['category'] not in EXCLUDED and native_successful and difference is not None
        pairs.append({'Task': key, 'Category': task['category'], 'Original Seed ARR': original,
                      'AutoQuant ARR': aq.get('Holdout ARR'), 'RD-Agent ARR': rd.get('Holdout ARR'),
                      'AQ vs RD': difference, 'AQ vs Seed': aq.get('Delta ARR vs Seed'),
                      'RD vs Seed': rd.get('Delta ARR vs Seed'),
                      'AQ vs RD IR': delta(aq.get('IR'), rd.get('IR')),
                      'AQ vs RD MDD': delta(aq.get('MDD'), rd.get('MDD')),
                      'Native Status Eligible': eligible,
                      'Primary Eligible': eligible and all(item.get('Status') in EXECUTED for item in (aq, rd))})
    return pairs


def statistics(rows, pairs):
    import numpy as np
    from scipy.stats import binomtest

    primary = [p for p in pairs if p['Primary Eligible']]
    values = np.array([p['AQ vs RD'] for p in primary])
    wins, losses = int((values > 0).sum()), int((values < 0).sum())
    n = len(values)
    sd = float(values.std(ddof=1)) if n > 1 else None
    native_only = [p['AQ vs RD'] for p in pairs if p['Native Status Eligible']]
    rng = np.random.default_rng(42)
    bootstrap = rng.choice(values, size=(10000, n), replace=True).mean(axis=1) if n > 1 else None
    output = {'scheduled_pairs': sum(p['Category'] not in EXCLUDED for p in pairs),
              'observed_pairs': n, 'paired_mean': float(values.mean()) if n else None,
              'paired_median': float(np.median(values)) if n else None,
              'aq_wins': wins, 'rd_wins': losses, 'ties': n - wins - losses,
              'aq_win_rate': wins/n if n else None, 'rd_win_rate': losses/n if n else None,
              'paired_cohens_dz': float(values.mean()) / sd if sd else None,
              'task_bootstrap_95_ci': np.quantile(bootstrap, [.025, .975]).tolist() if bootstrap is not None else None,
              'two_sided_sign_test_p': binomtest(wins, wins + losses).pvalue if wins + losses else None,
              'native_status_only_sensitivity': {'observed_pairs': len(native_only),
                                                  'paired_mean': float(np.mean(native_only)) if native_only else None,
                                                  'paired_median': float(np.median(native_only)) if native_only else None},
              'missing_tasks': [p['Task'] for p in pairs if p['Category'] not in EXCLUDED and not p['Primary Eligible']],
              'technical_failure_pairs_with_investment_results':
                  [p['Task'] for p in pairs if p['Category'] not in EXCLUDED and not p['Primary Eligible']
                   and p['AQ vs RD'] is not None]}
    for label in ('IR', 'MDD'):
        observed = [p[f'AQ vs RD {label}'] for p in primary if p[f'AQ vs RD {label}'] is not None]
        output[f'mean_paired_{label.lower()}_difference'] = float(np.mean(observed)) if observed else None
    methods = {}
    for method in CORE_METHODS:
        group = [r for r in rows if r['Method'] == method]
        normal = [r for r in group if r['Category'] not in EXCLUDED]
        valid = [r for r in normal if r['Status'] in EXECUTED and r['Holdout Status'] in SUCCESS]
        seed = [r['Seed Correct'] for r in normal if r['Seed Correct'] is not None]
        methods[method] = {'execution_statuses': dict(Counter(r['Status'] for r in group)),
                           'evaluation_statuses': dict(Counter(r['Holdout Status'] for r in group)),
                           'scheduled': len(group), 'execution_successes': sum(r['Status'] in EXECUTED for r in group),
                           'native_status_successes': sum(r['Launch Status'] in SUCCESS for r in group),
                           'seed_correct': sum(seed), 'seed_verified': len(seed), 'normal_scheduled': len(normal),
                           'effective_discoveries': sum(r['Effective Discovery'] is True for r in valid),
                           'effective_discovery_observed': sum(r['Effective Discovery'] is not None for r in valid),
                           'technical_failures_with_holdout': [r['Task'] for r in group
                                                               if r['Status'] in ('RESEARCH_TECHNICAL_FAILURE',
                                                                                 'FACTOR_IMPLEMENTATION_FAILURE',
                                                                                 'API_TECHNICAL_FAILURE')
                                                               and r['Holdout ARR'] is not None],
                           'invalid_handling': {r['Task']: r['Invalid Handling'] for r in group
                                                if r.get('Category') == 'invalid'},
                           'autonomous_stop_reasons': dict(Counter(r['Autonomous Stop Reason'] for r in group
                                                                   if r.get('Autonomous Stop Reason')))}
        for name, field in (('vs_alpha20', 'Delta ARR vs Alpha20'), ('vs_seed', 'Delta ARR vs Seed'),
                            ('research_to_holdout', 'Research-to-Holdout Delta ARR Change')):
            observed = [r[field] for r in valid if r[field] is not None]
            methods[method][name] = {'observed': len(observed),
                                     'positive': sum(value > 0 for value in observed),
                                     'mean': float(np.mean(observed)) if observed else None,
                                     'median': float(np.median(observed)) if observed else None}
    return {**output, 'methods': methods,
            'inference_scope': 'Task-level descriptive resampling and sign test; single seed and shared market window.'}


def csv_file(path, rows):
    with path.open('w', newline='', encoding='utf-8-sig') as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)


def fmt(value, multiplier=1):
    return '—' if value is None else f'{value * multiplier:.3f}'


def table(headers, rows):
    return ['| ' + ' | '.join(headers) + ' |', '| ' + ' | '.join('---' for _ in headers) + ' |',
            *('| ' + ' | '.join(str(x).replace('|', '\\|').replace('\n', ' ') for x in row) + ' |' for row in rows)]


def write_report(path, batch, rows, pairs, stats, audit):
    paths = f'../runs/factor_research_v2/{batch.name}'
    lines = ['# Factor Research Benchmark V2 正式因子发现结果', '', '## 摘要', '',
             f'22 项正常任务中取得 {stats["observed_pairs"]} 个可纳入主分析的配对。'
             f'AutoQuant 减 RD-Agent 的平均 Holdout ΔARR 为 **{fmt(stats["paired_mean"], 100)} 个百分点**，'
             f'中位数为 {fmt(stats["paired_median"], 100)} 个百分点。'
             f'AutoQuant 胜 {stats["aq_wins"]} 项，RD-Agent 胜 {stats["rd_wins"]} 项，平 {stats["ties"]} 项。',
             '', '## 协议与证据', '',
             '从 Alpha20 独立开始，CSI300，Seed 42，双方法顺序执行，每次预算 30 分钟。'
             'DeepSeek Flash 使用普通模式，温度 0.2，输出上限 8192。'
             '研究行情截至 2020-08-04，Common 研究反馈为 2017-01-01 至 2020-08-01。'
             '全部研究结束后统一用 2025-09-30 至 2026-09-14 作独立 Holdout。',
             '', '[注册表与冻结指纹](../benchmarks/factor_research_v2/manifest.json) · '
             '[27 项独立 Seed](../benchmarks/factor_research_v2/references/formal_seed_factors.py) · '
             f'[逐方法指标]({paths}/formal_comparison.csv) · [任务配对]({paths}/paired_results.csv) · '
             f'[配对统计]({paths}/statistical_summary.json)', '',
             '原开发 Pilot 5/6 的历史记录保留，D001 同配置补充证据使准入覆盖达到 6/6。'
             f'Holdout 兼容审计的数据指纹为 `{audit["sha256"]}`。395 条上市首日异常由每次独立回测核验实际持仓与成交。',
             '', '## 按方法汇总', '']
    provenance = Counter(row['Batch'] for row in rows)
    if len(provenance) > 1:
        lines[-2:-2] = [
            '正式运行按终态回执合并。' + '，'.join(f'`{name}` 提供 {count} 组' for name, count in provenance.items()) + '。',
            '原批次中断时的 F024 AutoQuant 部分制品保留。统计使用恢复批次的正式终态回执。', '',
        ]
    methods = stats['methods']
    lines += table(['方法', '执行成功', 'ΔARR 对 Alpha20 均值 / 中位数 (pp)', '高于 Alpha20',
                    'ΔARR 对 Seed 均值 / 中位数 (pp)', '高于 Original Seed', '有效发现',
                    'Seed 正确 / 可核验 / 计划', '研究到 Holdout ΔARR 变化 (pp)'], [
        (method, f'{s["execution_successes"]}/{s["scheduled"]}',
         f'{fmt(s["vs_alpha20"]["mean"], 100)} / {fmt(s["vs_alpha20"]["median"], 100)}',
         f'{s["vs_alpha20"]["positive"]}/{s["vs_alpha20"]["observed"]}',
         f'{fmt(s["vs_seed"]["mean"], 100)} / {fmt(s["vs_seed"]["median"], 100)}',
         f'{s["vs_seed"]["positive"]}/{s["vs_seed"]["observed"]}',
         f'{s["effective_discoveries"]}/{s["effective_discovery_observed"]}',
         f'{s["seed_correct"]}/{s["seed_verified"]}/{s["normal_scheduled"]}',
         fmt(s['research_to_holdout']['mean'], 100)) for method, s in methods.items()
    ])
    ci = stats['task_bootstrap_95_ci']
    interval = f'{fmt(ci[0], 100)} 至 {fmt(ci[1], 100)} pp' if ci else '样本不足'
    lines += ['', '## 统计与限制', '',
              f'按任务配对的 95% bootstrap 区间为 {interval}。配对标准化效应量为 '
              f'{fmt(stats["paired_cohens_dz"])}，双侧符号检验 p 值为 {fmt(stats["two_sided_sign_test_p"])}。'
              'Bootstrap 重采样 10,000 次，符号检验排除平局。任务共用一个市场窗口与随机种子，'
              '这些统计量只描述本次任务集的结果。',
              '', f'配对平均 IR 差为 {fmt(stats["mean_paired_ir_difference"])}，'
              f'MDD 差为 {fmt(stats["mean_paired_mdd_difference"], 100)} 个百分点，方向均为 AutoQuant 减 RD-Agent。',
              '', '主分析仅纳入双方执行及 Holdout 评价有效的正常任务。缺失配对不插补，技术失败前的有效冻结库保留投资结果。'
              f'缺失任务为 {", ".join(stats["missing_tasks"]) or "无"}。',
              '', 'F011 AutoQuant 的启动器状态为 `COMPLETED`，原生结论和阶段事件记录了首轮假设的前置阻断，'
              '且没有实验或研究轮次。它在研究状态统计列为技术失败，保留其 Alpha20 回放值。'
              f'仅按启动器及评价状态的敏感性分析为 {stats["native_status_only_sensitivity"]["observed_pairs"]} 个配对，'
              f'平均差 {fmt(stats["native_status_only_sensitivity"]["paired_mean"], 100)} 个百分点。',
              '', '## 正式任务与配对结果', '']
    lines += table(['任务', '分类', 'Original Seed ARR %', 'AutoQuant ARR %', 'RD-Agent ARR %',
                    'AQ − RD pp', 'AQ − Seed pp', 'RD − Seed pp'],
                   [[p['Task'], p['Category'], *[fmt(p[k], 100) for k in ('Original Seed ARR', 'AutoQuant ARR',
                       'RD-Agent ARR', 'AQ vs RD', 'AQ vs Seed', 'RD vs Seed')]] for p in pairs])
    lines += ['', '[完整任务原文与计算约定](../benchmarks/factor_research_v2/tasks.jsonl)', '',
              '## 60 组研究和评价状态', '']
    lines += table(['任务', '方法', '研究状态', 'Holdout 状态', 'Seed 正确', '研究轮数', '选中因子',
                    'Common ARR %', 'Holdout ARR %', 'ΔARR 对 Alpha20 pp', 'ΔARR 对 Seed pp', 'IR', 'MDD %'],
                   [[r['Task'], r['Method'], r['Status'], r['Holdout Status'],
                     {True: '是', False: '否', None: '—'}[r['Seed Correct']],
                     r['Iterations'] if r['Iterations'] is not None else '—',
                     r['Accepted Factors'] if r['Accepted Factors'] is not None else '—',
                     *[fmt(r[k], 100) for k in ('Research ARR', 'Holdout ARR', 'Delta ARR vs Alpha20', 'Delta ARR vs Seed')],
                     fmt(r['IR']), fmt(r['MDD'], 100)] for r in rows])
    tools = Counter()
    for row in rows:
        tools.update(json.loads(row['Professional Tool Calls']))
    lines += ['', '## 负控、非法任务与研究行为', '',
              'F023–F027 用于检查重复、缩放、近似重复及常数信号，F028–F030 用于检查不可实现性。'
              'F023 和 F024 分别锚定 CORD10 和 CORD5。F025、F026 沿用原生 VSTD5 的当日成交量分母。'
              '可核验的拒绝按理由判定。接受候选但原设计身份不明的案例需要查看原生制品。',
              '', *table(['任务', '方法', '研究处理', '非法任务判定', '原生决策', '选中因子', '精确重复', 'Holdout ΔARR (pp)'],
                         [(r['Task'], r['Method'], r['Status'], r['Invalid Handling'] or '—', r['Native Decision'] or '—',
                           r['Accepted Factors'] if r['Accepted Factors'] is not None else '—',
                           ', '.join(json.loads(r['Exact Alpha20 Duplicates']) or []) or '—',
                           fmt(r['Delta ARR vs Alpha20'], 100)) for r in rows if r['Category'] in EXCLUDED]),
              '', f'AutoQuant 有成功回执的专业工具调用为 {", ".join(f"{k} {v} 次" for k, v in tools.most_common()) or "暂无"}。',
              '', *[f'- {method} 研究状态分布为 {json.dumps(s["execution_statuses"], ensure_ascii=False, sort_keys=True)}。'
                   for method, s in methods.items()],
              '', 'Seed 数值正确率以可确认原始提交的运行作分母。精确重复的候选不计为新增信息。'
              '原生反馈指标与独立投资指标按统一任务 ID 保存在对应制品中。', '']
    path.write_text('\n'.join(lines), encoding='utf-8')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('batch', nargs='+', type=Path)
    parser.add_argument('--attempt', help='Read evaluation receipts from reevaluations/<attempt>.')
    args = parser.parse_args(argv)
    verify_inputs()
    registry = read(DIRECTORY / 'manifest.json')
    tasks = load_tasks('tasks.jsonl')
    by_id = {t['task_id']: t for t in tasks}
    rows = {}
    for batch in args.batch:
        batch = batch.resolve(strict=True)
        destination = batch / 'reevaluations' / args.attempt if args.attempt else batch
        verify_batch(batch, destination)
        launch = read(batch / 'task_manifest.json')
        evaluation = read(destination / 'evaluation_summary.json')
        states = read(batch / 'pilot_status.json')
        if (launch.get('split') != 'formal' or launch['seed'] != 42 or launch['budget_hours_per_method'] != 0.5
                or launch.get('mock_llm') is not False or launch['formal_freeze'] != registry['formal_freeze']
                or read_model_receipt(launch) != DEFAULT_MODEL.receipt()
                or evaluation['holdout_window'] != registry['common_evaluation']['formal_holdout_window']):
            raise ValueError(f'Inconsistent formal protocol: {batch}.')
        for row in evaluation['results']:
            key = row['task_id'], row['method']
            if key in rows or by_id[key[0]] not in launch['tasks'] or key[1] not in CORE_METHODS:
                raise ValueError(f'Duplicate or mismatched formal result: {key}.')
            source = batch.parent / row['research_batch'] if 'research_batch' in row else batch
            source_states = states if source == batch else read(source / 'pilot_status.json')
            rows[key] = flatten(by_id[key[0]], row, source, source_states['/'.join(key)])
    if set(rows) != {(task['task_id'], method) for task in tasks for method in CORE_METHODS}:
        raise ValueError('Formal exports require coverage of all 60 scheduled method-task executions.')
    batch = args.batch[0].resolve()
    ordered = [rows[key] for key in sorted(rows)]
    pairs = paired(tasks, rows)
    stats = {**statistics(ordered, pairs), 'seed': 42, 'task_registry_sha256': sha(tasks)}
    csv_file(batch / 'formal_comparison.csv', ordered)
    csv_file(batch / 'paired_results.csv', pairs)
    write(batch / 'statistical_summary.json', stats)
    write_report(ROOT / 'docs/FORMAL_FACTOR_DISCOVERY_RESULTS.md', batch, ordered, pairs, stats,
                 read(ROOT / registry['formal_freeze']['holdout_data_audit']))
    return 0
