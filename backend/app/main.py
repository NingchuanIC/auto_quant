import asyncio
import json
import os
import ipaddress
import httpx
from contextlib import asynccontextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Literal
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse, JSONResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, SecretStr
from app.services.research import ResearchService
from app.services.factor_library import FactorLibrary
from app.contracts.research import PreparationSettings
from app.core.config import STATE_ROOT, CHARTS_ROOT, FRONTEND_DIST
from app.integrations.qlib.feature_catalog import list_available_features
from app.llm.config import ModelAccessRequest
from app.agent.conversation import ConversationStore
from app.research_v2.api import demo_router_for, router_for
from app.research_v2.contracts import ResearchError
from app.research_v2.runtime import ResearchRuntime
from app.research_v2.store import SessionStore

TRIAL_MODE = os.environ.get('QUANT_TRIAL_MODE') == '1'


@asynccontextmanager
async def lifespan(application):
    if TRIAL_MODE:
        await lock_trial_instance()
    try:
        await resume_v2()
        yield
    finally:
        try:
            await close_v2()
        finally:
            if TRIAL_MODE:
                await unlock_trial_instance()


app = FastAPI(
    title="Quant Research Agent",
    version="2.0.0",
    lifespan=lifespan,
    docs_url=None if TRIAL_MODE else '/docs',
    redoc_url=None if TRIAL_MODE else '/redoc',
    openapi_url=None if TRIAL_MODE else '/openapi.json',
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173", "http://127.0.0.1:5173",
        "http://localhost:5174", "http://127.0.0.1:5174",
    ],
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["*"],
)

factor_library = FactorLibrary()
service = ResearchService(
    real_preparation=True,
    real_experiment=True,
    real_evaluation=True,
    real_reflection=True,
    history_dir=STATE_ROOT / 'research',
    factor_library=factor_library,
)

if TRIAL_MODE:
    from app.services.trial_auth import TrialAuth
    from app.services.compute_queue import ComputeQueue
    trial_root = STATE_ROOT / 'trial'
    trial_auth = TrialAuth(trial_root / 'users.json')
    compute_queue = ComputeQueue()
    trial_services = {}
    current_service = ContextVar('trial_service')
    current_library = ContextVar('trial_library')
    instance_lock = None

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
            trial_services[username] = (
                ResearchService(
                    real_preparation=True,
                    real_experiment=True,
                    real_evaluation=True,
                    real_reflection=True,
                    history_dir=root / 'research',
                    factor_library=library,
                    compute_queue=compute_queue,
                ),
                library,
            )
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

class StartRun(ModelAccessRequest, extra='ignore'):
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

class ConversationCreate(BaseModel):
    run_id: str | None = None

class ChatTurn(ModelAccessRequest, extra='ignore'):
    request_id: str = Field(min_length=8, max_length=100)
    message: str = Field(min_length=1, max_length=4000)
    deepseek_api_key: SecretStr | None = None
    view_iteration: int | None = Field(default=None, ge=1)

class ChatAction(BaseModel):
    action_id: str = Field(min_length=8, max_length=100)
    run_id: str
    revision: str = Field(min_length=24, max_length=24)
    kind: Literal['decision', 'experiment_settings', 'stop']
    decision: Literal['ACCEPT', 'REVISE', 'REJECT', 'FINISH'] | None = None
    feedback: str | None = Field(default=None, max_length=2000)
    settings: dict | None = None

class ChatDraft(BaseModel):
    run_id: str
    revision: str
    settings: PreparationSettings

active_chat_tasks = {}

def chat_context(request: Request):
    """Trial middleware has already authenticated and selected an account service."""
    if TRIAL_MODE:
        username = trial_auth.identify(request.cookies.get('__Host-quant_session', ''))
        if not username: raise HTTPException(401, '请先登录')
        root = trial_root / 'accounts' / username
        return ConversationStore(root / 'conversations.sqlite3'), current_service.get(), current_library.get()
    return ConversationStore(STATE_ROOT / 'conversations.sqlite3'), service, factor_library

@app.get('/api/chat/conversations')
async def chat_conversations(request: Request):
    store, _, _ = chat_context(request)
    return store.list()

@app.post('/api/chat/conversations', status_code=201)
async def create_conversation(request: Request, body: ConversationCreate):
    store, selected_service, _ = chat_context(request)
    if body.run_id: selected_service.require(body.run_id)
    return store.create(body.run_id)

@app.get('/api/chat/conversations/{conversation_id}')
async def get_conversation(request: Request, conversation_id: str):
    store, _, _ = chat_context(request)
    return store.get(conversation_id)

