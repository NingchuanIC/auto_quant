"""Persist one resumable rolling check per evaluation; reuse the Qlib compute queue."""
import asyncio
import logging
from .contracts import ResearchError
from .rolling_training import run_windows
from .store import now

logger = logging.getLogger(__name__)


def state_of(artifact):
    return artifact['content'].get('metadata', {}).get('walk_forward')


class RollingJobs:
    def __init__(self, runtime):
        self.runtime = runtime
        self.tasks = {}

    def schedule(self, sid, eid):
        with self.runtime.store.transaction(sid, write=False) as records:
            attempt = state_of(records.get('artifact', eid))['attempt']
        ticket = f'rolling:{eid}:{attempt}'
        prior = self.tasks.get(eid)
        if prior is None or prior.done() or prior.get_name() != ticket:
            task = asyncio.create_task(self.execute(sid, eid, attempt, ticket), name=ticket)
            self.tasks[eid] = task
            def done(finished):
                if self.tasks.get(eid) is finished:
                    self.tasks.pop(eid)
                if not finished.cancelled() and finished.exception():
                    logger.error('Rolling task %s failed: %r', eid, finished.exception())
            task.add_done_callback(done)

    @staticmethod
    def persist(records, artifact, **changes):
        state_of(artifact).update(changes)
        records.put('artifact', artifact, update=True)
        records.event('artifact.updated', {'id': artifact['id'], 'status': state_of(artifact)['status']},
                      node_id=artifact['node_id'])

    def request(self, sid, eid, attempt, command):
        rt = self.runtime
        with rt.store.transaction(sid) as records:
            rt._active(records)
            artifact = records.get('artifact', eid)
            state = state_of(artifact)
            if not state or artifact['type'] != 'StageEvaluation':
                raise ResearchError('INVALID_ROLLING_CHECK', '此评估没有滚动任务')
            if state['attempt'] != attempt:
                return state
            if command == 'retry' and state['status'] == 'failed':
                self.persist(records, artifact, status='queued', attempt=attempt+1, reason='')
            elif command == 'cancel' and state['status'] in ('queued','running'):
                self.persist(records, artifact, status='failed', reason='滚动验证已取消，可重试。')
            else:
                return state
        if command == 'retry':
            self.schedule(sid, eid)
        elif task := self.tasks.pop(eid, None):
            task.cancel()
        return state

    async def execute(self, sid, eid, attempt, ticket):
        rt = self.runtime
        async def operation():
            with rt.store.transaction(sid) as records:
                artifact = records.get('artifact', eid)
                state = state_of(artifact)
                if records.session()['status'] != 'active' or state['status'] != 'queued' or state['attempt'] != attempt:
                    return
                experiment = records.get('artifact', state['experiment_id'])
                self.persist(records, artifact, status='running')

            def update(**changes):
                with rt.store.transaction(sid) as records:
                    current = records.get('artifact', eid)
                    s = state_of(current)
                    if s['attempt'] != attempt or s['status'] != 'running' or records.session()['status'] != 'active':
                        raise asyncio.CancelledError()
                    self.persist(records, current, **changes)
                    state.update(changes)
                    if changes.get('status') == 'stopped':
                        self.stop(records, eid, changes['reason'])
                    elif changes.get('status') == 'passed':
                        rt._observe(records, f"本轮评估 {eid} 的滚动验证已放行。{changes['reason']} 可引用此评估进入报告。")
            try:
                result = await run_windows(artifact, experiment, state, update)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.exception('Rolling validation failed for %s', eid)
                reason = f"第 {state.get('current') or 1} 窗口执行失败，可重试。{str(exc)[:300] or type(exc).__name__}"
                update(status='failed', reason=reason)
            else:
                update(**result)
        await rt.queue.execute(ticket, operation)
        rt._maybe_observe(sid)

    def stop(self, records, eid, reason):
        rt = self.runtime
        records.update_session(status='stopped', stop_reason=reason, stop_evaluation_id=eid)
        records.event('session.updated', {'status':'stopped', 'reason':reason})
        turn = records.session().get('active_turn')
        if turn:
            rt._finish_turn(records, turn)
            if task := rt.turns.get(turn):
                task.cancel()
        for pending in records.items('proposal'):
            if pending['status'] == 'pending':
                records.put('proposal', {**pending, 'status':'invalidated'}, update=True)
        for execution in records.items('execution'):
            if execution['status'] in ('queued','running'):
                node = records.get('node', execution['node_id'])
                records.put('execution', {**execution, 'status':'canceled','finished_at':now(),
                    'error':ResearchError('RESEARCH_STOPPED', reason).detail()}, update=True)
                records.put('node', {**node,'status':'canceled','updated_at':now()}, update=True)
                records.event('execution.canceled', {'id':execution['id']}, node_id=node['id'])
                if task := rt.jobs.get(execution['id']):
                    task.cancel()
        for other in records.rolling_ids('running','queued'):
            artifact = records.get('artifact', other)
            self.persist(records, artifact, status='canceled', reason='本研究已由另一评估命中停止规则。')
            if task := self.tasks.get(other):
                task.cancel()

