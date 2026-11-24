"""Re-fit the frozen model pair for each approved walk-forward window."""
import asyncio
import hashlib
import json
from uuid import uuid4

from app.contracts.base import ExecutionContext
from app.core.config import FUTURE_DATA_ROOT, STOCK_DATA_ROOT
from app.integrations.qlib.daily_rank_ic import FILENAME
from app.integrations.qlib.experiment import ExperimentError, QlibExperimentBackend, RollingSampleShortage
from app.integrations.qlib.labels import label_expression
from app.modules.experiment.contracts import RankICSource
from app.modules.preparation.contracts import PreparationSettings

from .capabilities import recorder_files
from .contracts import ResearchError
from .walk_forward import decision, score


def calendar_path(settings):
    root = FUTURE_DATA_ROOT if settings.asset_type == 'future' else STOCK_DATA_ROOT
    return root / 'qlib_cn/calendars/day.txt'


async def run_windows(frozen, context, events, session_id, lineage):
    settings = frozen.experiment.preparation.settings
    rule = frozen.rule
    path = calendar_path(settings)
    if hashlib.sha256(path.read_bytes()).hexdigest() != frozen.calendar_sha256:
        raise ResearchError('STALE_PROPOSAL', '滚动验证交易日历已变化，请重新预检和审批。')

    completed, files = [], []
    backend = QlibExperimentBackend(events)
    for window in frozen.windows:
        fold = window.model_dump(mode='json')
        number = window.number
        events.emit(context.run_id, 'WALK_FORWARD_PROGRESS', f'正在复核第 {number} 个滚动窗口',
                    payload={'window': number, 'current': number - 1, 'total': 3})

        # Every fold starts with a fresh pair of models and the same frozen configuration.
        inp = frozen.experiment.model_copy(deep=True)
        inp.run_id = str(uuid4())
        inp.research_validation_only = True
        inp.rank_ic_source = RankICSource(session_id=session_id, stage_lineage=lineage,
                                         evaluation_id=frozen.evaluation_id, window_number=number)
        inp.preparation.settings = PreparationSettings.model_validate({
            **settings.model_dump(), 'train_start': window.train_start, 'train_end': window.train_end,
            'valid_start': window.score_start, 'valid_end': window.score_end,
        })
        ctx = ExecutionContext(run_id=inp.run_id, iteration_id=inp.iteration_id, correlation_id=context.correlation_id)
        if min(window.train_capacity, window.score_capacity) < rule.min_valid_days:
            completed.append({**score(fold, [], rule), 'gap': '剔除标签边界后的日历容量低于批准门槛。'})
            continue
        try:
            async with asyncio.timeout(2400):
                output = await backend.execute(inp, ctx)
        except RollingSampleShortage as exc:
            completed.append({**score(fold, [], rule), 'gap': str(exc)})
            continue
        except ExperimentError as exc:
            raise ResearchError('WALK_FORWARD_TRAINING_FAILED', f'第 {number} 窗口训练失败：{exc}', retryable=True) from None

        groups = {group['group']: group for group in output.group_results}
        if output.execution_status != 'COMPLETED' or set(groups) != {'control', 'experiment'}:
            raise ResearchError('OUTPUT_VALIDATION_FAILED', f'第 {number} 窗口缺少配对模型。')
        daily_path, = recorder_files([groups['experiment']], [FILENAME])
        daily = json.loads(daily_path.read_bytes())
        recorders = {name: {key: group[key] for key in ('experiment_id', 'recorder_id')} for name, group in groups.items()}
        expected = {**inp.rank_ic_source.model_dump(), 'experiment_run_id': inp.run_id,
                    'iteration_id': inp.iteration_id, 'recorders': recorders}
        segments = daily['segments']
        if (daily['source'] != expected or daily['schema_version'] != 1
                or daily['label_expression'] != label_expression(settings.label_horizon_days)
                or segments != output.training_metadata['segments']
                or segments['test'] != [fold['score_start'], fold['score_label_end']]
                or segments['train'][0] != fold['train_start']
                or not fold['train_start'] <= segments['train'][1] <= fold['train_label_end']):
            raise ResearchError('OUTPUT_VALIDATION_FAILED', f'第 {number} 窗口的逐日证据来源、标签或范围不符。')

        completed.append({**score(fold, daily['rows'], rule), 'recorders': recorders, 'segments': segments})
        files.append(daily_path)
    if hashlib.sha256(path.read_bytes()).hexdigest() != frozen.calendar_sha256:
        raise ResearchError('INCOMPATIBLE_DATASET', '滚动执行期间交易日历已变化，结果未提交。', retryable=True)
    return decision(completed, rule, frozen.calendar_gap), files
