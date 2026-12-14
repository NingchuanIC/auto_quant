import asyncio
import json
import os
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.core.config import ARTIFACT_ROOT

from .contracts import (
    CreateSession,
    Decision,
    EditProposal,
    Message,
    ResearchError,
    ResearchPolicy,
    RetryPlanning,
    ReviseConclusion,
)
from .runtime import file_record
from .registered_stages import save_stage_factor
from .store import public_artifact
from .workbench_demo import TOTAL, advance_demo, start_demo, start_example


class StartWorkflowDemo(BaseModel):
    source_id: str | None = Field(default=None, min_length=1, max_length=160)
    restart_of: str | None = Field(default=None, min_length=1, max_length=160)


class AdvanceWorkflowDemo(BaseModel):
    expected_step: int = Field(ge=0, le=TOTAL, strict=True)


class StartExample(BaseModel):
    restart_of: str | None = Field(default=None, min_length=1, max_length=160)


def demo_router_for(runtime_for):
    api = APIRouter(prefix='/api/research/workflow-demo', tags=['research-v2'])

    @api.post('')
    async def start(request: Request, body: StartWorkflowDemo):
        return start_demo(runtime_for(request), body.source_id, body.restart_of)

    @api.post('/{session_id}/advance')
    async def advance(request: Request, session_id: str, body: AdvanceWorkflowDemo):
        return advance_demo(runtime_for(request), session_id, body.expected_step)

    return api


