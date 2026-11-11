import asyncio
import json
import os
import ipaddress
import httpx
from contextvars import ContextVar
from pathlib import Path
from typing import Literal
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse, JSONResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, SecretStr
from app.services.research import ResearchService
from app.services.factor_library import FactorLibrary
from app.contracts.research import PreparationSettings
from app.integrations.qlib.preparation import DATA_ROOT
from app.integrations.qlib.feature_catalog import list_available_features

TRIAL_MODE = os.environ.get('QUANT_TRIAL_MODE') == '1'
app = FastAPI(title="Quant Research Agent", version="0.1.0", docs_url=None if TRIAL_MODE else '/docs', redoc_url=None if TRIAL_MODE else '/redoc', openapi_url=None if TRIAL_MODE else '/openapi.json')
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"], allow_methods=["GET", "POST", "DELETE"], allow_headers=["*"])
factor_library = FactorLibrary()
service = ResearchService(real_preparation=True, real_experiment=True, real_evaluation=True, real_reflection=True, history_dir=DATA_ROOT.parent / 'cache' / 'research', factor_library=factor_library)

if TRIAL_MODE:
    from app.services.trial_auth import TrialAuth
    from app.services.compute_queue import ComputeQueue
    trial_root = DATA_ROOT.parent / 'cache' / 'trial'
    trial_auth = TrialAuth(trial_root / 'users.json')
    compute_queue = ComputeQueue()
    trial_services = {}
    current_service = ContextVar('trial_service')
    current_library = ContextVar('trial_library')
    instance_lock = None

    @app.on_event('startup')
    async def lock_trial_instance():
        global instance_lock
        if os.name != 'nt': raise RuntimeError('试用版仅支持 Windows 本机运行')
        import msvcrt
        trial_root.mkdir(parents=True, exist_ok=True)
        instance_lock = open(trial_root / 'server.lock', 'a+b')
        instance_lock.seek(0)
        try: msvcrt.locking(instance_lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            instance_lock.close()
            instance_lock = None
            raise RuntimeError('已有试用服务运行，不能启动第二个计算队列') from None

    @app.on_event('shutdown')
    async def unlock_trial_instance():
        global instance_lock
        if instance_lock:
            instance_lock.close()
            instance_lock = None

    class ContextProxy:
        def __init__(self, context): self.context = context
        def __getattr__(self, name): return getattr(self.context.get(), name)

    def get_trial_service(username):
        if username not in trial_services:
            root = trial_root / 'accounts' / username
            library = FactorLibrary(root / 'factors.sqlite3')
            trial_services[username] = (ResearchService(real_preparation=True, real_experiment=True, real_evaluation=True, real_reflection=True, history_dir=root / 'research', factor_library=library, compute_queue=compute_queue), library)
        return trial_services[username]

    service, factor_library = ContextProxy(current_service), ContextProxy(current_library)

    LOGIN_PAGE = (Path(__file__).resolve().parent / 'templates' / 'trial_login.html').read_text(encoding='utf-8')

    @app.middleware('http')
    async def trial_guard(request: Request, call_next):
        if request.method not in ('GET', 'HEAD', 'OPTIONS'):
            length = request.headers.get('content-length', '0' if request.method == 'DELETE' else '')
            if request.headers.get('transfer-encoding') or not length.isdigit() or int(length) > 32768:
                return JSONResponse({'error': {'message': '请求长度无效或过大'}}, status_code=413)
            origin = request.headers.get('origin', '')
            host = request.headers.get('host', '')
            try:
                loopback_client = bool(request.client and ipaddress.ip_address(request.client.host).is_loopback)
            except ValueError:
                loopback_client = False
            local_http = (request.url.scheme == 'http' and loopback_client
                          and request.url.hostname in ('localhost', '127.0.0.1', '::1')
                          and origin == 'http://' + host)
            if origin != 'https://' + host and not local_http:
                return JSONResponse({'error': {'message': '请求来源无效'}}, status_code=403)
        if request.url.path == '/api/session' and request.method == 'POST':
            try:
                body = await request.json()
                token = trial_auth.login(body.get('username'), body.get('password'))
            except (ValueError, TypeError, AttributeError): token = None
            if not token: return JSONResponse({'error': {'message': '登录失败'}}, status_code=401)
            response = JSONResponse({'ok': True})
            response.set_cookie('__Host-quant_session', token, secure=True, httponly=True, samesite='strict', path='/', max_age=43200)
            response.headers['Cache-Control'] = 'no-store'
            return response
        username = trial_auth.identify(request.cookies.get('__Host-quant_session', ''))
        if not username:
            if request.url.path == '/' and request.method == 'GET': return HTMLResponse(LOGIN_PAGE, headers={'Cache-Control':'no-store'})
            return JSONResponse({'error': {'message': '请先登录'}}, status_code=401, headers={'Cache-Control':'no-store'})
        if request.url.path == '/api/session' and request.method == 'GET':
            return JSONResponse({'username': username}, headers={'Cache-Control':'no-store'})
        if request.url.path == '/api/session' and request.method == 'DELETE':
            trial_auth.sessions.pop(request.cookies.get('__Host-quant_session', ''), None)
            response = JSONResponse({'ok': True})
            response.delete_cookie('__Host-quant_session', path='/', secure=True, httponly=True, samesite='strict')
            return response
        selected_service, selected_library = get_trial_service(username)
        service_token = current_service.set(selected_service)
        library_token = current_library.set(selected_library)
        try:
            response = await call_next(request)
            response.headers['Cache-Control'] = 'no-store'
            response.headers['X-Content-Type-Options'] = 'nosniff'
            return response
        finally:
            current_library.reset(library_token)
            current_service.reset(service_token)

class StartRun(BaseModel):
    asset_type: Literal['stock', 'future'] = 'stock'
    research_request: str = Field(default="", max_length=4000)
    experiment_settings_request: str = Field(default="", max_length=4000)
    maximum_iterations: int = Field(default=3, ge=1, le=100)
    deepseek_api_key: SecretStr | None = Field(default=None, min_length=1, max_length=512)
    approval_mode: Literal["auto", "manual"] = "manual"
    preparation_settings: PreparationSettings = Field(default_factory=PreparationSettings)
    require_preparation_confirmation: bool = False

class Approval(BaseModel):
    decision: Literal["ACCEPT", "REVISE", "REJECT", "FINISH"]
    feedback: str | None = Field(default=None, max_length=2000)

class ManualFactor(BaseModel):
    asset_type: Literal['stock', 'future']
    name: str = Field(min_length=1, max_length=120)
    expression: str = Field(min_length=1, max_length=1000)
    required_fields: list[str] = Field(min_length=1, max_length=100)
    description: str = Field(min_length=1, max_length=2000)
    hypothesis: str = Field(min_length=1, max_length=2000)
    lookback_window: int = Field(ge=0, le=1000)
    frequency: Literal['day'] = 'day'
    expected_direction: str = Field(min_length=1, max_length=200)

class SaveIterationFactor(BaseModel):
    factor_id: str = Field(min_length=1, max_length=200)

@app.exception_handler(ValueError)
async def invalid(request: Request, exc: ValueError): return JSONResponse(status_code=400, content={"error": {"code": "invalid_request", "message": str(exc)}})
@app.exception_handler(KeyError)
async def missing(request: Request, exc: KeyError): return JSONResponse(status_code=404, content={"error": {"code": "not_found", "message": "Run not found"}})
@app.exception_handler(RuntimeError)
async def conflict(request: Request, exc: RuntimeError): return JSONResponse(status_code=409, content={"error": {"code": "conflict", "message": str(exc)}})
@app.get("/api/health")
async def health(): return {"status": "ok", "mode": "QLIB_BACKTEST_AND_DEEPSEEK", "preparation_settings_confirmation": True, "iteration_workflow": True, "separate_hypothesis_settings": True, 'asset_types': ['stock', 'future'], 'factor_sandbox': True}

@app.get('/api/diagnostics/deepseek')
async def deepseek_connectivity():
    """Probe connectivity without credentials, prompts, or model execution."""
    try:
        async with httpx.AsyncClient(timeout=12, trust_env=True) as client:
            response = await client.post('https://api.deepseek.com/chat/completions', json={})
        return {'http_status': response.status_code, 'reachable': True}
    except httpx.HTTPError as exc:
        return {'http_status': None, 'reachable': False, 'error_type': type(exc).__name__}
@app.get('/api/features')
async def features(asset_type: Literal['stock', 'future'] = 'stock'): return list_available_features(asset_type)
@app.get('/api/factors')
async def factors(asset_type: Literal['stock', 'future'] = 'stock'): return factor_library.list(asset_type)
@app.post('/api/factors', status_code=201)
async def add_factor(body: ManualFactor):
    specification = {'hypothesis': body.hypothesis.strip(), 'lookback_window': body.lookback_window,
                     'frequency': body.frequency, 'expected_direction': body.expected_direction.strip(), 'implementation_type': 'QLIB_EXPRESSION'}
    if not body.description.strip() or not specification['hypothesis'] or not specification['expected_direction']:
        raise ValueError('因子描述、假设与预期方向不能为空')
    return {'id': factor_library.add(asset_type=body.asset_type, name=body.name, expression=body.expression,
            required_fields=body.required_fields, description=body.description, category='manual', source='手动添加', specification=specification)}
@app.delete('/api/factors/{factor_id}')
async def delete_factor(factor_id: str):
    factor_library.delete(factor_id)
    return {'status': 'deleted'}
@app.post('/api/runs/{run_id}/iterations/{iteration}/factors', status_code=201)
async def save_iteration_factor(run_id: str, iteration: int, body: SaveIterationFactor):
    if iteration < 1: raise ValueError('迭代编号无效')
    return {'id': await service.save_iteration_factor(run_id, iteration, body.factor_id)}
@app.post("/api/runs", status_code=201)
async def create_run(body: StartRun):
    if TRIAL_MODE:
        if body.maximum_iterations > 5: raise ValueError('试用版最多进行 5 轮迭代')
        for existing_id in list(service.runs):
            existing = await service.state(existing_id)
            if existing.get('run_status') not in ('COMPLETED', 'FAILED', 'CANCELLED'):
                raise RuntimeError('每个账号同时只能有一项未完成研究')
    key = body.deepseek_api_key.get_secret_value().strip() if body.deepseek_api_key else None
    if body.deepseek_api_key and not key: raise ValueError("API Key 不能为空")
    if body.preparation_settings.asset_type != body.asset_type: raise ValueError('研究类型与实验设置不一致')
    return await service.start(body.research_request.strip(), body.maximum_iterations, api_key=key, approval_mode=body.approval_mode, preparation_settings=body.preparation_settings, require_preparation_confirmation=body.require_preparation_confirmation, experiment_settings_request=body.experiment_settings_request.strip(), asset_type=body.asset_type)
@app.get('/api/runs')
async def list_runs(): return service.history()
@app.get("/api/runs/{run_id}")
async def get_run(run_id: str): return await service.state(run_id)
@app.get("/api/runs/{run_id}/events")
async def get_events(run_id: str, after: int = 0):
    service.require(run_id)
    events = service.events.replay(run_id, after)
    retained = service.events.replay(run_id)
    return {"events": [e.model_dump(mode="json") for e in events], "oldest_sequence": retained[0].sequence if retained else None, "gap": bool(retained and after and after < retained[0].sequence - 1)}
@app.get("/api/runs/{run_id}/modules")
async def modules(run_id: str): return (await service.state(run_id)).get("module_details", {})
@app.get("/api/runs/{run_id}/llm-interactions")
async def interactions(run_id: str):
    service.require(run_id)
    return [e.model_dump(mode="json") for e in service.events.replay(run_id) if e.event_type.startswith("LLM_")]
@app.get("/api/runs/{run_id}/evaluation/series")
async def evaluation_series(run_id: str, iteration: int | None = None):
    state = await service.state(run_id)
    if iteration is not None and iteration != state.get('iteration_number'):
        entry = next((item for item in state.get('iteration_history', []) if item['iteration_number'] == iteration), None)
        evaluation = (entry or {}).get('module_details', {}).get('evaluation', {}).get('output', {})
    else:
        evaluation = state.get("evaluation_result") or {}
    chart_iteration = evaluation.get("metadata", {}).get("chart_iteration", "")
    if not chart_iteration.startswith("iteration-") or not chart_iteration[10:].isdigit(): raise RuntimeError("回测曲线尚未生成")
    path = DATA_ROOT / "charts" / state['run_id'] / f"{chart_iteration}.json"
    if not path.is_file(): raise RuntimeError("回测曲线文件不可用")
    return json.loads(path.read_text(encoding="utf-8"))
@app.post("/api/runs/{run_id}/approval")
async def approve(run_id: str, body: Approval):
    if body.decision == "REVISE" and not (body.feedback or "").strip(): raise ValueError("请输入改进意见")
    return await service.approve(run_id, body.decision, body.feedback.strip() if body.feedback else None)
@app.post("/api/runs/{run_id}/preparation-settings")
async def configure_preparation(run_id: str, settings: PreparationSettings):
    return await service.configure_preparation(run_id, settings)
@app.post("/api/runs/{run_id}/stop")
async def stop_training(run_id: str):
    service.stop_training(run_id)
    return {"status": "STOP_REQUESTED"}
@app.get("/api/runs/{run_id}/stream")
async def stream(run_id: str, request: Request, after: int = 0):
    service.require(run_id)
    stream_service = current_service.get() if TRIAL_MODE else service
    stream_token = request.cookies.get('__Host-quant_session', '') if TRIAL_MODE else None
    stream_user = trial_auth.identify(stream_token) if TRIAL_MODE else None
    try: cursor = max(after, int(request.headers.get("last-event-id", "0")))
    except ValueError: raise ValueError("Invalid Last-Event-ID")
    async def generate():
        nonlocal cursor
        while not await request.is_disconnected():
            if TRIAL_MODE and trial_auth.identify(stream_token) != stream_user: break
            condition = stream_service.events.conditions[run_id]
            condition.clear()
            retained = stream_service.events.replay(run_id)
            if retained and cursor and cursor < retained[0].sequence - 1:
                yield f"event: replay_gap\ndata: {json.dumps({'oldest_sequence': retained[0].sequence})}\n\n"
                cursor = retained[0].sequence - 1
            for event in stream_service.events.replay(run_id, cursor):
                cursor = event.sequence
                yield f"id: {cursor}\ndata: {event.model_dump_json()}\n\n"
            try: await asyncio.wait_for(condition.wait(), timeout=15)
            except asyncio.TimeoutError: yield ": heartbeat\n\n"
    return StreamingResponse(generate(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

# A built frontend can be served by the same local process; API routes above take precedence.
frontend_dist = Path(__file__).resolve().parents[2] / 'frontend' / 'dist'
if (frontend_dist / 'index.html').is_file():
    app.mount('/', StaticFiles(directory=frontend_dist, html=True), name='frontend')
