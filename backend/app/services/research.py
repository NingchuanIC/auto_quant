import asyncio
from uuid import UUID, uuid4
from langgraph.types import Command
from app.core.events import InMemoryEventBus
from app.orchestration.graph import build_graph
from app.modules.hypothesis import MockHypothesis
from app.modules.hypothesis.llm import LLMHypothesis
from app.llm.gateway import LLMGateway
from app.llm.providers.deepseek import DeepSeekProvider
from app.modules.preparation import RealPreparation
from app.integrations.qlib.preparation import QlibPreparationBackend
from app.integrations.qlib.experiment import QlibExperimentBackend
from app.modules.experiment import RealExperiment
from app.modules.evaluation import RealEvaluation
from app.integrations.qlib.evaluation import QlibEvaluationBackend
from app.modules.reflection.llm import LLMReflection
from app.llm.providers.deepseek import DeepSeekError

class ReflectionRouter:
    def __init__(self,events,keys): self.events,self.keys=events,keys
    async def execute(self,input_data,context):
        key=self.keys.get(context.run_id)
        if not key: raise DeepSeekError('缺少 DeepSeek API Key，无法生成研究分析')
        return await LLMReflection(LLMGateway(DeepSeekProvider(key),self.events)).execute(input_data,context)

class HypothesisRouter:
    def __init__(self, events, keys): self.events, self.keys = events, keys
    async def execute(self, input_data, context):
        key = self.keys.get(context.run_id)
        if not key: return await MockHypothesis().execute(input_data, context)
        return await LLMHypothesis(LLMGateway(DeepSeekProvider(key), self.events)).execute(input_data, context)

class ResearchService:
    def __init__(self, delay=0.12, real_preparation=False, real_experiment=False, real_evaluation=False, real_reflection=False):
        self.events = InMemoryEventBus()
        self.keys = {}
        self.experiment_backend = QlibExperimentBackend(self.events) if real_experiment else None
        self.graph = build_graph(self.events, delay=delay, hypothesis_module=HypothesisRouter(self.events, self.keys), preparation_module=RealPreparation(QlibPreparationBackend(self.events)) if real_preparation else None, experiment_module=RealExperiment(self.experiment_backend) if self.experiment_backend else None, evaluation_module=RealEvaluation(QlibEvaluationBackend(self.events)) if real_evaluation else None, reflection_module=ReflectionRouter(self.events,self.keys) if real_reflection else None)
        self.runs = {}
        self.tasks = set()
        self.locks = {}
    def require(self, run_id):
        try: UUID(run_id)
        except (ValueError, TypeError): raise ValueError("Invalid run ID")
        if run_id not in self.runs: raise KeyError("Run not found")
        return self.runs[run_id]
    def schedule(self, coro):
        task = asyncio.create_task(coro)
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)
    async def start(self, request, maximum_iterations, api_key=None, approval_mode="manual", preparation_settings=None):
        run_id = str(uuid4())
        state = {"run_id": run_id, "thread_id": run_id, "user_request": request, "current_stage": "created", "run_status": "CREATED", "iteration_number": 1, "maximum_iterations": maximum_iterations, "approval_mode": approval_mode, "pending_approval": False, "outcome": None, "error": None, "artifact_refs": [], "module_details": {}}
        self.runs[run_id] = state
        if preparation_settings is not None: state["preparation_settings"] = preparation_settings.model_dump(mode="json")
        if api_key: self.keys[run_id] = api_key
        self.locks[run_id] = asyncio.Lock()
        self.events.emit(run_id, "RUN_STARTED", "Research run started", payload={"hypothesis_mode": "DEEPSEEK" if api_key else "MOCK"})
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
            if self.runs[run_id].get("run_status") == "FAILED" or snapshot.values.get("run_status") in ("COMPLETED", "FAILED", "CANCELLED"):
                self.keys.pop(run_id, None)
    async def state(self, run_id):
        initial = self.require(run_id)
        if initial.get("run_status") == "FAILED": return initial
        snapshot = await self.graph.aget_state({"configurable": {"thread_id": run_id}})
        return snapshot.values or initial
    async def approve(self, run_id, decision, feedback=None):
        self.require(run_id)
        if decision not in ("ACCEPT", "REVISE", "REJECT"): raise ValueError("无效的审批决定")
        if decision == "REVISE" and not (feedback or "").strip(): raise ValueError("请输入改进意见")
        async with self.locks[run_id]:
            state = await self.state(run_id)
            if state.get("run_status") != "WAITING_FOR_APPROVAL" or self.runs[run_id].get("resuming"):
                raise RuntimeError("Run is not waiting for approval")
            self.runs[run_id]["resuming"] = True
            try:
                await self._invoke(run_id, Command(resume={"decision": decision, "feedback": feedback}))
            finally:
                self.runs[run_id]["resuming"] = False
            return await self.state(run_id)
    def stop_training(self, run_id):
        self.require(run_id)
        if not self.experiment_backend: raise RuntimeError("当前没有可停止的训练")
        self.experiment_backend.stop(run_id)
