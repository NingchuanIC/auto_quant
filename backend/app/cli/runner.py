"""Drive the existing Director and Runtime in one event loop."""

import asyncio
import json
import logging
from time import monotonic
from datetime import datetime, timedelta, timezone
from itertools import count
from uuid import UUID, uuid4, uuid5

from app.research_v2.contracts import CreateSession, Decision, Message, ResearchError
from app.research_v2.runtime import ResearchRuntime
from app.research_v2.stages import registered_stage_registry
from app.research_v2.store import SessionStore

from .artifacts import comparison_rows, export_run, redact
from .config import digest_json, write_json
from .policy import HeadlessApprovalPolicy, RunLibrary
from .result import Results

LOGGER = logging.getLogger(__name__)


def utc_now():
    return datetime.now(timezone.utc)


class ResearchBudget:
    def __init__(self, started_at, hours):
        self.start = datetime.fromisoformat(started_at)
        self.deadline = self.start + timedelta(hours=hours)
        self.startup_elapsed = max(0, (utc_now() - self.start).total_seconds())
        self.resume_clock = monotonic()
        self.stop_clock = self.resume_clock + hours * 3600 - self.startup_elapsed

    def expired(self):
        return monotonic() >= self.stop_clock or utc_now() >= self.deadline

    def remaining(self):
        return max(0, min(self.stop_clock - monotonic(), (self.deadline - utc_now()).total_seconds()))

    def elapsed(self):
        return round(self.startup_elapsed + monotonic() - self.resume_clock, 3)


def decision(offer, feedback=''):
    return Decision(version=offer['version'], digest=offer['digest'], feedback=feedback)