@app.get('/api/chat/conversations/{conversation_id}/interaction')
async def chat_interaction(request: Request, conversation_id: str):
    from app.agent.interactions import interaction_for
    store, selected_service, selected_library = chat_context(request)
    bound = store.get(conversation_id)['run_id']
    if not bound: return {'type': 'none'}
    interaction = interaction_for(await selected_service.state(bound), selected_library, recoverable=bound not in selected_service.archived)
    if interaction['type'] == 'experiment_settings':
        interaction['settings'] = store.get_draft(conversation_id, bound, interaction['revision']) or interaction['settings']
    return interaction

@app.put('/api/chat/conversations/{conversation_id}/draft')
async def save_chat_draft(request: Request, conversation_id: str, body: ChatDraft):
    from app.agent.interactions import interaction_for
    store, selected_service, selected_library = chat_context(request)
    if store.get(conversation_id)['run_id'] != body.run_id: raise RuntimeError('草稿不属于当前对话研究')
    current = interaction_for(await selected_service.state(body.run_id), selected_library, recoverable=body.run_id not in selected_service.archived)
    if current['type'] != 'experiment_settings' or current['revision'] != body.revision:
        raise RuntimeError('研究状态已变化，请重新读取设置')
    if body.settings.asset_type != current['settings']['asset_type']:
        raise ValueError('不可更改研究类型')
    store.save_draft(conversation_id, body.run_id, body.revision, body.settings.model_dump(mode='json'))
    return {'revision': body.revision, 'settings': body.settings}

@app.post('/api/chat/conversations/{conversation_id}/actions')
async def chat_action(request: Request, conversation_id: str, body: ChatAction):
    from app.agent.interactions import interaction_for
    store, selected_service, selected_library = chat_context(request)
    bound = store.get(conversation_id)['run_id']
    if body.run_id != bound: raise RuntimeError('操作不属于当前对话研究')
    previous = store.lookup_turn(conversation_id, body.action_id)
    if previous is not None:
        if 'action_error' in previous: raise RuntimeError(previous['action_error'])
        return previous
    current = interaction_for(await selected_service.state(body.run_id), selected_library, recoverable=body.run_id not in selected_service.archived)
    if current['revision'] != body.revision or current['type'] != body.kind:
        raise RuntimeError('研究状态已变化，请刷新待办操作')
    if body.kind == 'decision':
        if body.decision not in current['decisions']: raise ValueError('当前阶段不支持此决定')
        if body.decision == 'REVISE' and not (body.feedback or '').strip(): raise ValueError('请输入修改意见')
    elif body.kind == 'experiment_settings':
        if body.settings is None: raise ValueError('缺少实验设置')
        settings = PreparationSettings.model_validate(body.settings)
        if settings.asset_type != (await selected_service.state(body.run_id)).get('asset_type', 'stock'):
            raise ValueError('不可更改研究类型')
    store.reserve_turn(conversation_id, body.action_id)
    try:
        if body.kind == 'decision':
            result = await selected_service.approve(body.run_id, body.decision, body.feedback, wait=False)
        elif body.kind == 'experiment_settings':
            result = await selected_service.configure_preparation(body.run_id, settings)
        else:
            selected_service.stop_training(body.run_id)
            result = {'run_status': 'STOP_REQUESTED', 'current_stage': current.get('stage')}
    except (ValueError, RuntimeError, KeyError) as exc:
        store.complete_turn(body.action_id, {'action_error': str(exc)})
        store.append(conversation_id, 'user', f'请求执行{body.kind}操作')
        store.append(conversation_id, 'assistant', f'研究操作失败：{exc}')
        from langchain_core.messages import AIMessage, HumanMessage
        context = store.load_agent_context(conversation_id)
        if context is not None:
            store.save_agent_context(conversation_id, [*context, HumanMessage(content=f'请求执行{body.kind}操作'),
                                                     AIMessage(content=f'研究操作失败：{exc}')])
        raise
    if body.kind == 'experiment_settings': store.clear_draft(conversation_id)
    response = {'run_id': body.run_id, 'status': result.get('run_status'), 'stage': result.get('current_stage'),
                'iteration': result.get('iteration_number')}
    store.complete_turn(body.action_id, response)
    label = ({'ACCEPT': '接受并继续', 'REVISE': '要求修改', 'REJECT': '拒绝研究方案',
              'FINISH': '结束研究'}[body.decision] if body.kind == 'decision' else
             '确认实验设置' if body.kind == 'experiment_settings' else '停止实际计算')
    outcome = ('已向实际计算任务发出停止请求；最终结果请查看研究状态和训练事件。'
               if body.kind == 'stop' else f'已执行{label}；研究状态：{response["status"]}。')
    store.append(conversation_id, 'user', label + (f'：{body.feedback}' if body.feedback else ''))
    store.append(conversation_id, 'assistant', outcome)
    from langchain_core.messages import AIMessage, HumanMessage
    context = store.load_agent_context(conversation_id)
    if context is not None:
        store.save_agent_context(conversation_id, [*context, HumanMessage(content=label), AIMessage(content=outcome)])
    return response

