"""Task-anchored entry to the pinned native R&D-Factor loop."""

import asyncio
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path

from rdagent.app.qlib_rd_loop.conf import FACTOR_PROP_SETTING
from rdagent.app.qlib_rd_loop.factor import FactorRDLoop
from rdagent.log import rdagent_logger as logger
from rdagent.log.timer import RD_Agent_TIMER_wrapper
from rdagent.oai.llm_utils import APIBackend
from rdagent.scenarios.qlib.proposal.factor_proposal import QlibFactorHypothesisGen


class GuidedHypothesisGen(QlibFactorHypothesisGen):
    def __init__(self, scenario, task):
        super().__init__(scenario)
        self.task = task

    def prepare_context(self, trace):
        context, json_mode = super().prepare_context(trace)
        instructions = ('首轮实现并评估原始 Seed Factor。记录其独立候选及计算结果。后续可基于反馈收录、拒绝或改进因子。'
                        '遵守字段、缺失值及交易时点约束。使用含当日的完整滚动窗口及样本标准差，原文另有规定时遵循原文。')
        context['RAG'] = '原始研究任务\n' + self.task['input'] + '\n' + instructions
        return context, json_mode


class GuidedFactorRDLoop(FactorRDLoop):
    def __init__(self, task):
        super().__init__(FACTOR_PROP_SETTING)
        self.task = task
        self.hypothesis_gen = GuidedHypothesisGen(self.trace.scen, task)

    def _propose(self):
        hypothesis = super()._propose()
        directive = '先实现原始 Seed Factor，后续方案应保留原始因子研究意图。'
        hypothesis.hypothesis = f'原始研究任务\n{self.task["input"]}\n{directive}\n{hypothesis.hypothesis}'
        return hypothesis


def request_feasibility(task):
    raw = APIBackend().build_messages_and_create_chat_completion(
        json.dumps(task, ensure_ascii=False),
        '判断任务在既定日频 CSI300 数据和提供的字段下是否可检验。只有在明确违反数据、时点或数学约束时拒绝。'
        '可执行的因子即使可能无增益也必须继续。不要设计因子。'
        '返回 JSON 对象，decision 为 proceed 或 reject，reason 为可核查的具体依据。',
        json_mode=True, json_target_type=dict[str, str],
    )
    result = json.loads(raw)
    if (set(result) != {'decision', 'reason'} or result['decision'] not in ('proceed', 'reject')
            or not isinstance(result['reason'], str) or not result['reason'].strip()):
        raise ValueError('Invalid guided feasibility response.')
    return result


def main(task_path, budget_hours, *, loop_factory=GuidedFactorRDLoop, feasibility=request_feasibility):
    task = json.loads(Path(task_path).read_text(encoding='utf-8'))
    if (set(task) != {'task_id', 'input', 'allowed_fields'}
            or task['allowed_fields'] != ['open', 'close', 'high', 'low', 'volume', 'factor']
            or not isinstance(task['input'], str) or not 0 < budget_hours <= 6):
        raise ValueError('Invalid public task or pilot budget.')
    start = datetime.now(timezone.utc)
    duration = timedelta(hours=budget_hours)
    cutoff = start + duration
    clock = Path('benchmark_budget.json')
    receipt = {'started_at_utc': start.isoformat(), 'deadline_utc': cutoff.isoformat()}
    RD_Agent_TIMER_wrapper.timer.reset(duration)
    with clock.open('x', encoding='utf-8') as stream:
        json.dump(receipt, stream)
    try:
        decision = feasibility(task)
        when = datetime.now(timezone.utc)
        if when >= cutoff:
            return 3
        with Path('guided_feasibility.json').open('x', encoding='utf-8') as stream:
            json.dump({**decision, 'at': when.isoformat()}, stream, ensure_ascii=False)
        if decision['decision'] == 'reject':
            return 0
        model_loop = loop_factory(task)
        logger.info(f'Guided benchmark task {task["task_id"]}')
        asyncio.run(model_loop.run(all_duration=f'{budget_hours}h'))
        return 0
    finally:
        ended = datetime.now(timezone.utc)
        clock.write_text(json.dumps({**receipt, 'ended_at_utc': ended.isoformat(),
                                     'elapsed_seconds': (ended - start).total_seconds()}, indent=2),
                         encoding='utf-8')
