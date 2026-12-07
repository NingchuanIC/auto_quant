"""Export readable views of the SQLite evidence DAG and its Recorder references."""

import csv
import json
import os
import re
from collections import defaultdict
from dataclasses import asdict
from datetime import datetime, timedelta

from .config import write_json
from .metrics import APP_KEYS

SECRET = re.compile(r'(?i)(?:\bsk-[a-z0-9_-]{12,}|\bBearer\s+[a-z0-9._-]{12,})')


def redact(value):
    if isinstance(value, str):
        if key := os.environ.get('DEEPSEEK_API_KEY', '').strip():
            value = value.replace(key, '[REDACTED]')
        return SECRET.sub('[REDACTED]', value)
    if isinstance(value, list):
        return [redact(item) for item in value]
    if isinstance(value, dict):
        return {key: redact(item) for key, item in value.items()
                if key.lower() not in ('api_key', 'deepseek_api_key', 'authorization')}
    return value


def csv_file(path, columns, rows):
    with path.open('w', encoding='utf-8', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=columns, extrasaction='ignore')
        writer.writeheader()
        writer.writerows(rows)


def session_events(store, session_id):
    with store.transaction(session_id, write=False) as records:
        cursor = 0
        while batch := records.events(cursor):
            yield from batch
            cursor = batch[-1]['sequence']


def budget_receipt(events, results, elapsed, deadline, task_count):
    from app.research_v2.recovery import OPTIONAL_DIAGNOSTICS

    requests, usages = set(), {}
    nodes, iterations, ended, fits = {}, set(), [], []
    for event in events:
        name, payload, session_id = event['type'], event['payload'], event['session_id']
        if name == 'node.created':
            nodes[payload['id']] = payload['capability_id']
            iterations.add((session_id, payload.get('iteration', 1)))
        elif name in ('execution.completed', 'execution.failed', 'execution.canceled'):
            ended.append((event, payload))
        elif name == 'execution.log' and payload.get('source') == 'MODEL_FIT_STARTED':
            fits.append(event)
        request_id = payload.get('request_id')
        if request_id:
            tag = payload.get('source') or payload.get('name')
            key = (session_id, request_id)
            if tag in ('LLM_REQUEST_STARTED', 'llm_request_started'):
                requests.add(key)
            elif tag == 'LLM_REQUEST_COMPLETED' and payload.get('usage_reported'):
                usages[key] = payload
            elif tag == 'llm_request_completed' and payload.get('usage'):
                usage = payload['usage']
                details = usage.get('input_token_details') or {}
                cached = details.get('cache_read')
                total = usage.get('input_tokens')
                usages[key] = {**usage, 'input_cache_hit_tokens': cached,
                               'input_cache_miss_tokens': total - cached
                               if type(total) is int and type(cached) is int and 0 <= cached <= total else None}
    experiments = [(event, payload) for event, payload in ended
                   if nodes.get(payload.get('node_id')) == 'stage.experiment']
    effective_iterations = {(batch['session_id'], batch['iteration']) for batch in results.batches.values()
                            if batch['in_budget'] and batch['decision'] != 'UNDETERMINED'}
    tokens = {}
    for name in ('input_tokens', 'output_tokens', 'input_cache_hit_tokens', 'input_cache_miss_tokens'):
        known = [usage[name] for key, usage in usages.items() if key in requests and isinstance(usage.get(name), int)]
        tokens[name] = {'total': sum(known) if requests and len(known) == len(requests) else None,
                        'known_subtotal': sum(known) if known else None, 'requests_with_usage': len(known)}
    return {
        'elapsed_seconds': elapsed, 'deadline_utc': deadline.isoformat(), 'research_tasks': task_count,
        'agent_turns': sum(e['type'] == 'agent.started' for e in events), 'research_iterations': len(iterations),
        'effective_research_iterations': len(effective_iterations),
        'successful_diagnostics': sum(event['type'] == 'execution.completed'
                                      and nodes.get(payload.get('node_id')) in OPTIONAL_DIAGNOSTICS
                                      and datetime.fromisoformat(event['timestamp']) <= deadline for event, payload in ended),
        'completed_experiments': sum(e['type'] == 'execution.completed' for e, _ in experiments),
        'failed_experiments': sum(e['type'] == 'execution.failed' for e, _ in experiments),
        'cancelled_experiments': sum(e['type'] == 'execution.canceled' for e, _ in experiments),
        'completed_experiments_in_budget': sum(e['type'] == 'execution.completed' and
                                              datetime.fromisoformat(e['timestamp']) <= deadline for e, _ in experiments),
        'model_training_attempts': len(fits),
        'model_training_attempts_in_budget': sum(datetime.fromisoformat(e['timestamp']) <= deadline for e in fits),
        'accepted_factor_batches': sum(b['decision'] == 'ACCEPTED' for b in results.batches.values()),
        'llm_requests': len(requests) if requests else None, **tokens, 'api_cost': None,
        'llm_requests_definition': 'Logical calls recorded by the Director or domain gateway. Transport retries are unobserved.',
        'initialization_timed': 'Runtime setup, Agent setup and workers are counted. Data fingerprint and protocol preflight are excluded.',
        'cache_policy': 'No cross-run research, model or benchmark result cache.',
    }