@app.post('/api/chat/conversations/{conversation_id}/turns/start', status_code=202)
async def start_chat_turn(request: Request, conversation_id: str, body: ChatTurn):
    from app.agent.chat_service import run_turn
    store, selected_service, selected_library = chat_context(request)
    conversation = store.get(conversation_id)
    run_id = conversation['run_id']
    if run_id: selected_service.require(run_id)
    if body.view_iteration is not None:
        if not run_id: raise ValueError('当前对话尚未绑定研究')
        state = await selected_service.state(run_id)
        available = {state['iteration_number'], *(item['iteration_number'] for item in state.get('iteration_history', []))}
        if body.view_iteration not in available: raise ValueError('当前研究没有该迭代记录')
    key = body.model_key()
    if not key and not body.use_server_key:
        key = selected_service.keys.get(run_id or '', '')
    if not key: raise ValueError('请提供 API Key')
    previous = store.lookup_turn(conversation_id, body.request_id)
    if previous is not None: return {'request_id': body.request_id, 'completed': True}
    prior = [{'role': m['role'], 'content': m['content']} for m in conversation['messages'][-20:]]
    store.reserve_turn(conversation_id, body.request_id)
    store.append(conversation_id, 'user', body.message)
    task = selected_service.schedule(run_turn(store, conversation_id, body.request_id, body.message, key,
                                              selected_service, selected_library, run_id, prior,
                                              view_iteration=body.view_iteration))
    task_key = (str(store.path), body.request_id)
    active_chat_tasks[task_key] = task
    task.add_done_callback(lambda _: active_chat_tasks.pop(task_key, None))
    return {'request_id': body.request_id, 'completed': False}

@app.post('/api/chat/conversations/{conversation_id}/turns/{request_id}/cancel')
async def cancel_chat_turn(request: Request, conversation_id: str, request_id: str):
    store, _, _ = chat_context(request)
    status = store.events(conversation_id, request_id)
    if status['completed']: return {'status': 'ALREADY_COMPLETED'}
    task = active_chat_tasks.get((str(store.path), request_id))
    if not task: raise RuntimeError('Agent 任务不在当前进程；请刷新对话核对状态')
    task.cancel()
    return {'status': 'CANCEL_REQUESTED'}

@app.get('/api/chat/conversations/{conversation_id}/turns/{request_id}/events')
async def chat_turn_events(request: Request, conversation_id: str, request_id: str, after: int = 0):
    if after < 0: raise ValueError('无效事件位置')
    try: after = max(after, int(request.headers.get('last-event-id', '0')))
    except ValueError: raise ValueError('无效 Last-Event-ID')
    store, _, _ = chat_context(request)
    status = store.events(conversation_id, request_id, after)
    if not status['completed'] and (str(store.path), request_id) not in active_chat_tasks:
        message = '服务已重启或 Agent 任务已中断；聊天记录可查看，研究执行状态需单独核对。'
        if store.complete_turn(request_id, {'conversation_id': conversation_id, 'message': message, 'interrupted': True}):
            store.append(conversation_id, 'assistant', message)
            store.append_event(request_id, 'error', {'message': message})
            store.append_event(request_id, 'completed', {'run_id': store.get(conversation_id)['run_id']})
    stream_token = request.cookies.get('__Host-quant_session', '') if TRIAL_MODE else None
    stream_user = trial_auth.identify(stream_token) if TRIAL_MODE else None
    async def generate():
        cursor = after
        idle = 0
        while not await request.is_disconnected():
            if TRIAL_MODE and trial_auth.identify(stream_token) != stream_user: break
            batch = store.events(conversation_id, request_id, cursor)
            for event in batch['events']:
                cursor = event['sequence']
                yield f"id: {cursor}\ndata: {json.dumps(event, ensure_ascii=False)}\n\n"
            if batch['completed']: break
            await asyncio.sleep(.3)
            idle += 1
            if idle >= 50:
                yield ': heartbeat\n\n'
                idle = 0
    return StreamingResponse(generate(), media_type='text/event-stream',
                             headers={'Cache-Control': 'no-cache', 'X-Accel-Buffering': 'no'})

@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    # Validators can attach the entire request object to an error, including a secret.
    if not isinstance(exc.body, dict) or not {'llm', 'deepseek_api_key'}.intersection(exc.body):
        return await request_validation_exception_handler(request, exc)
    errors = [{name: value for name, value in error.items() if name not in ('input', 'ctx')}
              for error in exc.errors()]
    return await request_validation_exception_handler(request, RequestValidationError(errors))


