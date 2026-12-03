import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID, uuid4
from langgraph.types import Command
from app.core.events import InMemoryEventBus, Event
from app.orchestration.graph import build_graph
from app.modules.hypothesis.router import HypothesisRouter
from app.modules.reflection.router import ReflectionRouter
from app.llm.config import ModelConfig, provider_name
from app.llm.providers.deepseek import ChatCompletionProvider, DeepSeekProvider
from app.modules.preparation import RealPreparation
from app.integrations.qlib.preparation import QlibPreparationBackend
from app.integrations.qlib.experiment import QlibExperimentBackend
from app.modules.experiment import RealExperiment
from app.modules.evaluation import RealEvaluation
from app.integrations.qlib.evaluation import QlibEvaluationBackend
from app.services.compute_queue import QueuedModule

class ResearchService:
    def __init__(self, delay=0.12, real_preparation=False, real_experiment=False, real_evaluation=False, real_reflection=False, history_dir=None, factor_library=None, compute_queue=None):
        self.events = InMemoryEventBus(limit=None)
        self.factor_library = factor_library
        self.keys = {}
        self.experiment_backend = QlibExperimentBackend(self.events) if real_experiment else None
        self.evaluation_backend = QlibEvaluationBackend(self.events) if real_evaluation else None
        self.compute_queue = compute_queue
        def queued(module): return QueuedModule(module, compute_queue) if compute_queue and module else module
        # Keys stay in memory; the stage routers receive only a provider factory.
        def provider_factory(key):
            return ChatCompletionProvider(key) if isinstance(key, ModelConfig) else DeepSeekProvider(key)
        self.graph = build_graph(
            self.events,
            delay=delay,
            hypothesis_module=HypothesisRouter(self.events, self.keys, provider_factory),
            preparation_module=queued(RealPreparation(QlibPreparationBackend(self.events))) if real_preparation else None,
            experiment_module=queued(RealExperiment(self.experiment_backend)) if self.experiment_backend else None,
            evaluation_module=queued(RealEvaluation(self.evaluation_backend)) if self.evaluation_backend else None,
            reflection_module=ReflectionRouter(self.events, self.keys, provider_factory) if real_reflection else None,
            save_snapshot=self.save_history,
        )
        self.runs = {}
        self.tasks = set()
        self.locks = {}
        self.auto_targets = {}
        self.auto_tasks = {}
        self.history_dir = Path(history_dir) if history_dir else None
        self.archived = {}
        if self.history_dir:
            self.history_dir.mkdir(parents=True, exist_ok=True)
            for path in self.history_dir.glob('*.json'):
                try:
                    record = json.loads(path.read_text(encoding='utf-8'))
                    state = record['state']
                    UUID(state['run_id'])
                    if path.stem != state['run_id']: continue
                    if state.get('run_status') not in ('COMPLETED', 'FAILED', 'CANCELLED'):
                        state.update(run_status='FAILED', pending_approval=False, error='服务重启，中断的研究无法继续。')
                    self.archived[state['run_id']] = record
                    for item in record.get('events', []):
                        event = Event.model_validate(item)
                        self.events.events[state['run_id']].append(event)
                        self.events.counters[state['run_id']] = max(self.events.counters[state['run_id']], event.sequence)
                except (ValueError, KeyError, OSError):
                    continue
    def save_history(self, state):
        if not self.history_dir: return
        run_id = state['run_id']
        record = {'created_at': state.get('created_at'), 'state': {k:v for k,v in state.items() if k != 'resuming'}, 'events': [e.model_dump(mode='json') for e in self.events.replay(run_id)]}
        path = self.history_dir / f'{run_id}.json'
        temp = path.with_suffix('.tmp')
        temp.write_text(json.dumps(record, ensure_ascii=False, default=str), encoding='utf-8')
        temp.replace(path)
    def history(self):
        records = list(self.archived.values())
        records += [{'created_at': state.get('created_at'), 'state': state} for state in self.runs.values()]
        return sorted([{'id': r['state']['run_id'], 'request': r['state']['user_request'], 'createdAt': r.get('created_at') or '', 'asset_type': r['state'].get('asset_type', 'stock')} for r in records], key=lambda item: item['createdAt'], reverse=True)
    def require(self, run_id):
        try: UUID(run_id)
        except (ValueError, TypeError): raise ValueError("Invalid run ID")
        if run_id in self.archived: return self.archived[run_id]['state']
        if run_id not in self.runs: raise KeyError("Run not found")
        return self.runs[run_id]
    def schedule(self, coro):
        task = asyncio.create_task(coro)
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)
        return task
    async def start(self, request, maximum_iterations, api_key=None, approval_mode="manual", preparation_settings=None, require_preparation_confirmation=False, experiment_settings_request="", asset_type='stock'):
        request = request.strip() or "研究10日价格动量作为预测因子的效果"
        run_id = str(uuid4())
        state = {"asset_type": asset_type, "run_id": run_id, "thread_id": run_id, "user_request": request, "current_stage": "created", "run_status": "CREATED", "iteration_number": 1, "maximum_iterations": maximum_iterations, "approval_mode": approval_mode, "pending_approval": False, "outcome": None, "error": None, "artifact_refs": [], "module_details": {}}
        if preparation_settings is not None:
            data = preparation_settings.model_dump(mode="json")
            if self.factor_library:
                data['baseline_factors'] = self.factor_library.resolve(asset_type, data['baseline_factor_ids'])
                data['baseline_factor_ids'] = [f['id'] for f in data['baseline_factors']]
            state["preparation_settings"] = data
        self.runs[run_id] = state
        state["require_preparation_confirmation"] = require_preparation_confirmation and approval_mode != 'auto'
        state["experiment_settings_request"] = experiment_settings_request.strip()
        state['created_at'] = datetime.now(timezone.utc).isoformat()
        if api_key: self.keys[run_id] = api_key
        self.locks[run_id] = asyncio.Lock()
        self.events.emit(run_id, "RUN_STARTED", "Research run started", payload={"hypothesis_mode": provider_name(api_key).upper() if api_key else "MOCK"})
        self.save_history(state)
        self.schedule(self._invoke(run_id, state))
        return state
    async def _invoke(self, run_id, value):
        try:
            await self.graph.ainvoke(value, config={"configurable": {"thread_id": run_id}, "recursion_limit": self.runs[run_id]["maximum_iterations"] * 25 + 10}, version="v2")
        except Exception as exc:
            self.runs[run_id] = {**self.runs[run_id], "run_status": "FAILED", "error": "工作流执行失败，请重试"}
            self.events.emit(run_id, "RUN_FAILED", "Workflow failed", severity="ERROR")
        finally:
            snapshot = await self.graph.aget_state({"configurable": {"thread_id": run_id}})
            self.save_history(self.runs[run_id] if self.runs[run_id].get('run_status') == 'FAILED' else (snapshot.values or self.runs[run_id]))
            if self.runs[run_id].get("run_status") == "FAILED" or snapshot.values.get("run_status") in ("COMPLETED", "FAILED", "CANCELLED"):
                self.keys.pop(run_id, None)
    async def state(self, run_id):
        def with_auto(value):
            target = self.auto_targets.get(run_id)
            return {**value, 'auto_completion_target': target} if target is not None else value
        initial = self.require(run_id)
        if run_id in self.archived: return initial
        if initial.get("run_status") == "FAILED": return with_auto(initial)
        snapshot = await self.graph.aget_state({"configurable": {"thread_id": run_id}})
        result = snapshot.values or initial
        self.save_history(result)
        if self.runs[run_id].get('resuming') and result.get('run_status') in ('WAITING_FOR_APPROVAL', 'WAITING_FOR_SETTINGS'):
            return with_auto({**result, 'run_status': 'RUNNING', 'pending_approval': False})
        position = self.compute_queue.position(run_id) if self.compute_queue else None
        return with_auto({**result, 'run_status': 'QUEUED', 'queue_position': position} if position else result)

    async def enable_auto_iterations(self, run_id, target_iteration=None):
        """Honor one explicit, bounded consent through existing approval/settings APIs."""
        self.require(run_id)
        if run_id in self.archived: raise RuntimeError('历史研究不能继续自动迭代')
        async with self.locks[run_id]:
            state = await self.state(run_id)
            if state.get('run_status') in ('COMPLETED', 'FAILED', 'CANCELLED'):
                raise RuntimeError('研究已结束，不能启用自动迭代')
            if state.get('approval_mode') == 'auto':
                return {'run_id': run_id, 'target_iteration': state['maximum_iterations'], 'status': 'ALREADY_AUTO'}
            current = state['iteration_number']
            target = target_iteration if target_iteration is not None else max(current, state.get('maximum_iterations', 1), 3)
            limit = 5 if self.compute_queue else 100
            if not isinstance(target, int) or isinstance(target, bool) or not current <= target <= limit:
                raise ValueError(f'自动迭代目标须在当前第 {current} 轮至第 {limit} 轮之间')
            prior = self.auto_targets.get(run_id)
            if prior is not None:
                if prior != target: raise RuntimeError(f'自动迭代已设为第 {prior} 轮；请先停止再更改')
                return {'run_id': run_id, 'target_iteration': prior, 'status': 'ALREADY_RUNNING'}
            self.auto_targets[run_id] = target
            task = self.schedule(self._drive_auto_iterations(run_id, target))
            self.auto_tasks[run_id] = task
            return {'run_id': run_id, 'target_iteration': target, 'status': 'STARTED'}

    async def _drive_auto_iterations(self, run_id, target):
        from app.modules.preparation.contracts import PreparationSettings
        try:
            while self.auto_targets.get(run_id) == target:
                state = await self.state(run_id)
                status = state.get('run_status')
                if status in ('COMPLETED', 'FAILED', 'CANCELLED'): break
                if state['iteration_number'] > target: break
                if status == 'WAITING_FOR_SETTINGS':
                    asset = state.get('asset_type', 'stock')
                    settings = PreparationSettings.model_validate({
                        'asset_type': asset, 'market': 'main_dev' if asset == 'future' else 'test250',
                        **(state.get('preparation_settings') or {})})
                    await self.configure_preparation(run_id, settings)
                elif status == 'WAITING_FOR_APPROVAL':
                    decision = 'FINISH' if state.get('approval_stage') == 'reflection' and state['iteration_number'] >= target else 'ACCEPT'
                    await self.approve(run_id, decision, wait=False)
                await asyncio.sleep(.2)
        except asyncio.CancelledError:
            raise
        except Exception:
            self.events.emit(run_id, 'AUTO_APPROVAL_FAILED', '自动确认未完成；请检查研究状态并手动处理', severity='ERROR')
        finally:
            if self.auto_tasks.get(run_id) is asyncio.current_task():
                self.auto_tasks.pop(run_id, None)
                if self.auto_targets.get(run_id) == target:
                    self.auto_targets.pop(run_id, None)

    def disable_auto_iterations(self, run_id):
        self.require(run_id)
        target = self.auto_targets.pop(run_id, None)
        task = self.auto_tasks.pop(run_id, None)
        if task and not task.done(): task.cancel()
        return target
    async def approve(self, run_id, decision, feedback=None, wait=True):
        self.require(run_id)
        if run_id in self.archived: raise RuntimeError('历史研究无法继续审批')
        if decision not in ("ACCEPT", "REVISE", "REJECT", "FINISH"): raise ValueError("无效的审批决定")
        if decision == "REVISE" and not (feedback or "").strip(): raise ValueError("请输入改进意见")
        async with self.locks[run_id]:
            state = await self.state(run_id)
            if state.get("run_status") != "WAITING_FOR_APPROVAL" or self.runs[run_id].get("resuming"):
                raise RuntimeError("Run is not waiting for approval")
            if decision == 'FINISH' and state.get('approval_stage') != 'reflection': raise ValueError('只能在研究反思后结束')
            self.runs[run_id]["resuming"] = True
            async def resume():
                try:
                    await self._invoke(run_id, Command(resume={"decision": decision, "feedback": feedback}))
                finally:
                    self.runs[run_id]["resuming"] = False
            if wait:
                await resume()
                return await self.state(run_id)
            self.schedule(resume())
            return {**state, 'run_status': 'RUNNING', 'pending_approval': False}
    async def configure_preparation(self, run_id, settings):
        self.require(run_id)
        if run_id in self.archived: raise RuntimeError('历史研究无法修改设置')
        async with self.locks[run_id]:
            state = await self.state(run_id)
            if settings.asset_type != state.get('asset_type', 'stock'): raise ValueError('不可更改研究类型')
            if state.get("run_status") != "WAITING_FOR_SETTINGS" or self.runs[run_id].get("resuming"):
                raise RuntimeError("当前不能修改实验设置")
            resolved = settings.model_dump(mode="json")
            if self.factor_library:
                previous = (state.get('preparation_settings') or {}).get('baseline_factors')
                resolved['baseline_factors'] = self.factor_library.resolve(settings.asset_type, settings.baseline_factor_ids, previous=previous)
                resolved['baseline_factor_ids'] = [f['id'] for f in resolved['baseline_factors']]
            self.runs[run_id]["resuming"] = True
            async def resume():
                try:
                    await self._invoke(run_id, Command(resume=resolved))
                finally:
                    self.runs[run_id]["resuming"] = False
            self.schedule(resume())
            return {**state, "run_status": "RUNNING", "preparation_settings": resolved}
    async def save_iteration_factor(self, run_id, iteration, factor_id):
        if not self.factor_library: raise RuntimeError('因子库不可用')
        initial = self.require(run_id)
        if run_id in self.archived or initial.get('run_status') == 'FAILED':
            state = initial
        else:
            snapshot = await self.graph.aget_state({'configurable': {'thread_id': run_id}})
            state = snapshot.values or initial
        if iteration == state.get('iteration_number'):
            details = state.get('module_details', {})
        else:
            entry = next ( (entry for entry in state.get('iteration_history', []) if entry.get('iteration_number') == iteration), None)
            if not entry: raise KeyError('迭代不存在')
            details = entry.get('module_details', {})
        if not details.get('evaluation') or not details.get('reflection'):
            raise RuntimeError('本轮尚未完成评估与反思')
        factors = details.get('hypothesis', {}).get('output', {}).get('factor_specifications', [])
        factor = next((f for f in factors if f.get('factor_id') == factor_id), None)
        if not factor or factor.get('implementation_type') != 'QLIB_EXPRESSION' or not factor.get('qlib_expression'):
            raise ValueError('未找到本轮可执行因子')
        from app.integrations.qlib.preparation import canonical
        asset_type = state.get('asset_type', 'stock')
        return self.factor_library.add(asset_type=asset_type, category='research', name=factor['factor_name'],
            expression=factor['qlib_expression'], required_fields=[canonical(f, asset_type) for f in factor['required_fields']], description=factor.get('description', ''),
            source=f'研究 {run_id} · 第 {iteration} 轮 · 因子 {factor_id}', research_key=f'{run_id}:{iteration}:{factor_id}', specification=factor)
    def stop_training(self, run_id):
        self.require(run_id)
        if self.compute_queue and self.compute_queue.cancel_waiting(run_id):
            self.disable_auto_iterations(run_id)
            return
        if self.evaluation_backend and self.evaluation_backend.stop(run_id):
            self.disable_auto_iterations(run_id)
            return
        if not self.experiment_backend: raise RuntimeError("当前没有可停止的训练")
        self.experiment_backend.stop(run_id)
        self.disable_auto_iterations(run_id)
