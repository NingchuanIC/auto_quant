"""Run only paired model fits and ranking scores for a committed evaluation."""
import asyncio
import json
from uuid import uuid4

from app.contracts.base import ExecutionContext
from app.core.config import FUTURE_DATA_ROOT, STOCK_DATA_ROOT
from app.integrations.qlib.daily_rank_ic import FILENAME
from app.integrations.qlib.experiment import QlibExperimentBackend, RollingSampleShortage
from app.modules.experiment.contracts import ExperimentInput, RankICSource
from app.modules.preparation.contracts import PreparationSettings
from .capabilities import recorder_files
from .walk_forward import RollingRule, windows, score, decision


class QuietEvents:
    def emit(self, *args, **kwargs):
        pass


async def run_windows(evaluation, experiment, state, save):
    original = ExperimentInput.model_validate(experiment['metadata']['stage_input'])
    settings = original.preparation.settings
    if not original.research_validation_only or not settings.baseline_factors:
        raise ValueError('缺少冻结的开发期实验或对照因子配置')
    rule = RollingRule.model_validate(state['rule'])
    if evaluation.get('content', {}).get('metadata', {}).get('backtest_status') == 'insufficient_evidence':
        return decision([], rule, '原开发期评估缺少可比较的回测结果。')
    if 'plan' not in state:
        root = FUTURE_DATA_ROOT if settings.asset_type == 'future' else STOCK_DATA_ROOT
        calendar = (root / 'qlib_cn/calendars/day.txt').read_text().splitlines()
        plan, gap = windows(calendar, settings)
        save(plan=plan, calendar_gap=gap)
    plan = state['plan']
    if not plan:
        return decision([], rule, state['calendar_gap'])
    completed = list(state['windows'])
    for fold in plan[len(completed):]:
        number = fold['number']
        save(current=number)
        if settings.model != 'LinearModel' and fold['train_capacity'] < 4:
            return decision(completed, rule, f'第 {number} 个窗口训练期无法留出内部早停区间。')
        inp = original.model_copy(deep=True)
        inp.run_id = str(uuid4())
        inp.rank_ic_source = RankICSource(session_id=evaluation['session_id'],
            stage_lineage=evaluation['metadata']['stage_lineage'], evaluation_id=evaluation['id'], window_number=number)
        inp.preparation.settings = PreparationSettings.model_validate({**settings.model_dump(),
            'train_start':fold['train_start'], 'train_end':fold['train_end'],
            'valid_start':fold['score_start'], 'valid_end':fold['score_end']})
        ctx = ExecutionContext(run_id=inp.run_id, iteration_id=inp.iteration_id, correlation_id=evaluation['id'])
        try:
            async with asyncio.timeout(2400):
                out = await QlibExperimentBackend(QuietEvents()).execute(inp, ctx)
        except RollingSampleShortage as exc:
            return decision(completed, rule, f'第 {number} 窗口数据不足，{exc}。')
        group = next(g for g in out.group_results if g['group'] == 'experiment')
        path, = recorder_files([group], [FILENAME])
        daily = json.loads(path.read_bytes())
        if (daily['source']['evaluation_id'], daily['source']['window_number']) != (evaluation['id'], number):
            raise ValueError('窗口逐日证据来源不匹配')
        result = score(fold, daily['rows'], rule)
        result.update(recorders=daily['source']['recorders'], segments=daily['segments'])
        completed.append(result)
        save(windows=list(completed))
    return decision(completed, rule)