@app.exception_handler(ValueError)
async def invalid(request: Request, exc: ValueError):
    return JSONResponse(
        status_code=400,
        content={"error": {"code": "invalid_request", "message": str(exc)}},
    )


@app.exception_handler(KeyError)
async def missing(request: Request, exc: KeyError):
    return JSONResponse(
        status_code=404,
        content={"error": {"code": "not_found", "message": "Run not found"}},
    )


@app.exception_handler(RuntimeError)
async def conflict(request: Request, exc: RuntimeError):
    return JSONResponse(
        status_code=409,
        content={"error": {"code": "conflict", "message": str(exc)}},
    )


@app.get("/api/health")
async def health():
    return {
        "status": "ok",
        "mode": "QLIB_BACKTEST_AND_DEEPSEEK",
        "preparation_settings_confirmation": True,
        "iteration_workflow": True,
        "separate_hypothesis_settings": True,
        "asset_types": ["stock", "future"],
        "factor_sandbox": True,
    }


@app.get('/api/diagnostics/deepseek')
async def deepseek_connectivity():
    """Probe connectivity without credentials, prompts, or model execution."""
    from app.llm.deepseek_network import configure_deepseek_httpx_client
    try:
        async with httpx.AsyncClient(timeout=12, trust_env=True) as client:
            configure_deepseek_httpx_client(client)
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
    key = body.model_key()
    if body.deepseek_api_key is not None and not key: raise ValueError("API Key 不能为空")
    if body.preparation_settings.asset_type != body.asset_type: raise ValueError('研究类型与实验设置不一致')
    return await service.start(
        body.research_request.strip(),
        body.maximum_iterations,
        api_key=key,
        approval_mode=body.approval_mode,
        preparation_settings=body.preparation_settings,
        require_preparation_confirmation=body.require_preparation_confirmation,
        experiment_settings_request=body.experiment_settings_request.strip(),
        asset_type=body.asset_type,
    )
@app.get('/api/runs')
async def list_runs(): return service.history()
@app.get("/api/runs/{run_id}")
async def get_run(run_id: str): return await service.state(run_id)
@app.get("/api/runs/{run_id}/events")
async def get_events(run_id: str, after: int = 0):
    service.require(run_id)
    events = service.events.replay(run_id, after)
    retained = service.events.replay(run_id)
    return {
        "events": [e.model_dump(mode="json") for e in events],
        "oldest_sequence": retained[0].sequence if retained else None,
        "gap": bool(retained and after and after < retained[0].sequence - 1),
    }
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
    path = CHARTS_ROOT / state['run_id'] / f"{chart_iteration}.json"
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


# The local workspace uses None as its key. Trial accounts share a compute
# queue, but each has its own runtime, database and factor library.
research_runtimes = {}


def v2_runtime(username=None):
    if username not in research_runtimes:
        root = trial_root / 'accounts' / username if username else STATE_ROOT
        library = get_trial_service(username)[1] if username else factor_library
        runtime = ResearchRuntime(SessionStore(root / 'research-v2.sqlite3'), library,
                                  queue=compute_queue if username else None,
                                  server_key='' if username else os.environ.get('DEEPSEEK_API_KEY', ''))
        research_runtimes[username] = runtime
        runtime.resume()
    return research_runtimes[username]


def v2_username(request):
    if not TRIAL_MODE:
        return None
    username = trial_auth.identify(request.cookies.get('__Host-quant_session', ''))
    if not username:
        raise ResearchError('UNAUTHENTICATED', '请先登录', 401)
    return username


def v2_stream_access(request):
    if not TRIAL_MODE:
        return lambda: True
    token = request.cookies.get('__Host-quant_session', '')
    owner = v2_username(request)
    return lambda: trial_auth.identify(token) == owner


@app.exception_handler(ResearchError)
async def research_error(request: Request, exc: ResearchError):
    return JSONResponse({'error': exc.detail()}, status_code=exc.http_status)


async def resume_v2():
    if not TRIAL_MODE:
        v2_runtime()
    else:
        for account in (trial_root / 'accounts').glob('*/research-v2.sqlite3'):
            v2_runtime(account.parent.name)


async def close_v2():
    await asyncio.gather(*(runtime.close() for runtime in research_runtimes.values()))
    research_runtimes.clear()


def research_runtime_for(request):
    return v2_runtime(v2_username(request))


app.include_router(router_for(research_runtime_for, v2_stream_access))
app.include_router(demo_router_for(research_runtime_for))

# A built frontend can be served by the same local process; API routes above take precedence.
frontend_dist = FRONTEND_DIST
if (frontend_dist / 'index.html').is_file():
    app.mount('/', StaticFiles(directory=frontend_dist, html=True), name='frontend')
