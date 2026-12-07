import asyncio
import json
import sys
import re
from pathlib import Path
from app.integrations.qlib.labels import label_expression
from app.contracts.base import ArtifactReference
from app.contracts.research import ExperimentInput, ExperimentOutput
from app.integrations.qlib.expressions import UnsafeExpression, validate_expression
from app.integrations.qlib.factor_values import InvalidFactorValues
from app.services.worker_job import launch_worker

class ExperimentError(Exception): pass
class ExperimentCancelled(Exception): pass
class RollingSampleShortage(ExperimentError): pass

class QlibExperimentBackend:
    def __init__(self, events, *, capture_validation=False, ablation_factor_id=None, external_features=None):
        self.capture_validation = capture_validation
        self.ablation_factor_id = ablation_factor_id
        self.external_features = external_features
        self.events = events
        self.processes = {}
        self.cancelled = set()
    def stop(self, run_id):
        process = self.processes.get(run_id)
        if not process or process.returncode is not None: raise RuntimeError("当前没有可停止的训练")
        self.cancelled.add(run_id)
        try: process.kill()
        except ProcessLookupError: raise RuntimeError("训练已结束") from None
        self.events.emit(run_id, "TRAINING_STOP_REQUESTED", "已请求停止训练", module_name="experiment", stage="experiment")
    async def execute(self, inp: ExperimentInput, context) -> ExperimentOutput:
        if inp.preparation.status != "READY": raise ExperimentError("实验准备未完成，无法训练")
        if not inp.factor_specifications and not self.external_features: raise ExperimentError("没有新因子，无法建立实验组")
        try:
            for factor in inp.factor_specifications:
                if factor.implementation_type != "QLIB_EXPRESSION" or not factor.qlib_expression:
                    raise ExperimentError(f"因子 {factor.factor_name} 缺少受支持的 Qlib 表达式，无法安全训练")
                validate_expression(factor.qlib_expression, inp.preparation.settings.asset_type)
                prepared = next((f for f in inp.preparation.factors if f.category == "新因子" and f.name == factor.factor_name), None)
                actual = {f.lower() for f in re.findall(r"\$[A-Za-z_][A-Za-z0-9_]*", factor.qlib_expression)}
                if not prepared or prepared.status != "READY" or not actual.issubset(set(prepared.required_fields)):
                    raise ExperimentError(f"因子 {factor.factor_name} 的表达式字段未全部通过实验准备检查")
        except UnsafeExpression as exc: raise ExperimentError(str(exc)) from None
        payload = {**inp.model_dump(mode="json"), "capture_validation": self.capture_validation}
        if self.ablation_factor_id is not None:
            payload["ablation_factor_id"] = self.ablation_factor_id
        if self.external_features:
            payload["external_features"] = self.external_features
        result = await self._run_worker(payload, context, inp.run_id)
        groups = result["groups"]
        ref = lambda group, kind, artifact: ArtifactReference(uri=f"qlib://{group['experiment_id']}/{group['recorder_id']}/{artifact}", kind=kind, availability="existing")
        primary = groups[-1]
        metadata = {"model": inp.preparation.settings.model, "tracking_uri": result["tracking_uri"],
                    "segments": result["segments"], "settings": inp.preparation.settings.model_dump(mode="json"),
                    "trained": True, "label_expression": label_expression(inp.preparation.settings.label_horizon_days),
                    "sample_fingerprint": result["sample_fingerprint"]}
        if 'label_boundary_policy' in result:
            metadata['label_boundary_policy'] = result['label_boundary_policy']
        if 'candidate_relations' in result:
            metadata['candidate_relations'] = result['candidate_relations']
        return ExperimentOutput(experiment_ref=ref(primary,"experiment", ""), recorder_ref=ref(primary,"recorder", ""), model_artifact=ref(primary,"model","model.pkl"), dataset_config_artifact=ref(primary,"dataset_config","dataset_config.pkl"), prediction_artifact=ref(primary,"predictions","pred.pkl"), label_artifact=ref(primary,"labels","label.pkl"), training_metadata=metadata, execution_status="COMPLETED", group_results=groups)

    async def execute_official(self, plan, context):
        return await self._run_worker({"official_workflow": plan}, context, context.run_id)

    async def _run_worker(self, payload, context, worker_run_id):
        process = await launch_worker(sys.executable, "-X", "utf8", "-u", "-m", "app.integrations.qlib.train_worker", cwd=str(Path(__file__).resolve().parents[3]), stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
        self.processes[context.run_id] = process
        self.events.emit(context.run_id, "TRAINING_WORKER_STARTED", "Qlib 训练子进程已启动",
                         payload={"worker_pid": process.pid})
        try:
            process.stdin.write((json.dumps(payload) + "\n").encode("utf-8"))
            try: await process.stdin.drain()
            except (BrokenPipeError, ConnectionResetError):
                if context.run_id in self.cancelled: raise ExperimentCancelled("训练已停止") from None
                raise ExperimentError("训练进程启动失败") from None
            process.stdin.close()
            result, failure = None, None
            while line := await process.stdout.readline():
                text = line.decode("utf-8", errors="replace").strip()
                if not text: continue
                try: item = json.loads(text)
                except json.JSONDecodeError:
                    self.events.emit(context.run_id, "TRAINING_LOG", text[:500], module_name="experiment", stage="experiment")
                    continue
                kind = item.get("kind")
                if kind == "result": result = item
                elif kind in ("timing", "dataset_fingerprint", "control_reused"):
                    self.events.emit(context.run_id, "TRAINING_LOG", kind, module_name="experiment",
                                     stage="experiment", payload=item)
                elif kind == "fit_started":
                    self.events.emit(context.run_id, "MODEL_FIT_STARTED", "模型拟合开始", module_name="experiment",
                                     stage="experiment", payload={"group": item["group"], "worker_run_id": worker_run_id})
                elif kind == "error":
                    error_type = {'rolling_sample_shortage': RollingSampleShortage,
                                  'invalid_factor_values': InvalidFactorValues}.get(item.get('reason'), ExperimentError)
                    failure = error_type(item.get("message", "训练失败"))
                elif kind == "progress": self.events.emit(context.run_id, "TRAINING_PROGRESS", "训练中", module_name="experiment", stage="experiment", payload={k:item[k] for k in ("group", "current", "total", "metrics")})
                elif kind in ("log", "group"):
                    self.events.emit(context.run_id, "TRAINING_LOG", item.get("message", ""), module_name="experiment", stage="experiment", payload={"group":item.get("group")})
            code = await process.wait()
            if context.run_id in self.cancelled: raise ExperimentCancelled("训练已停止")
            if code or not result: raise failure or ExperimentError("训练进程异常退出")
            return result
        finally:
            if process.returncode is None:
                try: process.kill()
                except ProcessLookupError: pass
                await process.wait()
            self.processes.pop(context.run_id, None)
            self.cancelled.discard(context.run_id)
