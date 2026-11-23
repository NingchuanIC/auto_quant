"""Structured chat actions derived solely from authoritative research state."""
import hashlib
import json

from app.integrations.qlib.labels import label_description, label_expression
from app.modules.preparation.contracts import PreparationSettings


def state_revision(state):
    fields = ('run_id', 'run_status', 'current_stage', 'iteration_number', 'approval_stage',
              'pending_approval', 'preparation_settings')
    canonical = json.dumps({k: state.get(k) for k in fields}, sort_keys=True, default=str, ensure_ascii=False)
    return hashlib.sha256(canonical.encode('utf-8')).hexdigest()[:24]


def interaction_for(state, factors, *, recoverable=True):
    revision = state_revision(state)
    base = {'run_id': state['run_id'], 'iteration': state.get('iteration_number'), 'revision': revision,
            'auto_completion_target': state.get('auto_completion_target')}
    if not recoverable:
        return {**base, 'type': 'none',
                'blocked_reason': '这是历史研究快照；原执行检查点已不可恢复，不能继续审批、配置或训练。'}
    if state.get('auto_completion_target') is not None and state.get('run_status') in ('WAITING_FOR_APPROVAL', 'WAITING_FOR_SETTINGS'):
        return {**base, 'type': 'none', 'auto_completion_target': state['auto_completion_target']}
    if state.get('run_status') == 'WAITING_FOR_APPROVAL' and state.get('pending_approval'):
        stage = state.get('approval_stage')
        return {**base, 'type': 'decision', 'stage': stage,
                'decisions': ['ACCEPT', 'FINISH'] if stage == 'reflection' else ['ACCEPT', 'REVISE', 'REJECT']}
    if state.get('run_status') == 'WAITING_FOR_SETTINGS':
        asset = state.get('asset_type', 'stock')
        current = state.get('preparation_settings') or {}
        settings = PreparationSettings.model_validate({
            'asset_type': asset, 'market': 'main_dev' if asset == 'future' else 'test250', **current,
        })
        markets = []
        for market in PreparationSettings.model_json_schema()['properties']['market']['enum']:
            try:
                PreparationSettings.model_validate({**settings.model_dump(mode='json'), 'market': market})
                markets.append(market)
            except ValueError:
                pass
        return {**base, 'type': 'experiment_settings', 'settings': settings.model_dump(mode='json'),
                'schema': PreparationSettings.model_json_schema(), 'factors': factors.list(asset),
                'market_options': markets,
                'model_options': PreparationSettings.model_json_schema()['properties']['model']['enum'],
                'label': label_expression(settings.label_horizon_days),
                'label_description': label_description(settings.label_horizon_days)}
    if state.get('run_status') == 'QUEUED' or (state.get('run_status') == 'RUNNING' and state.get('current_stage') in ('experiment', 'evaluation')):
        return {**base, 'type': 'stop', 'stage': state.get('current_stage'), 'queue_position': state.get('queue_position')}
    return {**base, 'type': 'none'}
