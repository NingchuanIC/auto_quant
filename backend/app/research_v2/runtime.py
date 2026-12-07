"""Approval, scheduling and result commitment. The model has no execution entry point."""
import asyncio
import hashlib
import logging
import os
from importlib.metadata import version
from pathlib import Path
from uuid import uuid4

from anthropic import APIStatusError
from openai import APIStatusError as OpenAIStatusError
from pydantic import ValidationError

from app.contracts.base import ExecutionContext
from app.core.config import ARTIFACT_ROOT
from app.integrations.qlib.experiment import ExperimentCancelled
from app.llm.config import ModelKey, provider_name
from app.services.compute_queue import ComputeQueue

from .capabilities import Action, SKILLS, dataset
from .conclusion_inputs import freeze_conclusion_inputs
from .mode import ResearchMode
from .contracts import ProposalDraft, ResearchError
from .registered_stages import registered_stage_registry
from .stages.report.stage import aggregate_result
from .store import encode, now

logger = logging.getLogger(__name__)

STAGE_NAMES = {stage.capability_id: stage.stage['name'] for stage in registered_stage_registry().entries.values()}

CODE_FILES = (
    *sorted(Path(__file__).with_name('stages').rglob('*.py')),
    *sorted(Path(__file__).with_name('stages').rglob('stage.json')),
    Path(__file__), Path(__file__).with_name('capabilities.py'), Path(__file__).with_name('analysis_worker.py'),
    Path(__file__).with_name('registered_stages.py'), Path(__file__).with_name('report.py'),
    Path(__file__).with_name('measurement_statistics.py'), Path(__file__).with_name('iteration_summary.py'),
    *(Path(__file__).with_name(name) for name in ('walk_forward.py', 'rolling_training.py', 'basic_check.py')),
    Path(__file__).parents[1] / 'integrations' / 'qlib' / 'train_worker.py',
    Path(__file__).parents[1] / 'integrations' / 'qlib' / 'evaluation_worker.py',
    Path(__file__).parents[1] / 'integrations' / 'qlib' / 'preparation.py',
    Path(__file__).parents[1] / 'integrations' / 'qlib' / 'expressions.py',
    Path(__file__).parents[1] / 'integrations' / 'qlib' / 'labels.py',
    Path(__file__).parents[1] / 'integrations' / 'qlib' / 'daily_rank_ic.py',
    Path(__file__).parents[1] / 'modules' / 'reflection' / 'llm.py',
)
CODE_VERSION = hashlib.sha256(b''.join(path.read_bytes() for path in CODE_FILES)).hexdigest()

def identifier():
    return str(uuid4())


def checksum(value):
    return hashlib.sha256(encode(value).encode('utf-8')).hexdigest()


def file_record(path):
    path = path.resolve()
    relative = path.relative_to(ARTIFACT_ROOT.resolve()).as_posix()
    with path.open('rb') as stream:
        digest = hashlib.file_digest(stream, 'sha256').hexdigest()
    return {'path': relative, 'sha256': digest, 'size': path.stat().st_size}


def verify_files(artifacts):
    for artifact in artifacts:
        for stored in artifact['files']:
            try:
                current = file_record(ARTIFACT_ROOT / stored['path'])
            except (OSError, ValueError):
                current = None
            if current != stored:
                raise ResearchError('INCOMPATIBLE_ARTIFACT', f'产物 {artifact["id"]} 的文件缺失或已变化',
                                    reason='ARTIFACT_CHANGED')


class WorkerEvents:
    def __init__(self, store, session_id, execution_id, node_id):
        self.store, self.session_id = store, session_id
        self.execution_id, self.node_id = execution_id, node_id

    def emit(self, run_id, event_type, message, payload=None, **kwargs):
        payload = {'message': message[:600], 'source': event_type, **(payload or {})}
        with self.store.transaction(self.session_id) as records:
            execution = records.get('execution', self.execution_id)
            if execution['status'] != 'running':
                return
            if '_trace' in payload:
                trace = payload.pop('_trace')
                records.put('trace', {'id': identifier(), 'execution_id': self.execution_id, 'created_at': now(),
                                      'type': event_type, 'request_id': payload.get('request_id'), 'content': trace})
            if event_type.endswith('PROGRESS'):
                execution['progress'] = payload
                records.put('execution', execution, update=True)
            records.event('execution.progress' if event_type.endswith('PROGRESS') else 'execution.log',
                          payload, execution_id=self.execution_id, node_id=self.node_id)