def metric_rows(results):
    for batch in results.batches.values():
        common = {key: batch[key] for key in
                  ('session_id', 'iteration', 'experiment_id', 'evaluation_id', 'in_budget', 'decision')}
        for group, values in batch['application_metrics'].items():
            for metric, value in values.items():
                yield {**common, 'group': group, 'source': 'application', 'metric': metric, 'value': value}
        for group, values in batch['benchmark_metrics'].items():
            for metric, value in values['values'].items():
                yield {**common, 'group': group, 'source': 'rd_agent_recorder', 'metric': metric, 'value': value}


def text_value(value):
    return '—' if value is None else f'{value:+.6g}'


def comparison_rows(results):
    initial = results.initial['comparable'].get('control', {}) if results.initial else {}
    best = results.best['comparable'].get('experiment', {}) if results.best else {}
    for name in [*APP_KEYS, 'CR']:
        a, b = initial.get(name), best.get(name)
        yield name, text_value(a), text_value(b), text_value(b - a if a is not None and b is not None else None)


def export_run(run, store, sessions, results, result, *, deadline, current_factors):
    from app.research_v2.seed_lineage import export_lineage

    best_library = ([*results.best['baseline'], *results.best['factors']]
                    if results.best else results.frozen['initial_factors'])
    lineage = export_lineage(store, sessions, results.best, best_library)
    if lineage:
        write_json(run / 'factor_lineage.json', redact(lineage))
    events = sorted((e for s in sessions for e in session_events(store, s['id'])), key=lambda e: e['sequence'])
    usage = budget_receipt(events, results, result.elapsed_seconds, deadline, len(sessions))
    payload = {**asdict(result), 'budget': usage, 'protocol': results.frozen['protocol'],
               'research_mode': results.frozen.get('research_mode', 'adaptive'),
               'factor_scope': 'candidate_batch', 'best_experiment': results.best, 'initial_experiment': results.initial}
    with (run / 'events.jsonl').open('w', encoding='utf-8') as stream:
        for event in events:
            stream.write(json.dumps(redact(event), ensure_ascii=False) + '\n')
    with (run / 'trace.jsonl').open('w', encoding='utf-8') as stream:
        for session in sessions:
            with store.transaction(session['id'], write=False) as records:
                for item in records.items('trace'):
                    stream.write(json.dumps(redact({'session_id': session['id'], **item}), ensure_ascii=False) + '\n')
    write_json(run / 'initial_factors.json', results.frozen['initial_factors'])
    write_json(run / 'current_factor_library.json', redact(current_factors))
    write_json(run / 'accepted_factors.json', redact([b for b in results.batches.values() if b['decision'] == 'ACCEPTED']))
    write_json(run / 'rejected_factors.json', redact(result.rejected_factors))
    write_json(run / 'best_factor_library.json', redact(best_library))
    csv_file(run / 'metrics.csv', ['session_id', 'iteration', 'experiment_id', 'evaluation_id', 'in_budget',
                                  'decision', 'group', 'source', 'metric', 'value'], metric_rows(results))
    start = deadline - timedelta(hours=results.frozen['budget_hours'])
    fits = [datetime.fromisoformat(item['timestamp']) for item in events
            if item['type'] == 'execution.log' and item['payload'].get('source') == 'MODEL_FIT_STARTED']
    token_entries = []
    for event in events:
        event_payload = event['payload']
        tag = event_payload.get('source') or event_payload.get('name')
        if tag == 'LLM_REQUEST_COMPLETED' and event_payload.get('usage_reported'):
            tokens = event_payload
        elif tag == 'llm_request_completed' and event_payload.get('usage'):
            tokens = event_payload['usage']
        else:
            continue
        if all(type(tokens.get(key)) is int for key in ('input_tokens', 'output_tokens')):
            token_entries.append((datetime.fromisoformat(event['timestamp']), tokens['input_tokens'] + tokens['output_tokens']))
    batches = {item['experiment_id']: item for item in results.batches.values()}
    progress = []
    for row in results.progress:
        batch = batches[row['experiment_id']]
        best = batches.get(row['best_experiment_id'], {})
        finished = datetime.fromisoformat(row['finished_at'])
        metrics = batch['comparable'].get('experiment', {})
        best_metrics = best.get('comparable', {}).get('experiment', {})
        known_tokens = [count for recorded, count in token_entries if recorded <= finished]
        progress.append({**row, 'elapsed_seconds': (finished - start).total_seconds(),
                         'research_task_id': row['session_id'], 'loop_id': row['iteration'],
                         'candidate_count': len(batch['factors']), 'completed_experiments': len(progress) + 1,
                         'training_attempts': sum(fit <= finished for fit in fits),
                         'current_ic': metrics.get('IC'), 'current_rank_ic': metrics.get('Rank IC'),
                         'current_arr': metrics.get('ARR'), 'current_ir': metrics.get('IR'),
                         'best_ic': best_metrics.get('IC'), 'best_arr': best_metrics.get('ARR'),
                         'cumulative_tokens': sum(known_tokens) if known_tokens else None})
    csv_file(run / 'progress.csv', ['elapsed_seconds', 'research_task_id', 'loop_id', 'candidate_count',
                                   'completed_experiments', 'training_attempts', 'session_id', 'iteration',
                                   'evaluation_id', 'experiment_id', 'finished_at', 'in_budget', 'decision', 'score',
                                   'current_ic', 'current_rank_ic', 'current_arr', 'current_ir', 'best_experiment_id',
                                   'best_score', 'best_ic', 'best_arr', 'cumulative_tokens', 'cumulative_cost'], progress)
    report = [
        '# AutoQuant Research Report', '',
        f'- Run `{result.run_id}`', f'- Protocol `{results.frozen["protocol_version"]}`',
        f'- Exit `{result.status}` · Factor decision `{result.factor_decision}`',
        f'- {result.decision_reason}', f'- Elapsed {result.elapsed_seconds:.2f}s', '',
        '| Metric | Initial | Best | Delta |', '|---|---:|---:|---:|',
        *['| ' + ' | '.join(row) + ' |' for row in comparison_rows(results)], '',
        'Initial 和 Best 分别引用单一实验；候选结论适用于同一实验中的因子组合。', '',
    ]
    candidates = []
    for index, session in enumerate(sessions, 1):
        export_session(run, index, store, session, results, report, candidates)
    usage['factor_candidates'] = sum(len(item['factors']) for item in candidates)
    write_json(run / 'candidate_factors.json', redact(candidates))
    (run / 'report.md').write_text(redact('\n'.join(report)) + '\n', encoding='utf-8')
    # Candidate-stage counting happens during export, after all sessions have been traversed.
    write_json(run / 'summary.json', redact(payload))
    return usage


