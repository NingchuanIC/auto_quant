from app.agent.interactions import interaction_for, state_revision
import asyncio
import pytest
from app.services.research import ResearchService


class Factors:
    def list(self, asset_type):
        return [{'id': 'base:KMID', 'asset_type': 'shared', 'expression': '($close-$open)/$open'}]


def test_decision_changes_revision_when_stage_advances():
    state = {'run_id': 'r', 'run_status': 'WAITING_FOR_APPROVAL', 'current_stage': 'hypothesis',
             'approval_stage': 'hypothesis', 'iteration_number': 1, 'pending_approval': True}
    interaction = interaction_for(state, Factors())
    assert interaction['type'] == 'decision'
    assert interaction['decisions'] == ['ACCEPT', 'REVISE', 'REJECT']
    assert state_revision({**state, 'current_stage': 'preparation'}) != interaction['revision']


def test_settings_use_market_specific_defaults_and_actual_factors():
    state = {'run_id': 'r', 'run_status': 'WAITING_FOR_SETTINGS', 'asset_type': 'future',
             'current_stage': 'preparation', 'iteration_number': 1}
    interaction = interaction_for(state, Factors())
    assert interaction['settings']['market'] == 'main_dev'
    assert interaction['factors'][0]['expression'] == '($close-$open)/$open'


def test_archived_waiting_snapshot_has_no_executable_chat_card():
    state = {'run_id': 'r', 'run_status': 'WAITING_FOR_APPROVAL', 'current_stage': 'hypothesis',
             'approval_stage': 'hypothesis', 'iteration_number': 1, 'pending_approval': True}
    interaction = interaction_for(state, Factors(), recoverable=False)
    assert interaction['type'] == 'none'
    assert '不可恢复' in interaction['blocked_reason']


@pytest.mark.asyncio
async def test_chat_approval_returns_before_next_stage_finishes():
    service = ResearchService(delay=.2)
    run = await service.start('momentum', 2)
    for _ in range(100):
        state = await service.state(run['run_id'])
        if state['run_status'] == 'WAITING_FOR_APPROVAL': break
        await asyncio.sleep(.01)
    assert state['run_status'] == 'WAITING_FOR_APPROVAL'
    accepted = await service.approve(run['run_id'], 'ACCEPT', wait=False)
    assert accepted['run_status'] == 'RUNNING'
    assert (await service.state(run['run_id']))['run_status'] == 'RUNNING'
    for _ in range(100):
        state = await service.state(run['run_id'])
        if state['run_status'] == 'WAITING_FOR_APPROVAL': break
        await asyncio.sleep(.01)
    assert state['approval_stage'] == 'preparation'