class ResearchRuntime:
    def __init__(self, store, library, *, queue=None, registry=None, agent=None, server_key: ModelKey = '',
                 research_mode=ResearchMode.ADAPTIVE):
        from .agent import run_agent

        self.store, self.library = store, library
        self.queue = queue if queue is not None else ComputeQueue(int(os.environ.get('QUANT_COMPUTE_SLOTS', '1')))
        self.registry = registry if registry is not None else registered_stage_registry()
        self.agent = agent if agent is not None else run_agent
        self.provider_agent = run_agent
        self.jobs = {}
        self.turns = {}
        self.keys = {}
        self.closing = False
        self.server_key = server_key.strip() if isinstance(server_key, str) else server_key
        self.research_mode = research_mode
        self.budget_closing = False
        self._restore()

    @property
    def can_conclude(self):
        return self.research_mode != ResearchMode.BUDGET_DRIVEN or self.budget_closing

    def _restore(self):
        for session in self.store.sessions():
            if session.get('workflow_demo'):
                continue
            session_id = session['id']
            with self.store.transaction(session_id) as records:
                if session['active_turn']:
                    self._finish_turn(records, session['active_turn'],
                                      error=ResearchError('AGENT_INTERRUPTED', '服务重启中断了规划。请发送消息继续。', retryable=True))
                for item in records.items('execution'):
                    if item['status'] == 'running':
                        self._terminal(records, item, 'failed', error=ResearchError(
                            'EXECUTION_INTERRUPTED', '服务重启中断了执行。可创建新审批后重试。', retryable=True,
                        ))

    def resume(self):
        for session in self.store.sessions():
            if session.get('workflow_demo'):
                continue
            with self.store.transaction(session['id'], write=False) as records:
                queued = [run for run in records.items('execution') if run['status'] == 'queued']
            for run in queued:
                self._schedule(session['id'], run['id'])
            if self.server_key:
                self._maybe_observe(session['id'])

    async def close(self):
        self.closing = True
        tasks = [*self.turns.values(), *self.jobs.values()]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self.keys.clear()

    def remember_key(self, session_id, key: ModelKey, *, use_server_key=False):
        if key:
            self.keys[session_id] = key
        elif use_server_key:
            self.keys.pop(session_id, None)

    def require_model_key(self, key: ModelKey, session_id=None):
        if not (key or self.keys.get(session_id) or self.server_key) and self.agent is self.provider_agent:
            raise ResearchError('MISSING_MODEL_KEY', '请先配置 API Key，再开始研究。', 428, retryable=True)
        return key

    @staticmethod
    def _policy(body):
        limit = body.maximum_iterations
        if os.environ.get('QUANT_TRIAL_MODE') == '1' and body.approval_mode == 'auto':
            if limit is None:
                limit = 5
            elif limit > 5:
                raise ResearchError('RESOURCE_LIMIT', '试用版自动审批最多进行 5 轮迭代')
        return {'approval_mode': body.approval_mode, 'maximum_iterations': limit}

    def set_policy(self, session_id, body):
        policy = self._policy(body)
        with self.store.transaction(session_id) as records:
            session = self._active(records)
            previous = {key: session.get(key) for key in policy}
            if previous != policy:
                records.update_session(initial_policy=session.get('initial_policy', previous), **policy)
                records.event('session.updated', {**policy, 'previous_policy': previous})
            return records.session()

    def create_session(self, body):
        key = self.require_model_key(body.model_key())
        policy = self._policy(body)
        if body.hypothesis is None:
            session = self.store.create(body.title, body.market, research_preferences=body.research_preferences, **policy)
            self.remember_key(session['id'], key)
            return session
        session_id = str(body.request_id) if body.request_id else identifier()
        with self.store.transaction(session_id) as records:
            try:
                existing = records.session()
            except ResearchError as error:
                if error.code != 'NOT_FOUND':
                    raise
            else:
                original_policy = existing.get('initial_policy') or {key: existing.get(key) for key in policy}
                seed_specs = records.items('seed_specification')
                if (existing['brief'] != body.hypothesis or existing['market'] != body.market
                        or (seed_specs and seed_specs[0]['task_id'] != body.original_seed_task_id)
                        or existing.get('research_preferences', '') != body.research_preferences or original_policy != policy):
                    raise ResearchError('DUPLICATE_REQUEST', '同一请求 ID 对应不同的研究内容或审批设置', 409)
                return existing
            records.create_session(None, body.market, body.hypothesis, research_preferences=body.research_preferences,
                                   research_mode=self.research_mode.value, **policy)
            if body.original_seed_task_id:
                specification = {'id': session_id, 'task_id': body.original_seed_task_id,
                                 'original_request': body.hypothesis}
                records.put('seed_specification', specification)
                records.event('research.seed_specification_frozen', specification)
            turn = self._start_turn(records, identifier(), body.hypothesis, 'user')
            session = records.session()
        self.remember_key(session_id, key)
        self._launch_turn(session_id, turn)
        return session

    def _validate(self, records, draft, frozen=None, *, proposal_id=''):
        capability = self.registry.get(draft.capability_id)
        session = records.session()
        if session['status'] == 'stopped':
            self._active(records)
        if session['market'] not in capability.compatible_markets:
            raise ResearchError('UNSUPPORTED_CAPABILITY', '当前市场不支持此能力')
        if draft.skill not in SKILLS:
            raise ResearchError('UNKNOWN_SKILL', '请指定已注册的研究 Skill')
        if len(set(draft.input_artifact_ids)) != len(draft.input_artifact_ids):
            raise ResearchError('INCOMPATIBLE_ARTIFACT', '输入产物不能重复')
        artifacts = [records.get('artifact', key) for key in draft.input_artifact_ids]
        for key in draft.evidence_refs:
            records.get('evidence', key)
        parent_ids = list(dict.fromkeys([*draft.parent_node_ids, *(a['node_id'] for a in artifacts)]))
        parents = [records.get('node', key) for key in parent_ids]
        if any(parent['status'] in ('queued', 'running') for parent in parents):
            raise ResearchError('INCOMPATIBLE_ARTIFACT', '依赖节点尚未完成')
        if draft.capability_id.startswith('stage.') and any(parent['status'] != 'completed' for parent in parents):
            raise ResearchError('INCOMPATIBLE_ARTIFACT', '前置阶段未成功完成，须先修订或重试。')
        if any(parent.get('branch_ended') for parent in parents):
            raise ResearchError('BRANCH_ENDED', '所选分支已终止')
        if any(a['market'] != session['market'] or a['quality'] != 'verified' for a in artifacts):
            raise ResearchError('INCOMPATIBLE_ARTIFACT', '产物市场或质量状态不兼容')
        action = Action(session, artifacts, parents, self.library, frozen, proposal_id=proposal_id,
                        research_question=draft.research_question)
        try:
            params = capability.input_schema.model_validate(draft.parameters)
            params = capability.prepare_parameters(action, params) if capability.prepare_parameters else params
            capability.preconditions(action, params)
            if capability.approval_check:
                capability.approval_check(action, params, records)
        except ValidationError as exc:
            issues = ['.'.join(map(str, detail['loc'])) + ' ' + detail['msg'] for detail in exc.errors()]
            raise ResearchError('INVALID_PARAMETERS', '；'.join(issues)[:1200]) from None
        except ValueError as exc:
            raise ResearchError('INVALID_PARAMETERS', str(exc)) from None
        return capability, params, action

    def preview(self, session_id, draft):
        with self.store.transaction(session_id, write=False) as records:
            return self._proposal(records, draft)

    def propose_recovery(self, session_id, draft):
        with self.store.transaction(session_id) as records:
            self._active(records)
            proposal = self._proposal(records, draft)
            records.put('proposal', proposal)
            records.event('proposal.created', proposal, proposal_id=proposal['id'])
        return proposal

    def _proposal(self, records, draft, previous=None, *, authorized_closeout=False):
        key = previous['id'] if previous else identifier()
        draft = draft.model_copy(update={
            field: [records.reference_id(kind, ref, field) for ref in getattr(draft, field)]
            for field, kind in (('input_artifact_ids', 'artifact'), ('evidence_refs', 'evidence'),
                                ('parent_node_ids', 'node'))
        })
        capability, params, action = self._validate(records, draft, proposal_id=key)
        # A policy change governs new proposals. Already issued proposals keep their approval scope.
        maximum = action.session.get('maximum_iterations')
        if (previous is None and not authorized_closeout and action.session.get('approval_mode') == 'auto' and maximum is not None
                and action.metadata.get('iteration', 1) > maximum):
            raise ResearchError('MAX_ITERATIONS_REACHED', f'已达到本会话的 {maximum} 轮迭代上限')
        versions = {a['id']: a['version'] for a in action.artifacts}
        material = {**draft.model_dump(mode='json'),
                    'parameters': params.model_dump(mode='json', exclude_unset=capability.module_input is not None),
                    'input_versions': versions, 'capability_version': capability.version,
                    'preflight': action.metadata,
                    'parent_node_ids': [parent['id'] for parent in action.parents],
                    'expected_outputs': [capability.artifact_type],
                    'resources': capability.describe()['resources']}
        if capability.module_input is not None:
            source_evidence = [key for item in action.artifacts for key in item.get('evidence_ids', [])]
            material['evidence_refs'] = list(dict.fromkeys([*draft.evidence_refs, *source_evidence]))[:20]
        version = previous['version'] + 1 if previous else 1
        digest = checksum({'session_id': records.session_id, 'id': key, 'version': version, **material})
        return {**material, 'id': key, 'session_id': records.session_id, 'digest': digest, 'version': version,
                'created_at': previous['created_at'] if previous else now(), 'status': 'pending'}

    def _proposal_draft(self, proposal, **changes):
        return ProposalDraft.model_validate({**{field: proposal[field] for field in ProposalDraft.model_fields if field in proposal}, **changes})

    def _active(self, records):
        session = records.session()
        if session['status'] == 'stopped':
            raise ResearchError('RESEARCH_STOPPED', session['stop_reason'], 409)
        if session['status'] != 'active':
            raise ResearchError('SESSION_ARCHIVED', '请先恢复此研究', 409)
        return session

    def _decision_proposal(self, records, proposal_id, body, *, allow_approved_after_stop=False):
        proposal = records.get('proposal', proposal_id)
        if not (allow_approved_after_stop and proposal['status'] == 'approved' and records.session()['status'] == 'stopped'):
            self._active(records)
        if proposal['version'] != body.version or proposal['digest'] != body.digest:
            raise ResearchError('STALE_PROPOSAL', '提案已改变，请重新查看', 409)
        return proposal

    @staticmethod
    def _pending(proposal):
        if proposal['status'] != 'pending':
            raise ResearchError('PROPOSAL_RESOLVED', '此提案已处理', 409)

    def edit(self, session_id, proposal_id, body):
        with self.store.transaction(session_id) as records:
            previous = self._decision_proposal(records, proposal_id, body)
            self._pending(previous)
            draft = self._proposal_draft(previous, parameters=body.parameters)
            updated = self._proposal(records, draft, previous)
            records.put('proposal', updated, update=True)
            records.event('proposal.updated', {'previous': previous, 'proposal': updated, 'feedback': body.feedback},
                          proposal_id=proposal_id)
            return updated

    def _record_approval(self, records, proposal, decision, feedback, source='manual'):
        audit = {'id': f'{proposal["id"]}:{proposal["version"]}', 'proposal_id': proposal['id'],
                 'session_id': records.session_id, 'version': proposal['version'], 'digest': proposal['digest'],
                 'input_versions': proposal['input_versions'], 'decision': decision,
                 'feedback': feedback, 'source': source, 'created_at': now()}
        records.put('approval', audit)
        records.event('proposal.' + decision, audit, proposal_id=proposal['id'])

    def reject(self, session_id, proposal_id, body):
        with self.store.transaction(session_id) as records:
            proposal = self._decision_proposal(records, proposal_id, body)
            if proposal['status'] != 'rejected':
                self._pending(proposal)
                proposal['status'] = 'rejected'
                records.put('proposal', proposal, update=True)
                self._record_approval(records, proposal, 'rejected', body.feedback)
                if body.feedback:
                    self._observe(records, f'提案 {proposal_id} 被用户拒绝。请读取审批反馈再决定下一步。')
        self.remember_key(session_id, body.model_key(), use_server_key=body.use_server_key)
        self._maybe_observe(session_id)
        return proposal

    def _approve_pending(self, records, proposal, key, *, source, feedback='', use_server_key=False):
        self._pending(proposal)
        capability, _, action = self._validate(records, self._proposal_draft(proposal), proposal['preflight'],
                                               proposal_id=proposal['id'])
        session_id = records.session_id
        is_bundle = capability.capability_id == 'stage.report' and 'sections' in action.metadata.get('stage_input', {})
        cached_key = '' if use_server_key else self.keys.get(session_id)
        if capability.requires_model and not is_bundle and not (key or cached_key or self.server_key):
            raise ResearchError('MISSING_MODEL_KEY', '此研究阶段需要已配置的 API Key。', 428, retryable=True)
        if (capability.version != proposal['capability_version'] or action.metadata != proposal['preflight']
                or {a['id']: a['version'] for a in action.artifacts} != proposal['input_versions']):
            raise ResearchError('STALE_PROPOSAL', '能力、行情或输入版本已变化，请编辑提案并重新审批', 409)
        holdout = action.metadata.get('holdout')
        data_end = action.metadata.get('window', {}).get('end') or proposal['parameters'].get('window', {}).get('end')
        if holdout:
            if action.session.get('latest_research_date', '') >= holdout['start']:
                raise ResearchError('DATA_LEAKAGE_RISK', '保留测试集与已批准的研究窗口重叠')
            if action.session.get('holdout') and action.session['holdout'] != holdout:
                raise ResearchError('DATA_LEAKAGE_RISK', '当前会话的保留测试集已冻结')
            records.update_session(holdout_start=holdout['start'], holdout=holdout)
            data_end = (action.metadata['research_end'] if 'research_end' in action.metadata
                        else proposal['parameters']['settings']['valid_end'])
        if data_end and data_end > action.session.get('latest_research_date', ''):
            records.update_session(latest_research_date=data_end)
        timestamp = now()
        if action.session.get('conclusion'):
            records.update_session(conclusion=None)
            records.event('research.reopened', {'previous_turn_id': action.session['conclusion']['turn_id']},
                          proposal_id=proposal['id'])
        execution = {'id': identifier(), 'node_id': identifier(), 'proposal_id': proposal['id'],
                     'status': 'queued', 'progress': None, 'error': None, 'created_at': timestamp}
        node = {'id': execution['node_id'], 'session_id': session_id, 'capability_id': proposal['capability_id'],
                'execution_id': execution['id'], 'proposal_id': proposal['id'], 'status': 'queued',
                'title': proposal['title'], 'input_artifact_ids': proposal['input_artifact_ids'],
                'parent_node_ids': proposal['parent_node_ids'], 'output_artifact_ids': [],
                'iteration': action.metadata.get('iteration'), 'created_at': timestamp, 'updated_at': timestamp}
        proposal.update(status='approved', execution_id=execution['id'])
        records.put('execution', execution)
        records.put('node', node)
        records.put('proposal', proposal, update=True)
        self._record_approval(records, proposal, 'approved', feedback, source)
        records.event('node.created', node, node_id=node['id'], proposal_id=proposal['id'])
        return execution

    def approve(self, session_id, proposal_id, body):
        key = body.model_key()
        with self.store.transaction(session_id) as records:
            proposal = self._decision_proposal(records, proposal_id, body, allow_approved_after_stop=True)
            if proposal['status'] == 'approved':
                execution = records.get('execution', proposal['execution_id'])
            else:
                execution = self._approve_pending(records, proposal, key, source='manual', feedback=body.feedback,
                                                  use_server_key=body.use_server_key)
        self.remember_key(session_id, key, use_server_key=body.use_server_key)
        if execution['status'] == 'queued':
            self._schedule(session_id, execution['id'])
        return execution

    @staticmethod
    def _auto_review_reason(records, proposal, turn):
        if proposal.get('confirmation_reason'):
            return proposal['confirmation_reason']
        if any(run['status'] in ('queued', 'running') for run in records.items('execution')):
            return '当前已有阶段正在执行。请在对话中确认是否需要并行操作。'
        if turn['source'] == 'event' and any(previous['status'] == 'approved' and previous['capability_id'] == proposal['capability_id']
               and previous['preflight'].get('iteration') == proposal['preflight'].get('iteration')
               and previous['input_versions'] == proposal['input_versions']
               and previous['parameters'] == proposal['parameters']
               for previous in records.items('proposal')):
            return '同一输入和设置已执行过此操作，请核对是否确需重复。'
        return None

    def _schedule(self, session_id, execution_id):
        if self.closing or execution_id in self.jobs:
            return
        key = self.keys.get(session_id) or self.server_key
        task = asyncio.create_task(self._execute(session_id, execution_id, key), name=f'research:{session_id}')
        self.jobs[execution_id] = task
        task.add_done_callback(lambda done: self._done(self.jobs, execution_id, done))

    @staticmethod
    def _done(tasks, key, task):
        tasks.pop(key, None)
        if not task.cancelled() and task.exception():
            logger.error('Research task %s failed', key, exc_info=task.exception())

    def _terminal(self, records, execution, status, *, artifact=None, evidence=None, error=None, observe=True):
        if execution['status'] not in ('queued', 'running'):
            return
        node = records.get('node', execution['node_id'])
        if artifact:
            if artifact['type'] == 'StageHypothesis' and status == 'completed':
                from .seed_lineage import record_hypothesis_lineage

                record_hypothesis_lineage(records, artifact)
            test_window = None
            if artifact['type'] == 'StageEvaluation':
                settings = artifact['metadata']['stage_input']['experiment']['training_metadata']['settings']
                test_window = {'start': settings['test_start'], 'end': settings['test_end']}
            if test_window and status == 'completed':
                prior = records.overlapping_tests(test_window)
                exposure = {'window': test_window, 'prior_artifact_ids': prior,
                            'status': 'overlapping_window' if prior else 'first_observation'}
                artifact['metadata']['test_exposure'] = exposure
                if evidence:
                    evidence['observations']['test_exposure'] = exposure
                records.update_session(holdout_used=True)
            records.put('artifact', artifact)
            node['output_artifact_ids'] = [artifact['id']]
            if evidence:
                records.put('evidence', evidence)
            if artifact['type'] == 'BranchRecord':
                parent = records.get('node', artifact['content']['parent_node_id'])
                records.put('node', {**parent, 'branch_ended': True, 'branch_record_id': artifact['id']}, update=True)
            records.event('artifact.committed', {'id': artifact['id'], 'type': artifact['type']},
                          node_id=node['id'], execution_id=execution['id'])
        execution.update(status=status, error=error.detail() if error else None, finished_at=now())
        node.update(status=status, updated_at=now())
        stage = STAGE_NAMES.get(node['capability_id'])
        if stage and status == 'failed' and error:
            execution['stage_notice'] = True
            self._message(records, {'id': execution['id']}, 'assistant', f'{stage}无法继续。{error}')
        records.put('execution', execution, update=True)
        records.put('node', node, update=True)
        records.event(f'execution.{status}', execution, node_id=node['id'], execution_id=execution['id'])
        records.update_session(summary={
            'version': 1, 'based_on_sequence': records.cursor(),
            'recent_nodes': [{key: item[key] for key in ('id', 'status', 'capability_id', 'output_artifact_ids')}
                             for item in records.recent('node', 10)],
            'evidence_ids': [item['id'] for item in records.recent('evidence', 10)],
            'last_execution': {'id': execution['id'], 'status': status, 'error': execution['error']},
        })
        # A failed or canceled stage leaves its evidence visible but never triggers a successor.
        if not observe or (status != 'completed' and node['capability_id'].startswith('stage.')):
            return
        output = f' 产物 {artifact["id"]}（{artifact["type"]}）。' if artifact else ''
        if artifact and node['capability_id'] == 'stage.walk_forward':
            output += f' {artifact["content"]["summary"]} 请将本检测报告和来源回测纳入同轮聚合报告。'
        reason = f' 失败原因：{error}。' if status == 'failed' and error else ''
        self._observe(records, f'{node["capability_id"]} 执行 {execution["id"]} 状态为 {status}。{output}{reason} 请根据实际结果决定下一步。')

    async def _execute(self, session_id, execution_id, model_key=None):
        async def operation():
            with self.store.transaction(session_id) as records:
                execution = records.get('execution', execution_id)
                if execution['status'] != 'queued':
                    return
                proposal = records.get('proposal', execution['proposal_id'])
                node = records.get('node', execution['node_id'])
                execution.update(status='running', started_at=now())
                records.put('execution', execution, update=True)
                records.put('node', {**node, 'status': 'running', 'updated_at': now()}, update=True)
                records.event('execution.started', execution, execution_id=execution_id, node_id=node['id'])
            with self.store.transaction(session_id, write=False) as records:
                capability, params, action = self._validate(records, self._proposal_draft(proposal), proposal['preflight'],
                                                            proposal_id=proposal['id'])
            if (capability.version != proposal['capability_version']
                    or action.metadata != proposal['preflight']
                    or {a['id']: a['version'] for a in action.artifacts} != proposal['input_versions']):
                raise ResearchError('STALE_PROPOSAL', '审批后的输入已变化，请重新审批')
            worker_id = proposal['id'] if capability.module_input else execution_id
            action.context = ExecutionContext(run_id=worker_id, iteration_id=f'iteration-{action.metadata.get("iteration", 1)}',
                                              correlation_id=proposal['id'])
            action.events = WorkerEvents(self.store, session_id, execution_id, node['id'])
            action.model_key = model_key if model_key is not None else self.keys.get(session_id) or self.server_key
            async with asyncio.timeout(capability.timeout_seconds):
                check_files = any(artifact['files'] for artifact in action.artifacts)
                if check_files:
                    await asyncio.to_thread(verify_files, action.artifacts)
                result = await capability.executor(action, params)
                output = capability.output_schema.model_validate(result.content.model_dump())
                capability.output_validator(output)
                files = await asyncio.to_thread(lambda: [file_record(path) for path in result.files]) if result.files else []
                if check_files:
                    await asyncio.to_thread(verify_files, action.artifacts)
            if capability.capability_id in ('factor.validate', 'model.train', 'portfolio.backtest', 'signal.regime_analysis'):
                for key in ('dataset', 'portfolio_dataset'):
                    meta = action.metadata.get(key)
                    if not meta:
                        continue
                    observed, _ = await asyncio.to_thread(dataset, meta['market'], meta['pool'], meta['fields'])
                    if meta != observed:
                        raise ResearchError('INCOMPATIBLE_DATASET', '执行期间行情发生变化，结果未提交')
            artifact, evidence = self._result_records(action.session, node, proposal, capability, action.metadata,
                                                      output, result, files)
            closeout = (self.can_conclude and not result.error
                        and capability.capability_id == 'stage.walk_forward' and output.status == 'stopped')
            with self.store.transaction(session_id) as records:
                execution = records.get('execution', execution_id)
                if execution['status'] != 'running':
                    return
                if result.error is None and capability.iteration_update is not None:
                    records.update_iteration_summary(action.metadata['iteration'], capability.iteration_update(output))
                self._terminal(records, execution, 'failed' if result.error else 'completed',
                               artifact=artifact, evidence=evidence, error=result.error, observe=not closeout)
                if closeout:
                    self._finish_walk_forward(records, artifact)

        with self.store.transaction(session_id, write=False) as records:
            run = records.get('execution', execution_id)
            proposal = records.get('proposal', run['proposal_id'])
        error, status = None, 'failed'
        try:
            if self.registry.get(proposal['capability_id']).worker:
                await self.queue.execute(execution_id, operation)
            else:
                await operation()
        except (asyncio.CancelledError, ExperimentCancelled):
            error, status = ResearchError('CANCELED', '研究执行已取消', retryable=True), 'canceled'
        except TimeoutError:
            error = ResearchError('EXECUTION_TIMEOUT', '超过此能力允许的执行时间', retryable=True)
        except (ValidationError, ValueError, OSError) as exc:
            error = ResearchError('OUTPUT_VALIDATION_FAILED', str(exc)[:700])
        except ResearchError as exc:
            error = exc
        except Exception as exc:
            logger.exception('Research execution %s failed', execution_id)
            error = ResearchError('EXECUTION_FAILED', str(exc)[:700], retryable=True)
        if error:
            with self.store.transaction(session_id) as records:
                self._terminal(records, records.get('execution', execution_id), status, error=error)
        self._maybe_observe(session_id)

    @staticmethod
    def _result_records(session, node, proposal, capability, metadata, output, result, files):
        artifact_id = identifier()
        quality = 'failed' if result.error else 'verified'
        evidence = ({'id': identifier(), 'artifact_id': artifact_id, 'node_id': node['id'],
                     'kind': capability.artifact_type, 'quality': quality, 'observations': result.evidence}
                    if result.evidence is not None else None)
        artifact = {'id': artifact_id, 'version': 1, 'schema_version': capability.version, 'type': capability.artifact_type,
                    'market': session['market'], 'session_id': session['id'], 'node_id': node['id'],
                    'execution_id': node['execution_id'], 'input_artifact_ids': proposal['input_artifact_ids'],
                    'created_at': now(), 'quality': quality, 'metadata': metadata,
                    'provenance': {'capability_version': capability.version, 'research_code_sha256': CODE_VERSION,
                                   'qlib_version': version('pyqlib') if capability.worker else None},
                    'content': output.model_dump(mode='json'), 'files': files,
                    'evidence_ids': [evidence['id']] if evidence else []}
        if capability.module_input:
            artifact['node_stage'] = capability.capability_id.removeprefix('stage.')
        return artifact, evidence

    def _finish_walk_forward(self, records, artifact):
        # The approved check authorizes this deterministic closeout. Commit both reports and the stop together.
        capability = self.registry.get('stage.report')
        evaluation_id = artifact['metadata']['stage_input']['evaluation_id']
        reason = artifact['content']['summary']
        draft = ProposalDraft(
            capability_id=capability.capability_id, skill=capability.stage['skill'], title='过拟合检测聚合报告',
            research_question='汇总触发回测和滚动过拟合证据。', rationale=reason,
            input_artifact_ids=[evaluation_id, artifact['id']], parameters={},
            success_criteria=['保留已批准且同轮同假设的回测与独立检测报告。'],
            failure_criteria=['输入来源或轮次不一致。'],
        )
        proposal = self._proposal(records, draft, authorized_closeout=True)
        records.put('proposal', proposal)
        records.event('proposal.created', proposal, proposal_id=proposal['id'])
        execution = self._approve_pending(records, proposal, '', source='walk_forward_closeout')
        node = records.get('node', execution['node_id'])
        metadata = proposal['preflight']
        result = aggregate_result(metadata['stage_input'])
        output = capability.output_schema.model_validate(result.content.model_dump())
        capability.output_validator(output)
        bundle, evidence = self._result_records(records.session(), node, proposal, capability, metadata, output, result, [])
        records.update_session(status='stopped', stop_reason=reason, stop_report_id=bundle['id'])
        if turn_id := records.session()['active_turn']:
            self._finish_turn(records, turn_id, content=reason)
            if task := self.turns.get(turn_id):
                task.cancel()
        for pending in records.items('proposal'):
            if pending['status'] == 'pending':
                records.put('proposal', {**pending, 'status': 'superseded'}, update=True)
                records.event('proposal.superseded', proposal_id=pending['id'])
        for other in records.items('execution'):
            if other['id'] != execution['id'] and other['status'] in ('queued', 'running'):
                self._terminal(records, other, 'canceled', error=ResearchError('RESEARCH_STOPPED', reason), observe=False)
                if task := self.jobs.get(other['id']):
                    task.cancel()
        self._terminal(records, execution, 'completed', artifact=bundle, evidence=evidence, observe=False)
        records.event('session.updated', {'status': 'stopped', 'stop_reason': reason, 'stop_report_id': bundle['id']})

    def cancel(self, session_id, execution_id):
        with self.store.transaction(session_id) as records:
            self._active(records)
            execution = records.get('execution', execution_id)
            active = execution['status'] in ('queued', 'running')
            if active:
                self._terminal(records, execution, 'canceled', error=ResearchError('CANCELED', '用户取消了执行', retryable=True))
        if active and execution_id in self.jobs:
            self.jobs[execution_id].cancel()
        self._maybe_observe(session_id)
        return execution

    def retry(self, session_id, execution_id):
        with self.store.transaction(session_id) as records:
            self._active(records)
            execution = records.get('execution', execution_id)
            if execution.get('retry_proposal_id'):
                return records.get('proposal', execution['retry_proposal_id'])
            if execution['status'] not in ('failed', 'canceled'):
                raise ResearchError('INVALID_RETRY', '只有失败或取消的操作可以重试', 409)
            error = execution.get('error') or {}
            if execution['status'] == 'failed' and (error.get('code') == 'HYPOTHESIS_BLOCKED' or not error.get('retryable')):
                raise ResearchError('REVISION_REQUIRED', '本次需要修改方案。请在失败步骤中点击「起草修订方案」。', 409)
            previous = records.get('proposal', execution['proposal_id'])
            proposal = self._proposal(records, self._proposal_draft(previous))
            proposal['retry_of'] = execution_id
            records.put('proposal', proposal)
            records.put('execution', {**execution, 'retry_proposal_id': proposal['id']}, update=True)
            records.event('proposal.created', proposal, proposal_id=proposal['id'])
            return proposal

    def delete_session(self, session_id):
        with self.store.transaction(session_id) as records:
            if records.was_deleted():
                return
            session = records.session()
            if session.get('workflow_demo') and not session['workflow_demo'].get('example_id'):
                raise ResearchError('DEMO_ACTION_ONLY', '关联演示会随其来源研究一同删除。', 409)
            if session['active_turn']:
                raise ResearchError('SESSION_BUSY', '研究助手正在思考。请在对话中点击「停止规划」，或等回复完成后再删除。', 409, retryable=True)
            unfinished = records.conn.execute(
                """SELECT 1 FROM records WHERE session_id=? AND kind='execution'
                   AND json_extract(body,'$.status') IN ('queued','running') LIMIT 1""", (session_id,),
            ).fetchone()
            if unfinished and not session.get('workflow_demo'):
                raise ResearchError('SESSION_BUSY', '研究还有排队或执行中的任务。请等任务结束，或取消执行后再删除。', 409, retryable=True)
            # A canceled task can still be unwinding after its durable status has changed.
            draining = any(not task.done() and task.get_name() == f'research:{session_id}'
                           for task in (*self.turns.values(), *self.jobs.values()))
            if draining:
                raise ResearchError('SESSION_BUSY', '任务正在收尾，请稍候再删除。', 409, retryable=True)
            demo_ids = records.conn.execute(
                """SELECT session_id FROM records WHERE kind='session'
                   AND json_extract(body,'$.workflow_demo.source_id')=?""", (session_id,),
            ).fetchall()
            ids = [(session_id,), *demo_ids]
            records.conn.executemany('DELETE FROM events WHERE session_id=?', ids)
            records.conn.executemany('DELETE FROM records WHERE session_id=?', ids)
            records.conn.execute('INSERT INTO deleted_sessions (id) VALUES (?)', (session_id,))
        self.keys.pop(session_id, None)

    def archive(self, session_id, archived):
        with self.store.transaction(session_id) as records:
            session = records.session()
            if session['status'] == 'stopped':
                self._active(records)
            if archived and (session['active_turn'] or any(
                run['status'] in ('queued', 'running') for run in records.items('execution')
            )):
                raise ResearchError('SESSION_BUSY', '请等待当前决策和执行结束，或取消后再归档', 409)
            records.update_session(status='archived' if archived else 'active')
            records.event('session.updated', {'status': 'archived' if archived else 'active'})
        if archived:
            self.keys.pop(session_id, None)
        return self.store.snapshot(session_id)['session']

    def send(self, session_id, body):
        with self.store.transaction(session_id) as records:
            session = self._active(records)
            if records.conn.execute("SELECT 1 FROM records WHERE session_id=? AND kind='turn' AND id=?",
                                    (session_id, body.request_id)).fetchone():
                turn = records.get('turn', body.request_id)
                if turn['source'] != 'user' or turn['message'] != body.message:
                    raise ResearchError('DUPLICATE_REQUEST', '同一请求 ID 对应不同消息', 409)
                return turn
            if session['active_turn']:
                raise ResearchError('AGENT_BUSY', '当前决策仍在进行，可先停止决策', 409)
            if not body.message.strip():
                raise ResearchError('INVALID_MESSAGE', '请输入研究目标或问题')
            key = self.require_model_key(body.model_key())
            for proposal in records.items('proposal'):
                if proposal['status'] == 'pending':
                    records.put('proposal', {**proposal, 'status': 'superseded'}, update=True)
                    records.event('proposal.superseded', proposal_id=proposal['id'])
            if session['brief'] is None:
                records.update_session(brief=body.message)
            turn = self._start_turn(records, body.request_id, body.message, 'user')
        self.remember_key(session_id, key, use_server_key=body.use_server_key)
        self._launch_turn(session_id, turn)
        return turn

    def revise_conclusion(self, session_id, body):
        from .conclusion_checkpoint import previous_reader_checkpoint

        turn_id = str(body.request_id)
        with self.store.transaction(session_id) as records:
            session = self._active(records)
            exists = records.conn.execute("SELECT 1 FROM records WHERE session_id=? AND kind='turn' AND id=?",
                                          (session_id, turn_id)).fetchone()
            if exists:
                previous = records.get('turn', turn_id)
                if previous['source'] != 'conclusion_revision' or previous['base_turn_id'] != body.base_turn_id:
                    raise ResearchError('DUPLICATE_REQUEST', '同一请求 ID 已用于其他决策', 409)
                return {k: v for k, v in previous.items() if k not in ('frozen', 'reader_checkpoint')}
            if (session.get('conclusion') or {}).get('turn_id') != body.base_turn_id:
                raise ResearchError('STALE_CONCLUSION', '当前结论版本已改变或尚未形成', 409)
            if (session['active_turn'] or any(p['status'] == 'pending' for p in records.items('proposal'))
                    or any(e['status'] in ('queued', 'running') for e in records.items('execution'))
                    or any(not o['consumed'] for o in records.items('observation'))):
                raise ResearchError('RESEARCH_BUSY', '请等待当前决策、审批、执行及观察处理完成', 409)
            key = self.require_model_key(body.model_key(), None if body.use_server_key else session_id)
            frozen = freeze_conclusion_inputs(records)
            evidence_sha256 = checksum(frozen)
            checkpoint = previous_reader_checkpoint(records, body.base_turn_id, evidence_sha256)
            turn = self._start_turn(records, turn_id, '', 'conclusion_revision')
            turn.update(base_turn_id=body.base_turn_id, frozen=frozen, evidence_sha256=evidence_sha256)
            if checkpoint:
                turn['reader_checkpoint'] = checkpoint
                records.event('conclusion.reader_resumed', {'turn_id': turn_id, **{
                    k: v for k, v in checkpoint.items() if k not in ('submission', 'author_receipt')}})
            records.put('turn', turn, update=True)
            records.event('conclusion.revision_requested', {'turn_id': turn_id, 'base_turn_id': body.base_turn_id,
                          'evidence_sha256': turn['evidence_sha256'], 'evidence_ids': [e['id'] for e in frozen['evidence']]})
        self.remember_key(session_id, key, use_server_key=body.use_server_key)
        self._launch_turn(session_id, turn)
        return {k: v for k, v in turn.items() if k not in ('frozen', 'reader_checkpoint')}

    def freeze_first_closeout(self, session_id, turn_id, plan):
        with self.store.transaction(session_id) as records:
            if records.session()['active_turn'] != turn_id:
                raise ResearchError('STALE_TURN', '研究决策已改变', 409)
            facts = freeze_conclusion_inputs(records)
            checkpoint = {'evidence_sha256': checksum(facts), 'plan': plan}
            records.put('turn', {**records.get('turn', turn_id), 'closeout_checkpoint': checkpoint}, update=True)
            records.event('conclusion.review_started', {'turn_id': turn_id, 'evidence_sha256': checkpoint['evidence_sha256']})
        return facts

    def _start_observation_turn(self, records, observations, previous=None):
        user_closeout = previous and previous['source'] in ('user', 'closeout_retry')
        message = previous['message'] if user_closeout else '\n'.join(item['message'] for item in observations)
        retry_of = previous['id'] if previous else None
        source = 'closeout_retry' if user_closeout else 'event'
        turn = self._start_turn(records, identifier(), message, source, retry_of=retry_of)
        if previous:
            checkpoint = previous.get('closeout_checkpoint')
            if not checkpoint:
                # Older studies did not persist a closing request. A provider receipt establishes that
                # the closing pipeline was entered. Only reuse it if no subsequent research was committed.
                marker = records.conn.execute("""
                    SELECT MIN(seq) FROM events WHERE session_id=? AND type='agent.activity'
                    AND json_extract(payload,'$.turn_id')=? AND json_extract(payload,'$.name')='conclusion_model_response'
                    AND json_extract(payload,'$.response_id') IS NOT NULL
                """, (records.session_id, retry_of)).fetchone()[0]
                if marker is not None and not records.conn.execute("""
                    SELECT 1 FROM events WHERE session_id=? AND seq>? AND type IN
                    ('artifact.committed','research.reopened','research.concluded','proposal.approved') LIMIT 1
                """, (records.session_id, marker)).fetchone():
                    checkpoint = {'evidence_sha256': checksum(freeze_conclusion_inputs(records)), 'plan': None}
            if checkpoint:
                if checkpoint['evidence_sha256'] != checksum(freeze_conclusion_inputs(records)):
                    raise ResearchError('STALE_CONCLUSION', '收尾断点的证据已改变', 409)
                turn['closeout_checkpoint'] = checkpoint
                if user_closeout:
                    turn['user_request_turn_id'] = previous.get('user_request_turn_id', retry_of)
                records.put('turn', turn, update=True)
            records.event('agent.checkpoint_resumed', {'turn_id': turn['id'], 'retry_of': retry_of,
                          'observation_ids': [item['id'] for item in observations],
                          'phase': 'conclusion' if 'closeout_checkpoint' in turn else 'planning'})
        for item in observations:
            records.put('observation', {**item, 'consumed': True, 'turn_id': turn['id']}, update=True)
        return turn

    def retry_planning(self, session_id, turn_id, supplied_key: ModelKey = '', *, use_server_key=False):
        with self.store.transaction(session_id) as records:
            session = self._active(records)
            previous = records.get('turn', turn_id)
            successor = records.conn.execute(
                "SELECT id FROM records WHERE session_id=? AND kind='turn' AND json_extract(body,'$.retry_of')=?",
                (session_id, turn_id),
            ).fetchone()
            if successor:
                return records.get('turn', successor[0])
            if (records.recent('turn', 1)[0]['id'] != turn_id or not records.planning_checkpoint_error(previous)
                    or session['active_turn'] or any(p['status'] == 'pending' for p in records.items('proposal'))
                    or any(e['status'] in ('running', 'queued') for e in records.items('execution'))):
                raise ResearchError('NO_PLANNING_CHECKPOINT', '此决策没有可恢复的规划断点', 409)
            batch = [item for item in records.items('observation') if item.get('turn_id') == turn_id]
            if previous['source'] in ('user', 'closeout_retry') and previous.get('closeout_checkpoint'):
                original = previous.get('user_request_turn_id', turn_id)
                user_message = records.conn.execute("""
                    SELECT 1 FROM records WHERE session_id=? AND kind='message' AND json_extract(body,'$.role')='user'
                    AND json_extract(body,'$.turn_id')=? AND json_extract(body,'$.content')=?
                """, (session_id, original, previous['message'])).fetchone()
                if not user_message or batch or any(not item['consumed'] for item in records.items('observation')):
                    raise ResearchError('NO_PLANNING_CHECKPOINT', '无法核对原用户请求的收尾断点', 409)
            elif not batch or '\n'.join(item['message'] for item in batch) != previous['message']:
                raise ResearchError('NO_PLANNING_CHECKPOINT', '无法核对原决策的触发事件', 409)
            key = self.require_model_key(supplied_key, None if use_server_key else session_id)
            turn = self._start_observation_turn(records, batch, previous)
        self.remember_key(session_id, key, use_server_key=use_server_key)
        self._launch_turn(session_id, turn)
        return turn

    def _start_turn(self, records, turn_id, message, source, *, retry_of=None):
        turn = {'id': turn_id, 'message': message, 'source': source, 'status': 'running', 'created_at': now()}
        if retry_of:
            turn['retry_of'] = retry_of
        records.put('turn', turn)
        records.update_session(active_turn=turn_id)
        if source == 'user':
            self._message(records, turn, 'user', message)
        records.event('agent.started', {'turn_id': turn_id, 'source': source})
        return turn

    def _message(self, records, turn, role, content):
        message = {'id': identifier(), 'turn_id': turn['id'], 'role': role, 'content': content, 'created_at': now()}
        records.put('message', message)
        records.event('agent.message', message)

    def _observe(self, records, message):
        records.put('observation', {'id': identifier(), 'message': message, 'consumed': False})

    def replan_after_failure(self, session_id, failure_key, message):
        with self.store.transaction(session_id) as records:
            session = records.session()
            if (session['active_turn'] or session.get('conclusion') or session['status'] != 'active'
                    or any(p['status'] == 'pending' for p in records.items('proposal'))
                    or any(e['status'] in ('queued', 'running') for e in records.items('execution'))
                    or any(entry['id'] == failure_key for entry in records.items('failure_recovery'))):
                return False
            receipt = {'id': failure_key, 'message': message}
            records.put('failure_recovery', receipt)
            records.event('research.recovery_requested', receipt)
            self._observe(records, message)
        self._maybe_observe(session_id)
        return True

    def _maybe_observe(self, session_id):
        if self.closing or not (self.keys.get(session_id) or self.server_key or self.agent is not self.provider_agent):
            return
        with self.store.transaction(session_id) as records:
            session = records.session()
            if session['active_turn'] or session['status'] != 'active' or any(
                proposal['status'] == 'pending' for proposal in records.items('proposal')
            ):
                return
            if session.get('approval_mode') == 'auto' and any(
                run['status'] in ('queued', 'running') for run in records.items('execution')
            ):
                return
            observations = [item for item in records.items('observation') if not item['consumed']][:10]
            if not observations:
                return
            latest = records.recent('turn', 1)
            previous = latest[0] if latest and records.planning_checkpoint_error(latest[0]) else None
            if previous and (any(item.get('turn_id') != previous['id'] for item in observations)
                             or '\n'.join(item['message'] for item in observations) != previous['message']):
                previous = None
            if previous:
                reason = (previous.get('error') or {}).get('reason') or ''
                if reason.startswith('HTTP_4') and reason not in ('HTTP_408', 'HTTP_409', 'HTTP_425', 'HTTP_429'):
                    return  # An explicit retry can supply corrected credentials or follow a provider-side change.
            # A stale frozen closeout cannot be resumed. Leave its observation for inspection or a new decision.
            if previous and previous.get('closeout_checkpoint') and (
                    previous['closeout_checkpoint']['evidence_sha256'] != checksum(freeze_conclusion_inputs(records))):
                return
            turn = self._start_observation_turn(records, observations, previous)
        self._launch_turn(session_id, turn)

    def _launch_turn(self, session_id, turn):
        key = self.keys.get(session_id) or self.server_key
        task = asyncio.create_task(self._run_turn(session_id, turn, key), name=f'research:{session_id}')
        self.turns[turn['id']] = task
        task.add_done_callback(lambda done: self._done(self.turns, turn['id'], done))

    @staticmethod
    def validate_conclusion(records, decision):
        validated, _ = ResearchRuntime.validate_conclusion_measurements(records, decision)
        return validated

    @staticmethod
    def validate_conclusion_measurements(records, decision):
        from .conclusion_evidence import audit_measurement_basis

        if (any(p['status'] == 'pending' for p in records.items('proposal'))
                or any(e['status'] in ('queued', 'running') for e in records.items('execution'))
                or any(not o['consumed'] for o in records.items('observation'))):
            raise ResearchError('RESEARCH_BUSY', '还有待处理的审批、执行或观察', 409)
        refs = [records.reference_id('evidence', ref, 'evidence_refs') for ref in decision.evidence_refs]
        if any(records.get('evidence', ref)['quality'] != 'verified' for ref in refs):
            raise ResearchError('UNVERIFIED_EVIDENCE', '研究结论只能引用已核实的证据')
        measurement_check = audit_measurement_basis(records, decision.outcome, refs, decision.measurement_basis)
        return decision.model_copy(update={'evidence_refs': list(dict.fromkeys(refs))}), measurement_check

    async def _run_turn(self, session_id, turn, key):
        execution = None
        revision = turn['source'] == 'conclusion_revision'
        closing = turn.get('closeout_checkpoint')
        try:
            # Closing a study can require multiple sequential model calls for independent review.
            async with asyncio.timeout(240):
                if revision or closing:
                    from .conclusion_review import review_frozen_conclusion

                    reply = await review_frozen_conclusion(self, session_id, turn, key)
                    if closing:
                        reply.plan = closing.get('plan')
                else:
                    reply = await self.agent(self, session_id, turn, key)
            with self.store.transaction(session_id) as records:
                session = records.session()
                if session['active_turn'] != turn['id']:
                    return
                if revision:
                    if not reply.conclusion or reply.proposal or reply.plan:
                        raise ResearchError('INVALID_CONCLUSION_REVISION', '复核只接受基于冻结证据的结论')
                    if (session.get('conclusion') or {}).get('turn_id') != turn['base_turn_id']:
                        raise ResearchError('STALE_CONCLUSION', '复核期间原结论已改变，请重新发起复核', 409)
                message = reply.content
                if reply.proposal:
                    proposal = self._proposal(records, reply.proposal)
                    auto = session.get('approval_mode') == 'auto'
                    reason = self._auto_review_reason(records, proposal, turn) if auto else None
                    if reason:
                        proposal['review_reason'] = reason
                    records.put('proposal', proposal)
                    records.event('proposal.created', proposal, proposal_id=proposal['id'])
                    if auto and not reason:
                        try:
                            execution = self._approve_pending(records, proposal, key, source='auto')
                        except ResearchError as exc:
                            reason = str(exc)
                            proposal['review_reason'] = reason
                            records.put('proposal', proposal, update=True)
                            records.event('proposal.review_requested', {'reason': reason}, proposal_id=proposal['id'])
                    if execution:
                        message = f'已按自动审批设置通过「{proposal["title"]}」。\n\n{proposal["rationale"]}'
                    elif reason:
                        message = f'「{proposal["title"]}」需要你确认。{reason}\n\n可在对话里回复。'
                if reply.plan:
                    records.update_session(plan=reply.plan)
                    records.event('session.updated', {'plan': reply.plan})
                if reply.conclusion:
                    if not self.can_conclude:
                        raise ResearchError('BUDGET_RESEARCH_CONTINUES', '预算仍可用于下一项研究操作。')
                    decision = self.validate_conclusion(records, reply.conclusion)
                    audit = reply.conclusion_audit or {}
                    from .criterion_publication import validate_criterion_publication

                    facts = freeze_conclusion_inputs(records)
                    facts_sha256 = checksum(facts)
                    if ((revision and facts_sha256 != turn['evidence_sha256'])
                            or (closing and facts_sha256 != closing['evidence_sha256'])
                            or audit.get('evidence_sha256') != facts_sha256
                            or audit.get('submission_sha256') != checksum(decision.model_dump(mode='json'))):
                        raise ResearchError('CONCLUSION_AUDIT_MISMATCH', '已核验的证据或结论与待提交记录不一致', 409)
                    validate_criterion_publication(records, turn['id'], facts, decision, audit)
                    concluded = {**decision.model_dump(), 'turn_id': turn['id'], 'created_at': now(),
                                 'version': len(records.conclusion_versions()) + 1, 'validation': audit}
                    if revision:
                        frozen_refs = {e['id'] for e in turn['frozen']['evidence']}
                        if not set(decision.evidence_refs).issubset(frozen_refs):
                            raise ResearchError('UNFROZEN_EVIDENCE', '复核只能引用此次冻结的证据')
                        concluded.update(supersedes_turn_id=turn['base_turn_id'], evidence_sha256=turn['evidence_sha256'])
                    message = decision.answer
                    records.update_session(conclusion=concluded)
                    records.event('research.concluded', concluded)
                self._finish_turn(records, turn['id'], content=message)
        except asyncio.CancelledError:
            return
        except Exception as exc:
            if isinstance(exc, ResearchError):
                error = exc
            elif isinstance(exc, (APIStatusError, OpenAIStatusError)):
                status = exc.status_code
                diagnostic = {'name': 'model_provider_error', 'http_status': status}
                request_id = getattr(exc, 'request_id', None)
                if (isinstance(request_id, str) and 0 < len(request_id) <= 128 and request_id.isascii()
                        and all(c.isalnum() or c in '-_.' for c in request_id)):
                    diagnostic['request_id'] = request_id
                self.activity(session_id, turn['id'], diagnostic)
                error = ResearchError('MODEL_PROVIDER_HTTP_ERROR', f'{provider_name(key)} 返回 HTTP {status}',
                                      retryable=True, reason=f'HTTP_{status}')
            elif isinstance(exc, TimeoutError):
                error = ResearchError('AGENT_TIMEOUT', '本轮规划超时。可缩小请求范围后重试。', retryable=True)
            else:
                error = ResearchError('MODEL_TOOL_CALL_FAILURE', f'{provider_name(key)} 决策失败。请检查 API Key、网络和模型工具调用。', retryable=True)
            if not isinstance(exc, ResearchError):
                logger.warning('Agent failure type for %s: %s', turn['id'], type(exc).__name__)
            with self.store.transaction(session_id) as records:
                self._finish_turn(records, turn['id'], error=error)
            return
        if execution:
            self._schedule(session_id, execution['id'])
        elif not revision:
            self._maybe_observe(session_id)

    def _finish_turn(self, records, turn_id, *, content=None, error=None):
        if records.session()['active_turn'] != turn_id:
            return
        turn = records.get('turn', turn_id)
        turn.update(status='failed' if error else 'completed', error=error.detail() if error else None, finished_at=now())
        records.put('turn', turn, update=True)
        records.update_session(active_turn=None)
        if error and turn['source'] == 'event' and error.code != 'PLANNING_PREFLIGHT_FAILED':
            for item in records.items('observation'):
                if item.get('turn_id') == turn_id:
                    records.put('observation', {**item, 'consumed': False}, update=True)
        if content:
            self._message(records, turn, 'assistant', content)
        records.event('agent.failed' if error else 'agent.completed', {'turn_id': turn_id, 'error': turn['error']})

    def cancel_turn(self, session_id, turn_id):
        with self.store.transaction(session_id) as records:
            self._active(records)
            turn = records.get('turn', turn_id)
            if records.session()['active_turn'] == turn_id:
                self._finish_turn(records, turn_id, error=ResearchError('CANCELED', '用户停止了当前决策', retryable=True))
        if turn_id in self.turns:
            self.turns[turn_id].cancel()

    def activity(self, session_id, turn_id, payload):
        with self.store.transaction(session_id) as records:
            if records.session()['active_turn'] == turn_id:
                if '_trace' in payload:
                    payload = dict(payload)
                    trace = payload.pop('_trace')
                    records.put('trace', {'id': identifier(), 'turn_id': turn_id, 'created_at': now(),
                                          'type': payload['name'], 'request_id': payload.get('request_id'),
                                          'content': trace})
                records.event('agent.activity', {'turn_id': turn_id, **payload})