def export_session(run, index, store, session, results, report, candidate_library):
    identifier = session['id']
    report.extend([f'## 研究 {index}', '', session.get('brief') or '', ''])
    if conclusion := session.get('conclusion'):
        report.extend([f'**{conclusion["outcome"]}**', '', conclusion['answer'], '', conclusion['stop_reason'], ''])
    rounds = defaultdict(lambda: defaultdict(list))
    with store.transaction(identifier, write=False) as records:
        for kind in ('proposal', 'execution', 'node', 'artifact', 'evidence', 'approval', 'message', 'turn'):
            for item in records.items(kind):
                if kind in ('message', 'turn', 'approval', 'evidence'):
                    rounds[0][kind].append(item)
                else:
                    iteration = item.get('iteration') or (item.get('metadata') or item.get('preflight') or {}).get('iteration', 1)
                    if kind == 'execution':
                        iteration = records.get('node', item['node_id']).get('iteration', 1) or 1
                    rounds[iteration][kind].append(item)
    for iteration, content in sorted(rounds.items()):
        folder = run / 'iterations' / f'{index:03d}' / f'{iteration:03d}'
        folder.mkdir(parents=True, exist_ok=True)
        write_json(folder / 'records.json', redact(dict(content)))
        if not iteration:
            continue
        articles = content['artifact']
        hypotheses = [a for a in articles if a['type'] == 'StageHypothesis']
        candidates = [f for a in hypotheses for f in a['content']['factor_specifications']]
        candidate_library.extend({'session_id': identifier, 'iteration': iteration, 'hypothesis_id': a['id'],
                                  'factors': a['content']['factor_specifications']} for a in hypotheses)
        batches = [b for b in results.batches.values() if b['session_id'] == identifier and b['iteration'] == iteration]
        write_json(folder / 'candidates.json', redact(candidates))
        write_json(folder / 'experiment.json', redact([a for a in articles if a['type'] == 'StageExperiment']))
        write_json(folder / 'metrics.json', redact(batches))
        write_json(folder / 'diagnostics.json', redact([a for a in articles if a['type'] == 'StageReport']))
        write_json(folder / 'decision.json', redact([{k: b[k] for k in
                   ('experiment_id', 'decision', 'reason', 'evidence_refs', 'in_budget')} for b in batches]))
        report.extend([f'### 第 {iteration} 轮', ''])
        for kind, key, filename in [('StageHypothesis', 'hypothesis_description', 'hypothesis.md'),
                                    ('StageReflection', 'hypothesis_assessment', 'reflection.md')]:
            sections = [a['content'].get(key, '') for a in articles if a['type'] == kind]
            if sections:
                text = '\n\n'.join(sections)
                (folder / filename).write_text(redact(text) + '\n', encoding='utf-8')
                report.extend([text, ''])
        report.extend([f'- {node["capability_id"]} · {node["status"]}' for node in content['node']])
        report.extend([f'- {f["factor_name"]} · `{f["qlib_expression"]}`' for f in candidates])
        report.extend([f'- {b["decision"]} · {b["reason"]} · `{b["experiment_id"]}`' for b in batches])
        for batch in batches:
            metrics = batch['comparable']
            report.extend(['', f'评估 `{batch["evaluation_id"]}` · {batch["metric_source"]}', '',
                           '| 指标 | 对照 | 实验 |', '|---|---:|---:|'])
            for metric in [*APP_KEYS, 'CR']:
                a = metrics.get('control', {}).get(metric)
                b = metrics.get('experiment', {}).get(metric)
                report.append(f'| {metric} | {text_value(a)} | {text_value(b)} |')
        if batches:
            report.append('')
        report.extend([f'- 诊断 · {a["content"].get("summary", "")}' for a in articles if a['type'] == 'StageReport'])
        report.extend([f'- {e["status"]} · {(e.get("error") or {}).get("message", "")}'
                       for e in content['execution'] if e['status'] in ('failed', 'canceled')])
        report.extend(['', f'[本轮证据、配置和 Recorder 引用]({folder.relative_to(run).as_posix()}/records.json)', ''])