def router_for(runtime_for, stream_allowed):
    # Simulations share the session read API. Only the playback endpoints
    # can advance them, but saved teaching examples can still be deleted.
    async def guard_demo_writes(request: Request):
        session_id = request.path_params.get('session_id', '')
        if request.method in ('POST', 'PUT', 'PATCH', 'DELETE') and session_id.startswith('workbench-demo-'):
            if (request.method == 'DELETE' and session_id.startswith('workbench-demo-example-')
                    and request.url.path.endswith('/' + session_id)):
                return
            runtime_for(request)
            raise ResearchError('DEMO_ACTION_ONLY', '请用演示栏的控件推进模拟研究。', 409)

    api = APIRouter(
        prefix='/api/research/sessions',
        tags=['research-v2'],
        dependencies=[Depends(guard_demo_writes)],
    )

    @api.get('')
    async def sessions(request: Request):
        return runtime_for(request).store.experiment_register()

    @api.post('', status_code=201)
    async def create(request: Request, body: CreateSession):
        return runtime_for(request).create_session(body)

    @api.post('/examples/{example_id}', status_code=201)
    async def example(request: Request, example_id: str, body: StartExample | None = None):
        return start_example(runtime_for(request), example_id, body.restart_of if body else None)

    @api.get('/stage-catalog')
    async def stage_catalog(request: Request):
        stages = (stage for stage in runtime_for(request).registry.entries.values() if stage.stage)
        return [stage.describe() for stage in sorted(stages, key=lambda item: item.stage.get('order', 100))]

    @api.get('/model-access')
    async def model_access(request: Request):
        runtime = runtime_for(request)
        return {
            'server_key_configured': bool(runtime.server_key),
            'trial_mode': os.environ.get('QUANT_TRIAL_MODE') == '1',
            'compute_slots': runtime.queue.capacity,
        }

    @api.get('/{session_id}')
    async def snapshot(request: Request, session_id: str):
        return runtime_for(request).store.snapshot(session_id)

    @api.patch('/{session_id}/policy')
    async def set_policy(request: Request, session_id: str, body: ResearchPolicy):
        return runtime_for(request).set_policy(session_id, body)

    @api.delete('/{session_id}', status_code=204)
    async def delete_session(request: Request, session_id: str):
        runtime_for(request).delete_session(session_id)

    @api.post('/{session_id}/status/{status}')
    async def status(request: Request, session_id: str, status: Literal['active', 'archived']):
        return runtime_for(request).archive(session_id, status == 'archived')

    @api.post('/{session_id}/messages', status_code=202)
    async def message(request: Request, session_id: str, body: Message):
        return runtime_for(request).send(session_id, body)

    @api.post('/{session_id}/conclusion-revisions', status_code=202)
    async def revise_conclusion(request: Request, session_id: str, body: ReviseConclusion):
        return runtime_for(request).revise_conclusion(session_id, body)

    @api.post('/{session_id}/turns/{turn_id}/cancel', status_code=204)
    async def cancel_turn(request: Request, session_id: str, turn_id: str):
        runtime_for(request).cancel_turn(session_id, turn_id)

    @api.post('/{session_id}/turns/{turn_id}/retry', status_code=202)
    async def retry_planning(request: Request, session_id: str, turn_id: str, body: RetryPlanning | None = None):
        return runtime_for(request).retry_planning(
            session_id, turn_id, body.model_key() if body else '', use_server_key=bool(body and body.use_server_key))

    @api.get('/{session_id}/graph')
    async def graph(request: Request, session_id: str):
        state = runtime_for(request).store.snapshot(session_id)
        return {'nodes': state['nodes'], 'cursor': state['cursor']}

    @api.get('/{session_id}/proposals')
    async def proposals(request: Request, session_id: str):
        state = runtime_for(request).store.snapshot(session_id)
        return [item for item in state['proposals'] if item['status'] == 'pending']

    @api.post('/{session_id}/proposals/{proposal_id}/approve', status_code=202)
    async def approve(request: Request, session_id: str, proposal_id: str, body: Decision):
        return runtime_for(request).approve(session_id, proposal_id, body)

    @api.post('/{session_id}/proposals/{proposal_id}/reject')
    async def reject(request: Request, session_id: str, proposal_id: str, body: Decision):
        return runtime_for(request).reject(session_id, proposal_id, body)

    @api.put('/{session_id}/proposals/{proposal_id}')
    async def edit(request: Request, session_id: str, proposal_id: str, body: EditProposal):
        return runtime_for(request).edit(session_id, proposal_id, body)

    @api.post('/{session_id}/executions/{execution_id}/cancel')
    async def cancel(request: Request, session_id: str, execution_id: str):
        return runtime_for(request).cancel(session_id, execution_id)

    @api.post('/{session_id}/executions/{execution_id}/retry', status_code=201)
    async def retry(request: Request, session_id: str, execution_id: str):
        return runtime_for(request).retry(session_id, execution_id)

    @api.get('/{session_id}/executions/{execution_id}/events')
    async def execution_events(request: Request, session_id: str, execution_id: str,
                               after: int = Query(0, ge=0)):
        with runtime_for(request).store.transaction(session_id, write=False) as records:
            records.get('execution', execution_id)
            rows = records.conn.execute(
                "SELECT seq,type,timestamp,payload FROM events WHERE session_id=? AND seq>? "
                "AND json_extract(related,'$.execution_id')=? ORDER BY seq DESC LIMIT 200",
                (session_id, after, execution_id),
            )
            return [{'sequence': seq, 'type': kind, 'timestamp': timestamp, 'payload': json.loads(payload)}
                    for seq, kind, timestamp, payload in reversed(rows.fetchall())]

    @api.get('/{session_id}/artifacts/{artifact_id}/series')
    async def series(request: Request, session_id: str, artifact_id: str):
        with runtime_for(request).store.transaction(session_id, write=False) as records:
            artifact = records.get('artifact', artifact_id)
        if artifact['type'] not in ('BacktestResult', 'StageEvaluation') or len(artifact['files']) != 1:
            raise ResearchError('NOT_FOUND', '此产物没有逐日数据', 404)
        stored = artifact['files'][0]
        path = ARTIFACT_ROOT / stored['path']
        try:
            if file_record(path) == stored:
                return json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            pass
        raise ResearchError('INCOMPATIBLE_ARTIFACT', '逐日数据文件已丢失或发生变化', 409)

    def get_record(request, session_id, kind, identifier):
        with runtime_for(request).store.transaction(session_id, write=False) as records:
            return records.get(kind, identifier)

    @api.get('/{session_id}/executions/{execution_id}')
    async def execution(request: Request, session_id: str, execution_id: str):
        return get_record(request, session_id, 'execution', execution_id)

    @api.get('/{session_id}/nodes/{node_id}')
    async def node(request: Request, session_id: str, node_id: str):
        return get_record(request, session_id, 'node', node_id)

    @api.get('/{session_id}/artifacts/{artifact_id}')
    async def artifact(request: Request, session_id: str, artifact_id: str):
        return public_artifact(get_record(request, session_id, 'artifact', artifact_id))

    @api.post('/{session_id}/artifacts/{artifact_id}/factors/{factor_id}', status_code=201)
    async def save_factor(request: Request, session_id: str, artifact_id: str, factor_id: str):
        return {'id': save_stage_factor(runtime_for(request), session_id, artifact_id, factor_id)}

    @api.get('/{session_id}/evidence/{evidence_id}')
    async def evidence(request: Request, session_id: str, evidence_id: str):
        return get_record(request, session_id, 'evidence', evidence_id)

    @api.get('/{session_id}/events')
    async def events(request: Request, session_id: str, after: int = Query(0, ge=0)):
        with runtime_for(request).store.transaction(session_id, write=False) as records:
            records.session()
            return records.events(after)

    @api.get('/{session_id}/stream')
    async def stream(request: Request, session_id: str, after: int = Query(0, ge=0)):
        store = runtime_for(request).store
        allowed = stream_allowed(request)
        with store.transaction(session_id, write=False) as records:
            records.session()
        try:
            # EventSource sends Last-Event-ID on reconnect. The original
            # snapshot cursor in the query string may be several batches old.
            cursor = max(after, int(request.headers.get('last-event-id', '0')))
        except ValueError:
            raise ResearchError('INVALID_CURSOR', 'Last-Event-ID 无效', 400) from None

        async def generate():
            nonlocal cursor
            idle = 0
            yield ': connected\n\n'
            while allowed() and not await request.is_disconnected():
                with store.transaction(session_id, write=False) as records:
                    exists = records.conn.execute(
                        "SELECT 1 FROM records WHERE session_id=? AND kind='session'", (session_id,),
                    ).fetchone()
                    batch = records.events(cursor) if exists else []
                if not exists:
                    yield 'event: session.deleted\ndata: {}\n\n'
                    return
                if batch:
                    idle = 0
                    for event in batch:
                        cursor = event['sequence']
                        yield f'id: {cursor}\ndata: {json.dumps(event, ensure_ascii=False)}\n\n'
                    continue
                idle += 1
                if idle == 30:
                    idle = 0
                    yield ': heartbeat\n\n'
                await asyncio.sleep(0.5)

        return StreamingResponse(generate(), media_type='text/event-stream',
                                 headers={'Cache-Control': 'no-cache', 'X-Accel-Buffering': 'no'})

    return api
