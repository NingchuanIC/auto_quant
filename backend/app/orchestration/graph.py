import asyncio
from uuid import uuid4
from langgraph.graph import StateGraph, START, END
from langgraph.types import interrupt
from langgraph.checkpoint.memory import InMemorySaver
from app.contracts.base import ExecutionContext
from app.modules.hypothesis import MockHypothesis
from app.modules.preparation import MockPreparation
from app.orchestration.state import ResearchState
from app.orchestration.stage_inputs import build_stage_input
from app.modules.preparation.settings import merge_experiment_settings
from app.modules.experiment import MockExperiment
from app.modules.evaluation import MockEvaluation
from app.modules.reflection import MockReflection
from app.llm.providers.deepseek import DeepSeekError
from app.integrations.qlib.experiment import ExperimentError, ExperimentCancelled
from app.integrations.qlib.evaluation import EvaluationError

STAGES = ["hypothesis", "preparation", "experiment", "evaluation", "reflection"]

def build_graph(events, modules=None, checkpointer=None, delay=0.12, hypothesis_module=None, preparation_module=None, experiment_module=None, evaluation_module=None, reflection_module=None, save_snapshot=None):
    modules = modules or dict(zip(STAGES, [MockHypothesis(), MockPreparation(), MockExperiment(), MockEvaluation(), MockReflection()]))
    if hypothesis_module is not None: modules["hypothesis"] = hypothesis_module
    if preparation_module is not None: modules["preparation"] = preparation_module
    if experiment_module is not None: modules["experiment"] = experiment_module
    if evaluation_module is not None: modules["evaluation"] = evaluation_module
    if reflection_module is not None: modules["reflection"] = reflection_module
    def node(stage):
        async def execute(state: ResearchState):
            run = state["run_id"]
            iteration = state["iteration_number"]
            correlation = str(uuid4())
            ctx = ExecutionContext(run_id=run, iteration_id=f"iteration-{iteration}", correlation_id=correlation)
            if stage == "hypothesis":
                events.emit(run, "ITERATION_STARTED", f"Iteration {iteration} started", stage=stage, payload={"iteration": iteration})
            inp = build_stage_input(stage, state, ctx)
            events.emit(run, "MODULE_STARTED", f"{stage.title()} started", module_name=stage, stage=stage, correlation_id=correlation, payload={"iteration": iteration})
            try:
                if delay: await asyncio.sleep(delay)
                output = await modules[stage].execute(inp, ctx)
                data = output.model_dump(mode="json")
                details = dict(state.get("module_details", {}))
                mode = data.get("source", "MOCK") if stage == "hypothesis" else ("REAL" if (stage == "preparation" and preparation_module is not None) or (stage == "experiment" and experiment_module is not None) or (stage == "evaluation" and evaluation_module is not None) or (stage == "reflection" and reflection_module is not None) else "MOCK")
                details[stage] = {"input": inp.model_dump(mode="json"), "output": data, "metadata": {"iteration": iteration, "correlation_id": correlation, "mode": mode}}
                events.emit(run, "MODULE_COMPLETED", f"{stage.title()} completed", module_name=stage, stage=stage, correlation_id=correlation, payload={"iteration": iteration, "mode": mode})
                update = {f"{stage}_result": data, "current_stage": stage, "module_details": details, "run_status": "RUNNING"}
                if stage == "hypothesis":
                    update["preparation_settings"] = merge_experiment_settings(
                        state.get("preparation_settings"), data.get("experiment_settings")
                    )
                if stage == "preparation" and output.status == "FAILED":
                    events.emit(run, "RUN_FAILED", "实验准备未完成", module_name=stage, stage=stage, severity="ERROR")
                    update.update(run_status="FAILED", error="实验准备未完成，请查看各项状态。")
                if stage == "experiment":
                    update["artifact_refs"] = [data[key] for key in ("experiment_ref", "recorder_ref", "model_artifact", "dataset_config_artifact", "prediction_artifact", "label_artifact")]
                if save_snapshot: save_snapshot({**state, **update})
                return update
            except ExperimentCancelled:
                events.emit(run, "RUN_CANCELLED", "训练已停止", module_name=stage, stage=stage)
                return {"current_stage": stage, "run_status": "CANCELLED", "error": None, "outcome": "CANCELLED"}
            except Exception as exc:
                events.emit(run, "MODULE_FAILED", f"{stage.title()} failed", module_name=stage, stage=stage, correlation_id=correlation, severity="ERROR")
                events.emit(run, "RUN_FAILED", "Run failed", stage=stage, severity="ERROR")
                return {"current_stage": stage, "run_status": "FAILED", "error": str(exc) if isinstance(exc, (DeepSeekError, ExperimentError, EvaluationError)) else "阶段执行失败，请重试"}
        return execute
    async def before_preparation(state):
        if state.get("require_preparation_confirmation") and (state['iteration_number'] == 1 or state.get('approval_mode') == 'manual'):
            events.emit(state["run_id"], "PREPARATION_SETTINGS_REQUIRED", "请选择实验设置", module_name="preparation", stage="preparation")
            return {"current_stage": "preparation", "run_status": "WAITING_FOR_SETTINGS"}
        return {}
    async def preparation_settings(state):
        if not state.get("require_preparation_confirmation") or (state['iteration_number'] > 1 and state.get('approval_mode') == 'auto'): return {}
        settings = interrupt({"stage": "preparation", "kind": "preparation_settings"})
        return {"preparation_settings": settings, "run_status": "RUNNING"}
    async def prepare_approval(state):
        stage = state["current_stage"]
        events.emit(state["run_id"], "APPROVAL_REQUIRED", "Human decision required", stage=stage, payload={"iteration": state["iteration_number"]})
        return {"approval_stage": stage, "run_status": "WAITING_FOR_APPROVAL", "pending_approval": True}
    async def approval(state):
        # This node has no side effects before interrupt; LangGraph reruns it on resume.
        response = interrupt({"stage": state["approval_stage"], "iteration": state["iteration_number"]})
        decision = response["decision"]
        events.emit(state["run_id"], "APPROVAL_RECEIVED", f"Human decision: {decision}", stage=state["approval_stage"], payload={"decision": decision})
        if decision == "REJECT":
            events.emit(state["run_id"], "RUN_FAILED", "Research rejected by reviewer", stage=state["approval_stage"], severity="ERROR")
            return {"pending_approval": False, "run_status": "FAILED", "outcome": "REJECT", "error": "研究已被人工拒绝"}
        if decision == "REVISE":
            return {**next_iteration(state, state.get('iteration_request') or state['user_request']), 'revision_feedback': response['feedback']}
        if state["approval_stage"] == STAGES[-1]:
            if decision == 'ACCEPT': return next_iteration(state, state['reflection_result']['proposed_next_hypothesis'], state['reflection_result'].get('proposed_next_experiment_settings', ''))
            events.emit(state["run_id"], "RUN_COMPLETED", "Run completed", payload={"outcome": "COMPLETED"})
            return {"pending_approval": False, "run_status": "COMPLETED", "outcome": "COMPLETED"}
        return {"pending_approval": False, "run_status": "RUNNING"}
    def next_iteration(state, request, settings_request=None):
        # Archive the entire round before clearing its transient state.
        entry = {
            'iteration_number': state['iteration_number'],
            'request': state.get('iteration_request') or state['user_request'],
            'experiment_settings_request': state.get('iteration_settings_request', state.get('experiment_settings_request', '')),
            'module_details': state.get('module_details', {}),
            'preparation_settings': state.get('preparation_settings'),
            'artifact_refs': state.get('artifact_refs', []),
            'run_status': state.get('run_status'),
        }
        return {
            'iteration_history': [*state.get('iteration_history', []), entry],
            'iteration_number': state['iteration_number'] + 1,
            'iteration_request': request,
            'iteration_settings_request': settings_request if settings_request is not None else state.get('iteration_settings_request', state.get('experiment_settings_request', '')),
            'current_stage': 'created', 'pending_approval': False, 'run_status': 'RUNNING',
            'module_details': {}, 'artifact_refs': [], 'revision_feedback': '',
            'hypothesis_result': None, 'preparation_result': None,
            'experiment_result': None, 'evaluation_result': None, 'reflection_result': None,
        }
    async def finish(state):
        if state.get('approval_mode') == 'auto' and state['iteration_number'] < state['maximum_iterations']:
            return next_iteration(state, state['reflection_result']['proposed_next_hypothesis'], state['reflection_result'].get('proposed_next_experiment_settings', ''))
        events.emit(state["run_id"], "RUN_COMPLETED", "Run completed", payload={"outcome": "COMPLETED"})
        return {"run_status": "COMPLETED", "outcome": "COMPLETED"}
    graph = StateGraph(ResearchState)
    for stage in STAGES:
        graph.add_node(stage, node(stage))
    graph.add_node("before_preparation", before_preparation)
    graph.add_node("preparation_settings", preparation_settings)
    graph.add_edge("before_preparation", "preparation_settings")
    graph.add_edge("preparation_settings", "preparation")
    graph.add_node("prepare_approval", prepare_approval)
    graph.add_node("approval", approval)
    graph.add_node("finish", finish)
    graph.add_edge(START, "hypothesis")
    for a, b in zip(STAGES, ["before_preparation"] + STAGES[2:] + ["finish"]):
        graph.add_conditional_edges(a, lambda state, target=b, stage=a: END if state.get("run_status") in ("FAILED", "CANCELLED") else ("prepare_approval" if state.get("approval_mode", "manual") == "manual" else target), [b, "prepare_approval", END])
    graph.add_edge("prepare_approval", "approval")
    def after_approval(state):
        if state["run_status"] != "RUNNING":
            return END
        if not state["module_details"]:
            return "hypothesis"
        if state["approval_stage"] == "hypothesis":
            return "before_preparation"
        return STAGES[STAGES.index(state["approval_stage"]) + 1]
    graph.add_conditional_edges("approval", after_approval, STAGES + ["before_preparation", END])
    graph.add_conditional_edges("finish", lambda state: 'hypothesis' if state.get('run_status') == 'RUNNING' else END, ['hypothesis', END])
    return graph.compile(checkpointer=checkpointer or InMemorySaver())
