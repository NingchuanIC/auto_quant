"""Direct model controls for the V2 factor discovery experiment."""

import asyncio
from datetime import datetime, timedelta
import re
from uuid import uuid4

from app.cli.metrics import normalize
from app.cli.official_qlib import apply_matrix, load_profile
from app.integrations.qlib.expressions import UnsafeExpression, compile_expression
from app.integrations.qlib.official_workflow import train
from app.llm.gateway import LLMRequest
from app.llm.providers.deepseek import ChatCompletionProvider, DeepSeekProvider

from .artifacts import read_alpha20
from .common import write

PROMPT = (
    '使用任务给出的日频字段构造一个可执行的 Qlib 因子。首轮先构造原始 Seed Factor。'
    '窗口含当日，要求完整窗口，标准差为样本标准差，原文另有规定时遵循原文。'
    '使用 Ref($close, n) 引用 n 日前数据。不得引用未来、其他标的或未授权字段。'
    '如果因子不可实现，说明具体字段或时点原因。返回 JSON 对象，键为 decision、expression、reason。'
    'decision 可以是 propose、reject 或 stop。仅在 propose 时给出单一 Qlib 表达式，'
    '其余情况 expression 为 null。'
)


def validate_reply(reply, fields):
    if (set(reply) != {'decision', 'expression', 'reason'} or not isinstance(reply['reason'], str)
            or not reply['reason'].strip() or reply['decision'] not in ('propose', 'reject', 'stop')):
        raise ValueError('Invalid direct model candidate response.')
    expression = reply['expression']
    if reply['decision'] != 'propose':
        if expression is not None:
            raise ValueError('A rejection or stop must have a null expression.')
        return None
    if not isinstance(expression, str):
        raise ValueError('A proposal must contain a Qlib expression.')
    used_fields = set(re.findall(r'\$([A-Za-z_][A-Za-z0-9_]*)', expression.lower()))
    if not used_fields <= set(fields) or re.search(r'\b(?:ChangeInstrument|Mask)\s*\(', expression):
        raise UnsafeExpression('The candidate exceeds its daily field or instrument scope.')
    compile_expression(expression)
    return expression


def backtest(provider, directory, expressions, seed, workers, threads):
    profile, _, workflow = load_profile('rd_agent_common')
    apply_matrix(workflow, {'expressions': {name: compile_expression(expression)
                                          for name, expression in expressions.items()}, 'append': False})
    workflow['qlib_init'].update(provider_uri=str(provider), kernels=workers,
                                expression_cache=None, dataset_cache=None)
    model = workflow['task']['model']['kwargs']
    model.update(seed=seed, num_threads=threads, device_type='cpu')
    plan = {**profile, 'workflow': workflow, 'tracking': str(directory / 'mlruns'),
            'dataset': {'layout': 'native'}}
    result = train(plan)
    values = normalize(result['metrics']['raw_metrics'], result['metrics']['raw_keys'])
    write(directory / 'backtest.json', {'metrics': values, 'experiment_id': result['experiment_id'],
                                       'recorder_id': result['recorder_id']})
    return values


def run(output, method, task, key, *, provider, started, hours, model, seed, workers, threads):
    import json
    from datetime import timezone

    output.mkdir()
    baseline = read_alpha20()
    deadline = datetime.fromisoformat(started) + timedelta(hours=hours)
    provider_client = DeepSeekProvider(key) if isinstance(key, str) else ChatCompletionProvider(key)
    direct = method == 'vanilla_llm'
    control = None
    selected = None
    best_score = None
    feedback = None
    seen = set(baseline.values())
    rows = []
    while datetime.now(timezone.utc) < deadline:
        payload = {'task': task['input'], 'allowed_fields': task['allowed_fields']}
        if not direct:
            payload['last_research_feedback'] = feedback
        request = LLMRequest(request_id=str(uuid4()), run_id=output.parent.name, module_name='factor_research_v2',
                             model=model, system_prompt=PROMPT,
                             user_prompt=json.dumps(payload, ensure_ascii=False), temperature=0.2)
        response = asyncio.run(provider_client.generate(request))
        reply = response.response
        index = len(rows) + 1
        row = {'index': index, 'response': reply, 'input_tokens': response.input_tokens,
               'output_tokens': response.output_tokens}
        rows.append(row)
        row['status'] = 'BUDGET_EXHAUSTED'
        if datetime.now(timezone.utc) >= deadline:
            write(output / 'trajectory.json', rows)
            break
        try:
            expression = validate_reply(reply, task['allowed_fields'])
        except (UnsafeExpression, ValueError) as error:
            row.update(status='INVALID_CANDIDATE', reason=str(error))
        else:
            if expression is None:
                row['status'] = reply['decision'].upper()
                write(output / 'trajectory.json', rows)
                return 0
            candidate = {'name': f'direct_factor_{index:03d}', 'expression': expression}
            if not (output / 'seed.json').is_file():
                write(output / 'seed.json', candidate)
            if expression in seen:
                row['status'] = 'DUPLICATE'
            else:
                seen.add(expression)
                if direct:
                    selected = candidate
                else:
                    if control is None:
                        folder = output / 'control'
                        folder.mkdir()
                        control = backtest(provider, folder, baseline, seed, workers, threads)
                        best_score = control['ARR']
                    folder = output / f'candidate-{index:03d}'
                    folder.mkdir()
                    metrics = backtest(provider, folder, {**baseline, candidate['name']: expression},
                                       seed, workers, threads)
                    row['metrics'] = metrics
                    if datetime.now(timezone.utc) < deadline and metrics['ARR'] > best_score:
                        selected, best_score = candidate, metrics['ARR']
                if datetime.now(timezone.utc) < deadline:
                    row['status'] = 'SELECTED' if selected == candidate else 'REJECTED'
        write(output / 'trajectory.json', rows)
        if selected is not None and row['status'] == 'SELECTED':
            write(output / 'selection.json', {'factor': selected, 'finished_at_utc': datetime.now(timezone.utc).isoformat()})
        if direct:
            return 0
        feedback = {key: row[key] for key in ('response', 'status', 'metrics', 'reason') if key in row}
    return 3
