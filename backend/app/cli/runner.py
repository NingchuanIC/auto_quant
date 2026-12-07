"""Drive the existing Director and Runtime in one event loop."""

import asyncio
import json
import logging
import os
from threading import Event, Thread
from time import monotonic
from datetime import datetime, timedelta, timezone
from itertools import count
from uuid import UUID, uuid4, uuid5

from app.research_v2.contracts import CreateSession, Decision, Message, ProposalDraft, ResearchError
from app.research_v2.mode import ResearchMode
from app.research_v2.runtime import ResearchRuntime
from app.research_v2.recovery import CORE_INTEGRITY_ERRORS, OPTIONAL_DIAGNOSTICS
from app.research_v2.stages import registered_stage_registry
from app.research_v2.store import SessionStore

from .artifacts import comparison_rows, export_run, redact
from .budget_mode import (
    affordable_diagnostics, experiment_key, failed_permanently, operation_seconds, original_causality_issue,
    recover_reflection, recovery_actions,
)
from .config import digest_json, write_json
from .policy import HeadlessApprovalPolicy, RunLibrary
from .result import Results

LOGGER = logging.getLogger(__name__)
PROGRESS_INTERVAL = 25.0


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
        return monotonic() >= self.stop_clock

    def remaining(self):
        return max(0, self.stop_clock - monotonic())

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
        self.budget_driven = self.policy.budget_driven
        registry = registry or registered_stage_registry()
        self.policy.install(registry)
        self.store = SessionStore(run / 'research.sqlite3')
        self.runtime = ResearchRuntime(self.store, self.library, registry=registry, server_key=server_key, agent=agent,
                                       research_mode=ResearchMode(frozen.get('research_mode', 'adaptive')))
        if self.budget_driven:
            self.runtime.budget_context = self.budget_context
        if frozen.get('autonomous'):
            self.runtime.benchmark_history = []
        self.results = Results(frozen, run / 'outputs')
        self.cursors = {}
        self.node_names = {}
        self.feedback = set()
        self.last_progress = {}
        self.last_progress_refresh = float('-inf')
        self.progress_snapshot = None
        self.last_operations = {}
        self.worker_pids = {}
        self.recovery_counters = {}

    def display_events(self, session_id):
        with self.store.transaction(session_id, write=False) as records:
            while events := records.events(self.cursors.get(session_id, 0)):
                for event in events:
                    event_type, payload = event['type'], event['payload']
                    if self.budget_driven and event_type in (
                        'execution.started', 'execution.completed', 'artifact.committed', 'execution.log', 'execution.progress',
                        'agent.activity', 'agent.completed', 'agent.failed', 'research.recovery_requested',
                    ):
                        self.last_operations.setdefault(session_id, {})[event_type] = event
                        if payload.get('worker_pid'):
                            self.worker_pids[event['execution_id']] = payload['worker_pid']
                    if self.budget_driven:
                        counter = self.recovery_counters.setdefault(session_id, {'total': 0, 'recovered': 0})
                        if event_type in ('agent.failed', 'execution.failed') and not failed_permanently(payload['error']):
                            counter['total'] += 1
                        if event_type == 'artifact.committed' and payload.get('type') in (
                            'StageHypothesis', 'StagePreparation', 'StageExperiment', 'StageEvaluation', 'StageReflection',
                        ):
                            counter['recovered'] = counter['total']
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
            promote = batch['decision'] == 'ACCEPTED' and self.frozen['factor_policy'] == 'cumulative'
            if promote and (not self.budget_driven or batch['experiment_id'] == self.results.best['experiment_id']):
                ids = self.library.promote(batch, self.policy.settings.asset_type)
                if self.budget_driven:
                    self.library.incumbent_ids = ids
        if batches:
            write_json(self.run / 'score_checkpoint.json', redact({
                'progress': self.results.progress, 'best': self.results.best, 'initial': self.results.initial,
                'current_factors': self.policy.baseline(),
            }))

    def signature(self, offer):
        keys = ('capability_id', 'input_versions')
        if not (self.budget_driven and offer['capability_id'] == 'stage.hypothesis' and offer['input_versions']):
            keys += ('parameters',)
        return digest_json({key: offer[key] for key in keys})

    def review_pending(self, session_id, offer, snapshot):
        signature = self.signature(offer)
        reason = self.policy.rejection(offer)
        prior = [p for p in snapshot['proposals'] if p['id'] != offer['id'] and p['status'] in ('approved', 'rejected')
                 and self.signature(p) == signature]
        retry = bool(offer.get('retry_of'))
        if prior and not retry:
            hint = '请依据已有证据变更研究方向。' if self.budget_driven else '请基于现有证据收尾。'
            if self.budget_driven and offer['capability_id'] == 'stage.hypothesis' and offer['input_versions']:
                previous_ids = {p['id'] for p in prior}
                previous_hypothesis = next((artifact_id for node in reversed(snapshot['nodes'])
                                            if node['proposal_id'] in previous_ids and node['status'] == 'completed'
                                            for artifact_id in node['output_artifact_ids']), None)
                if previous_hypothesis:
                    hint = f'直接引用已生成的 StageHypothesis {previous_hypothesis} 提交 stage.preparation。'
            reason = reason or '相同阶段、冻结参数和输入已被处理。' + hint
        if self.budget_driven and not reason and not retry and (key := experiment_key(offer)):
            proposals = {p['id']: p for p in snapshot['proposals']}
            for execution in snapshot['executions']:
                previous = proposals[execution['proposal_id']]
                if experiment_key(previous) == key and execution['status'] in ('completed', 'failed'):
                    reason = f'相同候选表达式和冻结设置已有执行 {execution["id"]}，请复用证据或更换候选。'
                    break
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
        return ('BLOCKED', reason) if not self.budget_driven and (repeated_rejection or denied >= 2) else None

    def budget_context(self, session_id):
        batches = [batch for batch in self.results.batches.values() if batch['session_id'] == session_id]
        return {
            'remaining_seconds': round(self.budget.remaining()),
            'conclusion_allowed': self.runtime.budget_closing,
            'evaluated_experiments': len(batches),
            'best_experiment': self.results.best['experiment_id'] if self.results.best else None,
            'recent_decisions': [{
                'experiment': batch['experiment_id'], 'evaluation': batch['evaluation_id'],
                'factors': [factor['qlib_expression'][:300] for factor in batch['factors'][:5]],
                'decision': batch['decision'], 'reason': batch['reason'], 'duplicate_matches': batch['candidate_relations'][:5],
            } for batch in batches[-6:]],
        }

    def progress(self, session_id, snapshot):
        clock = monotonic()
        if clock - self.last_progress_refresh < 1:
            return
        self.last_progress_refresh = clock
        batches = [batch for batch in self.results.batches.values() if batch['session_id'] == session_id]
        nodes = {node['id']: node for node in snapshot['nodes']}
        executions = snapshot['executions']
        active = next((e for e in reversed(executions) if e['status'] in ('queued', 'running')), None)
        completed = [e for e in executions if e['status'] == 'completed']
        failures = self.recovery_counters.get(session_id, {})
        observed = self.last_operations.get(session_id, {})
        artifact_event = observed.get('artifact.committed', {})
        started = (active or {}).get('started_at') or (active or {}).get('created_at')
        active_logs = max((observed.get(name, {}) for name in ('execution.log', 'execution.progress')),
                          key=lambda entry: entry.get('sequence', 0))
        active_payload = (active_logs.get('payload', {}) if active and active_logs.get('execution_id') == active['id'] else {})
        planning = snapshot['session'].get('active_turn')
        node = nodes.get((active or (executions[-1] if executions else {})).get('node_id'), {})
        best = self.results.best
        last_success = max((observed.get(name, {}) for name in ('execution.completed', 'agent.completed')),
                           key=lambda entry: entry.get('sequence', 0))
        status = {
            'Task ID': (self.frozen.get('guided_task') or {}).get('task_id', session_id),
            'Research Mode': self.runtime.research_mode.value,
            'Current Stage': node.get('capability_id') if active else 'director' if planning else node.get('capability_id'),
            'Current Round': node.get('iteration') or 1,
            'Generated Candidates': sum(len(a['content']['factor_specifications']) for a in snapshot['artifacts']
                                        if a['type'] == 'StageHypothesis'),
            'Completed Experiments': sum(nodes[e['node_id']]['capability_id'] == 'stage.experiment' for e in completed),
            'Accepted Factors': sum(len(b['factors']) for b in batches if b['decision'] == 'ACCEPTED'),
            'Rejected Factors': sum(len(b['factors']) for b in batches if b['decision'] == 'REJECTED'),
            'Successful Diagnostics': sum(nodes[e['node_id']]['capability_id'] in OPTIONAL_DIAGNOSTICS for e in completed),
            'Recoverable Failures': failures.get('total', 0),
            'Recovered Failures': failures.get('recovered', 0),
            'Best Library Metrics': best['comparable']['experiment'] if best else
                                    self.results.initial['comparable'].get('control', {}) if self.results.initial else {},
            'Last Successful Operation': last_success.get('timestamp'),
            'Last Artifact Write': artifact_event.get('timestamp'),
            'Current Operation': active_payload.get('message') or ('Director API planning' if planning else
                                                                  (active or {}).get('status', 'dispatch')),
            'Stage Started At': started or (snapshot['latest_turn_started_at'] if planning else None), 'Research PID': os.getpid(),
            'Worker PID': active_payload.get('worker_pid') or self.worker_pids.get((active or {}).get('id')),
        }
        self.progress_snapshot = clock, status

    def write_progress(self, stop):
        while not stop.is_set():
            sent_at = monotonic()
            observed_at, snapshot = self.progress_snapshot
            status = redact({**snapshot, 'Elapsed Time': self.budget.elapsed(),
                             'Remaining Budget': round(self.budget.remaining(), 1),
                             'Snapshot Age': round(sent_at - observed_at, 1)})
            print('Research progress ' + json.dumps(status, ensure_ascii=False), flush=True)
            try:
                write_json(self.run / 'progress_status.json', status)
            except OSError as error:
                LOGGER.warning('Research progress file write failed: %s', type(error).__name__)
            stop.wait(max(0, PROGRESS_INTERVAL - (monotonic() - sent_at)))

    def recover_budget(self, session_id, snapshot, problem, *, actions=None):
        choices = recovery_actions(snapshot) if actions is None else actions
        for stage, refs, parameters in choices:
            if stage not in self.policy.allowed:
                continue
            if any(p['capability_id'] == stage and p['input_artifact_ids'] == refs for p in snapshot['proposals']):
                parameters = recover_reflection(snapshot, refs, parameters) if stage == 'stage.reflection' else None
                if parameters is None:
                    continue
            capability = self.runtime.registry.get(stage)
            try:
                return self.runtime.propose_recovery(session_id, ProposalDraft(
                    title=capability.stage['name'], research_question='依据当前已提交证据继续原研究问题。',
                    rationale=problem[:500], capability_id=stage, skill=capability.stage['skill'],
                    input_artifact_ids=refs, parameters=parameters,
                    success_criteria=['提交该阶段的核验产物'], failure_criteria=['阶段契约校验或执行失败'],
                ))
            except ResearchError:
                continue
        return None

    async def close_budget(self, session_id, status, reason):
        if self.budget.remaining() >= 35 and self.results.batches:
            self.runtime.budget_closing = True
            self.continue_session(session_id, f'{reason} 请只根据已提交的证据核验并提交最终结论。',
                                  new_request=True)
            end = monotonic() + min(60, self.budget.remaining())
            while monotonic() < end:
                snapshot = self.store.snapshot(session_id)
                if not snapshot['session'].get('active_turn'):
                    break
                self.display_events(session_id)
                self.progress(session_id, snapshot)
                await asyncio.sleep(0.25)
        return status, reason

    async def drive_budget(self, session_id, *, resume=False):
        cursor = None
        while not self.budget.expired():
            self.display_events(session_id)
            observed_cursor = self.cursors.get(session_id, 0)
            if cursor != observed_cursor:
                cursor = observed_cursor
                self.ingest(session_id)
                snapshot = self.store.snapshot(session_id)
            self.progress(session_id, snapshot)
            if snapshot['session'].get('active_turn') or any(e['status'] in ('queued', 'running')
                                                            for e in snapshot['executions']):
                await asyncio.sleep(min(0.25, self.budget.remaining()))
                continue
            if failed_permanently(snapshot.get('agent_error') or {}):
                err = snapshot['agent_error']
                return 'UNRECOVERABLE_FAILURE', f'{err["code"]} · {err["message"]}'
            if issue := original_causality_issue(snapshot['session']['brief']):
                with self.store.transaction(session_id) as records:
                    records.event('research.original_task_rejected', {'reason': issue})
                return 'CORRECT_REJECTION', issue
            if pending := next((p for p in snapshot['proposals'] if p['status'] == 'pending'), None):
                previous_success = next((e['finished_at'] for e in reversed(snapshot['executions'])
                                         if e['status'] == 'completed'), '')
                unsuccessful = sum(p['status'] in ('superseded', 'rejected') and p['created_at'] > previous_success
                                   for p in snapshot['proposals'])
                if unsuccessful >= 7:
                    return 'UNRECOVERABLE_FAILURE', '同一检查点的七次提案均未通过校验，无法推进研究。'
                available = self.budget.remaining()
                cost = operation_seconds(snapshot, pending['capability_id'])
                if available < cost:
                    note = f'剩余 {available:.0f} 秒，预计 {pending["capability_id"]} 及后续评分需 {cost:.0f} 秒。'
                    choices = affordable_diagnostics(snapshot, available - 35)
                    if self.recover_budget(session_id, snapshot, note, actions=choices):
                        self.runtime.reject(session_id, pending['id'], decision(pending, note))
                        continue
                    return await self.close_budget(
                        session_id, 'INSUFFICIENT_REMAINING_BUDGET', note + '没有能在剩余预算内完成的未尝试诊断。',
                    )
                self.review_pending(session_id, pending, snapshot)
                continue
            latest = snapshot['executions'][-1] if snapshot['executions'] else {}
            error = snapshot.get('agent_error') or latest.get('error') or {}
            code = error.get('code', 'NO_PROPOSAL')
            if failed_permanently(error):
                return 'UNRECOVERABLE_FAILURE', f'{code} · {error.get("message", "")}'
            execution_error = latest.get('error') or {}
            if (latest.get('status') in ('failed', 'canceled') and execution_error.get('retryable')
                    and execution_error.get('reason') != 'INVALID_STRUCTURED_OUTPUT'):
                offer = next(p for p in snapshot['proposals'] if p['id'] == latest['proposal_id'])
                already_retried = any(p.get('retry_of') == latest['id'] for p in snapshot['proposals'])
                if not (already_retried or offer.get('retry_of')) and (latest['status'] != 'canceled' or resume):
                    try:
                        self.runtime.retry(session_id, latest['id'])
                    except ResearchError as failure:
                        error = failure.detail()
                    else:
                        continue
            completed = [e for e in snapshot['executions'] if e['status'] == 'completed']
            checkpoint = completed[-1]['id'] if completed else 'initial'
            prefix = f'{checkpoint}:budget:'
            persisted = sum(row['id'].startswith(prefix) for row in snapshot['failure_recoveries'])
            failures = max(self.last_progress.get(checkpoint, 0), persisted) + 1
            self.last_progress[checkpoint] = failures
            problem = f'{code} · {error.get("message", "没有可执行提案。")}'
            if failures >= 2 and self.recover_budget(session_id, snapshot, problem):
                continue
            if failures >= 7:
                return 'UNRECOVERABLE_FAILURE', f'同一检查点经过六次恢复仍无法推进。{problem}'
            if self.budget.remaining() < 15:
                return 'INSUFFICIENT_REMAINING_BUDGET', '剩余时间不足以重新规划并执行。'
            directive = (
                '保留已提交证据。先查看具体回执或阶段契约。修正引用、参数或表达式，提交一个可运行操作。',
                '优先消费最新已验证产物：假设→准备→实验→评估→验证诊断→反思→迭代交接→下一轮假设。',
                '切换研究方向。选择未试过的诊断或使用同轮已验证证据生成结构不同的衍生因子。',
            )[(failures - 1) % 3]
            self.runtime.replan_after_failure(
                session_id, f'{checkpoint}:budget:{failures}',
                f'恢复尝试 {failures}，{problem[:750]}。{directive} 剩余 {self.budget.remaining():.0f} 秒。',
            )
        return 'BUDGET_EXHAUSTED', '已到研究预算截止时间。'

    async def drive(self, session_id, *, resume=False):
        if self.budget_driven:
            self.progress(session_id, self.store.snapshot(session_id))
            stop = Event()
            heartbeat = Thread(target=self.write_progress, args=(stop,), name='research-progress', daemon=True)
            heartbeat.start()
            try:
                return await self.drive_budget(session_id, resume=resume)
            finally:
                stop.set()
                heartbeat.join()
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
                evaluated = next((a for a in reversed(snapshot['artifacts'])
                                  if a['type'] == 'StageEvaluation' and a['quality'] == 'verified'), None)
                if evaluated and code in ('DIAGNOSTIC_PREFLIGHT_FAILED', 'CONCLUSION_VALIDATION_FAILED'):
                    stage = error.get('capability_id', 'research.conclusion')
                    if self.runtime.replan_after_failure(
                        session_id, f'{evaluated["id"]}:{stage}',
                        f'{stage} 未完成（{error.get("reason", code)}）：{error["message"]}。'
                        f'已验证评估 {evaluated["id"]} 仍可用。若可修正，请修正参数或提交符合证据契约的结论；'
                        '若诊断无法执行，请记录缺口，使用其他已验证证据决定反思或收尾。',
                    ):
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
                stage = offer['capability_id']
                iteration = offer['preflight'].get('iteration', 1)
                code = error.get('code', latest['status'])
                integrity_error = code in CORE_INTEGRITY_ERRORS or error.get('reason') in CORE_INTEGRITY_ERRORS
                if latest['status'] == 'failed' and stage in OPTIONAL_DIAGNOSTICS and not integrity_error:
                    lineage = offer['preflight'].get('stage_lineage', {})
                    evaluated = next((a for a in reversed(snapshot['artifacts'])
                                      if a['type'] == 'StageEvaluation' and a['quality'] == 'verified'
                                      and a['metadata'].get('stage_lineage', {}).get('experiment') == lineage.get('experiment')
                                      and lineage.get('experiment')), None)
                    if evaluated and self.runtime.replan_after_failure(
                        session_id, f'{evaluated["id"]}:{stage}',
                        f'{stage} 执行 {latest["id"]} 失败（{code}）：{error.get("message", "")}。'
                        f'已验证评估 {evaluated["id"]} 仍可用，请修正该诊断或记录缺口并继续使用已验证证据。',
                    ):
                        continue
                if code == 'INVALID_FACTOR_VALUES' and iteration == 1 and self.runtime.replan_after_failure(
                    session_id, 'first-hypothesis:numeric-revision',
                    f'候选数值无效：{error["message"]}。如能忠实实现原问题，请提交 stage.hypothesis，'
                    '用 revision_feedback 说明具体数值修正，之后重新准备。当前实验没有通过。',
                ):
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
                guided = self.frozen.get('guided_task') or {}
                self.runtime.create_session(CreateSession(
                    market=self.policy.settings.asset_type, hypothesis=hypothesis,
                    approval_mode='manual', request_id=UUID(session_id), research_preferences=self.policy.preferences(),
                    original_seed_task_id=guided.get('task_id') if self.budget_driven or guided.get('reference') else None,
                ))
                task_status, task_reason = await self.drive(session_id, resume=resume)
                completed[session_id] = {'status': task_status, 'reason': redact(task_reason)}
                write_json(self.run / 'manifest.json', self.manifest)
                if self.budget_driven:
                    status, reason = task_status, task_reason
                    break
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
            status, reason = ('UNRECOVERABLE_FAILURE' if self.budget_driven else 'ERROR'), f'{error.code} · {error}'
        except Exception as error:
            LOGGER.error('Headless runtime error type: %s', type(error).__name__)
            status, reason = ('UNRECOVERABLE_FAILURE' if self.budget_driven else 'ERROR'), redact(f'{type(error).__name__} · {error}')
        finally:
            try:
                if active_id and (self.budget_driven or status in ('CANCELLED', 'BUDGET_EXHAUSTED')) and any(
                    s['id'] == active_id for s in self.sessions()
                ):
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
