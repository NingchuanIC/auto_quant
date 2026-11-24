"""A single-process FIFO gate for Qlib preparation, training and evaluation."""
import asyncio
from collections import deque

from app.integrations.qlib.experiment import ExperimentCancelled, ExperimentError


class ComputeQueue:
    def __init__(self, capacity=1):
        if capacity < 1:
            raise ValueError('计算并发数必须至少为 1')
        self.capacity = capacity
        self.waiting = deque()
        self.active = set()

    def position(self, run_id):
        return next((i for i, (run, _) in enumerate(self.waiting, 1) if run == run_id), None)

    def _advance(self):
        while self.waiting and len(self.active) < self.capacity:
            run_id, future = self.waiting.popleft()
            if not future.done():
                self.active.add(run_id)
                future.set_result(None)

    def cancel_waiting(self, run_id):
        for run, future in self.waiting:
            if run == run_id and not future.done():
                future.set_exception(ExperimentCancelled('已取消排队'))
                return True
        return False

    async def execute(self, run_id, operation):
        if run_id in self.active or self.position(run_id) is not None:
            raise RuntimeError('研究已在计算队列中')
        future = asyncio.get_running_loop().create_future()
        self.waiting.append((run_id, future))
        self._advance()
        try:
            await future
            return await operation()
        finally:
            if run_id in self.active:
                self.active.remove(run_id)
            else:
                self.waiting = deque(item for item in self.waiting if item[1] is not future)
                if not future.done():
                    future.cancel()
            self._advance()


def validate_trial_settings(settings):
    if (settings.num_boost_round > 2000 or settings.max_depth > 12 or settings.num_leaves > 512
            or settings.mlp_max_steps > 2000 or settings.mlp_hidden_size > 512
            or settings.mlp_batch_size > 10000
            or (settings.market == 'all' and (settings.instrument_limit is None or settings.instrument_limit > 1000))):
        raise ExperimentError('试用版计算参数超出资源限制；全市场股票研究最多选择 1000 个标的。')


class QueuedModule:
    def __init__(self, module, queue):
        self.module = module
        self.queue = queue

    async def execute(self, input_data, context):
        settings = getattr(input_data, 'settings', None)
        if settings is not None:
            validate_trial_settings(settings)
        return await self.queue.execute(context.run_id, lambda: self.module.execute(input_data, context))