class HeadlessResearchRunner:
    def __init__(self, run, frozen, manifest, *, server_key='', verbose=False, agent=None, registry=None):
        self.run, self.frozen, self.manifest = run, frozen, manifest
        self.verbose = verbose
        self.budget = ResearchBudget(manifest['budget_started_at'], frozen['budget_hours'])
        self.library = RunLibrary(run / 'factor_library.sqlite3', frozen['initial_factors'])
        self.policy = HeadlessApprovalPolicy(frozen, self.library)
        registry = registry or registered_stage_registry()
        self.policy.install(registry)
        self.store = SessionStore(run / 'research.sqlite3')
        self.runtime = ResearchRuntime(self.store, self.library, registry=registry, server_key=server_key, agent=agent)
        if frozen.get('autonomous'):
            self.runtime.benchmark_history = []
        self.results = Results(frozen, run / 'outputs')
        self.cursors = {}
        self.node_names = {}
        self.feedback = set()

    def display_events(self, session_id):
        with self.store.transaction(session_id, write=False) as records:
            while events := records.events(self.cursors.get(session_id, 0)):
                for event in events:
                    event_type, payload = event['type'], event['payload']
                    if event_type == 'node.created':
                        self.node_names[payload['id']] = (payload['capability_id'], payload.get('iteration', 1))
                    if event_type in ('execution.started', 'execution.completed', 'execution.failed', 'execution.canceled'):
                        name, iteration = self.node_names.get(payload['node_id'], ('stage.unknown', 1))
                        label = name.removeprefix('stage.').upper()
                        duration = ''
                        if payload.get('finished_at') and payload.get('started_at'):
                            seconds = (datetime.fromisoformat(payload['finished_at']) - datetime.fromisoformat(payload['started_at'])).total_seconds()
                            duration = f' {seconds:.1f}s'
                        state = 'RUNNING' if event_type == 'execution.started' else event_type.split('.')[1].upper()
                        print(f'[{iteration:02d}] {label:<25} {state:<10}{duration}', flush=True)
                        LOGGER.info('%s %s %s', session_id, name, state)
                    if self.verbose and event_type == 'execution.log':
                        print(redact(payload.get('message', '')), flush=True)
                self.cursors[session_id] = events[-1]['sequence']

    def ingest(self, session_id):
        with self.store.transaction(session_id, write=False) as records:
            batches = self.results.ingest(records, self.budget.deadline)
        for batch in batches:
            if batch['decision'] == 'ACCEPTED' and self.frozen['factor_policy'] == 'cumulative':
                self.library.promote(batch, self.policy.settings.asset_type)
        if batches:
            write_json(self.run / 'score_checkpoint.json', redact({
                'progress': self.results.progress, 'best': self.results.best, 'initial': self.results.initial,
                'current_factors': self.policy.baseline(),
            }))

    @staticmethod
    def signature(offer):
        return digest_json({key: offer[key] for key in ('capability_id', 'parameters', 'input_versions')})

    def review_pending(self, session_id, offer, snapshot):
        signature = self.signature(offer)
        reason = self.policy.rejection(offer)
        prior = [p for p in snapshot['proposals'] if p['id'] != offer['id'] and p['status'] in ('approved', 'rejected')
                 and self.signature(p) == signature]
        retry = bool(offer.get('retry_of'))
        if prior and not retry:
            reason = reason or '相同阶段、冻结参数和输入已被处理，请基于现有证据收尾。'
        if not reason:
            try:
                self.runtime.approve(session_id, offer['id'], decision(offer, '依据 CLI 启动时冻结的授权批准。'))
                return None
            except ResearchError as error:
                reason = f'{error.code} · {error}'
        LOGGER.info('Rejected headless proposal %s %s', offer['id'], redact(reason))
        self.runtime.reject(session_id, offer['id'], decision(offer, reason))
        repeated_rejection = any(p['status'] == 'rejected' for p in prior)
        denied = sum(p['status'] == 'rejected' for p in snapshot['proposals'])
        return ('BLOCKED', reason) if repeated_rejection or denied >= 2 else None

    async def drive(self, session_id, *, resume=False):
        while True:
            self.display_events(session_id)
            self.ingest(session_id)
            if self.budget.expired():
                return 'BUDGET_EXHAUSTED', '已到研究预算截止时间。'
            snapshot = self.store.snapshot(session_id)
            session = snapshot['session']
            busy = any(row['status'] in ('queued', 'running') for row in snapshot['executions'])
            if session.get('active_turn') or busy:
                await asyncio.sleep(min(0.1, self.budget.remaining()))
                continue
            if session.get('conclusion') or session.get('status') == 'stopped':
                return 'COMPLETED', '研究已提交结论或达到注册阶段停止规则。'
            if pending := next((p for p in snapshot['proposals'] if p['status'] == 'pending'), None):
                terminal = self.review_pending(session_id, pending, snapshot)
                if terminal:
                    return terminal
                continue
            if error := snapshot.get('agent_error'):
                code = error['code']
                if code in ('MAX_ITERATIONS_REACHED', 'HEADLESS_SCOPE', 'MISSING_HYPOTHESIS'):
                    return 'BLOCKED', f'{code} · {error["message"]}'
                if resume and (error.get('retryable') or code in ('AGENT_INTERRUPTED', 'CANCELED')):
                    resume = False
                    retryable_turn = snapshot.get('retryable_event_turn_id')
                    if retryable_turn:
                        self.runtime.retry_planning(session_id, retryable_turn)
                        continue
                    self.continue_session(session_id, '从已持久化的阶段与证据继续。', new_request=True)
                    continue
                return 'ERROR', f'{code} · {error["message"]}'
            latest = snapshot['executions'][-1] if snapshot['executions'] else None
            if latest and latest['status'] in ('failed', 'canceled'):
                error = latest.get('error') or {}
                offer = next(p for p in snapshot['proposals'] if p['id'] == latest['proposal_id'])
                if not offer.get('retry_of') and error.get('retryable') and (latest['status'] != 'canceled' or resume):
                    retry = self.runtime.retry(session_id, latest['id'])
                    if retry['status'] == 'pending':
                        continue
                state = 'BLOCKED' if error.get('code') in ('HYPOTHESIS_BLOCKED', 'HEADLESS_SCOPE') else 'ERROR'
                return state, f'{error.get("code", latest["status"])} · {error.get("message", "阶段未完成。")}'
            if session_id not in self.feedback:
                self.feedback.add(session_id)
                self.continue_session(session_id, '无法获得额外输入。请按原始研究问题与冻结配置处理，或根据现有证据提交结论。')
                continue
            return 'BLOCKED', '研究缺少可执行的下一步或结论，已用完一次澄清反馈。'

    def continue_session(self, session_id, message, *, new_request=False):
        request_id = uuid4() if new_request else uuid5(UUID(session_id), message)
        self.runtime.send(session_id, Message(request_id=str(request_id), message=message))

    def sessions(self):
        existing = {item['id']: item for item in self.store.sessions()}
        tasks = self.manifest.get('tasks', {})
        total = (len(tasks) + 1 if self.frozen.get('autonomous') else len(self.frozen['hypotheses']))
        ids = [str(uuid5(UUID(self.manifest['run_id']), str(i))) for i in range(total)]
        return [existing[identifier] for identifier in ids if identifier in existing]

    def next_research_brief(self, tasks):
        goal = self.frozen['autonomous_goal']
        if not tasks:
            return goal
        history = []
        for session in self.sessions():
            prior = tasks.get(session['id'])
            if prior is None:
                continue
            ledger = self.store.snapshot(session['id'])
            artifacts = ledger.get('artifacts', [])
            history.append({
                'task': session['id'], 'status': prior['status'], 'reason': prior['reason'][:220],
                'hypotheses': [a['content'].get('hypothesis_description', '')[:180]
                               for a in artifacts if a['type'] == 'StageHypothesis'][-2:],
                'diagnostics': sorted({n['capability_id'] for n in ledger.get('nodes', [])
                                       if n['status'] == 'completed'}),
                'decisions': [{'decision': b['decision'], 'reason': b['reason'][:180],
                               'factors': [f['factor_name'] for f in b['factors']]}
                              for b in self.results.batches.values() if b['session_id'] == session['id']][-2:],
            })
        write_json(self.run / 'benchmark_history.json', redact(history))
        self.runtime.benchmark_history = redact(history)
        best = self.results.best
        unresolved = '请结合已拒绝批次和失败阶段，独立选择下一项尚未验证的假设。'
        recent = redact(json.dumps(history[-3:], ensure_ascii=False))[-2600:]
        return (f'{goal}\n本轮从当前累计因子库出发。'
                f'已完成任务数 {len(history)}。当前最优实验 {best["experiment_id"] if best else "尚无"}。'
                f'{unresolved}\n近期研究记录\n{recent}')[:3950]

    def stop_session(self, session_id):
        snapshot = self.store.snapshot(session_id)
        if snapshot['session'].get('status') != 'active':
            return
        if turn_id := snapshot['session'].get('active_turn'):
            self.runtime.cancel_turn(session_id, turn_id)
        for execution in snapshot['executions']:
            if execution['status'] in ('queued', 'running'):
                self.runtime.cancel(session_id, execution['id'])

    async def execute(self, *, resume=False):
        completed = self.manifest.setdefault('tasks', {})
        status, reason = 'COMPLETED', '全部研究任务已处理。'
        active_id = None
        try:
            for session in self.sessions():
                self.ingest(session['id'])
            if not self.budget.expired():
                self.runtime.resume()
            autonomous = self.frozen.get('autonomous')
            schedule = ((i, None) for i in count()) if autonomous else enumerate(self.frozen['hypotheses'])
            consecutive_errors = 0
            previous_error = None
            for index, hypothesis in schedule:
                if self.budget.expired():
                    status, reason = 'BUDGET_EXHAUSTED', '已到研究预算截止时间。'
                    break
                session_id = str(uuid5(UUID(self.manifest['run_id']), str(index)))
                if session_id in completed and (autonomous or completed[session_id]['status'] == 'COMPLETED'):
                    continue
                active_id = session_id
                if autonomous:
                    hypothesis = self.next_research_brief(completed)
                    print(f'\n[Research Task {index + 1:03d}]', flush=True)
                self.runtime.create_session(CreateSession(
                    market=self.policy.settings.asset_type, hypothesis=hypothesis,
                    approval_mode='manual', request_id=UUID(session_id), research_preferences=self.policy.preferences(),
                ))
                task_status, task_reason = await self.drive(session_id, resume=resume)
                completed[session_id] = {'status': task_status, 'reason': redact(task_reason)}
                write_json(self.run / 'manifest.json', self.manifest)
                if autonomous and task_status != 'BUDGET_EXHAUSTED':
                    if task_status == 'ERROR':
                        consecutive_errors = consecutive_errors + 1 if task_reason == previous_error else 1
                        previous_error = task_reason
                        if consecutive_errors >= 3:
                            status, reason = 'ERROR', task_reason
                            break
                    else:
                        consecutive_errors = 0
                        previous_error = None
                    self.stop_session(session_id)
                    continue
                if task_status != 'COMPLETED':
                    status, reason = task_status, task_reason
                    if (self.frozen['command'] != 'benchmark' or task_status == 'BUDGET_EXHAUSTED'):
                        break
            if status == 'COMPLETED' and any(t['status'] != 'COMPLETED' for t in completed.values()):
                status, reason = 'ERROR', '至少一个研究任务未成功完成。'
        except (asyncio.CancelledError, KeyboardInterrupt):
            status, reason = (('BUDGET_EXHAUSTED', '已到研究预算截止时间。') if self.budget.expired()
                              else ('CANCELLED', '收到中断，已停止排队与运行任务。'))
        except ResearchError as error:
            status, reason = 'ERROR', f'{error.code} · {error}'
        except Exception as error:
            LOGGER.error('Headless runtime error type: %s', type(error).__name__)
            status, reason = 'ERROR', redact(f'{type(error).__name__} · {error}')
        finally:
            try:
                if active_id and status in ('CANCELLED', 'BUDGET_EXHAUSTED') and any(s['id'] == active_id for s in self.sessions()):
                    self.stop_session(active_id)
            finally:
                await self.runtime.close()
        sessions = self.sessions()
        for session in sessions:
            self.ingest(session['id'])
            self.display_events(session['id'])
        result = self.results.result(self.manifest['run_id'], sessions, status, redact(reason), self.budget.elapsed())
        usage = export_run(self.run, self.store, sessions, self.results, result, deadline=self.budget.deadline,
                           current_factors=self.policy.baseline())
        self.manifest.update(status=status)
        write_json(self.run / 'manifest.json', self.manifest)
        self.print_summary(result, usage)
        return result

    def print_summary(self, result, usage):
        print(f'\nExecution: {result.status}\nResearch Result: {result.factor_decision}\nReason: {result.decision_reason}')
        print(f'Runtime: {result.elapsed_seconds:.1f}s · Research Tasks: {usage["research_tasks"]} · '
              f'Completed Experiments: {usage["completed_experiments"]} · Training Attempts: {usage["model_training_attempts"]}')
        print(f'Accepted Batches: {usage["accepted_factor_batches"]} · Rejected Batches: {len(result.rejected_factors)}')
        if result.accepted_factors:
            print('New Factors (one verified batch):')
            for factor in result.accepted_factors:
                print(redact(f'  {factor["factor_name"]}: {factor["qlib_expression"]}'))
        if self.results.initial:
            print(f'{"Metric":<12} {"Initial":>12} {"Best":>12} {"Delta":>12}')
            for metric, a, b, delta in comparison_rows(self.results):
                print(f'{metric:<12} {a:>12} {b:>12} {delta:>12}')
        print(f'Report: {self.run / "report.md"}', flush=True)
