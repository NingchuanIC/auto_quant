from uuid import uuid4

import pytest
from langchain_core.messages import AIMessage

from app.research_v2.agent import run_agent
from app.research_v2.contracts import Message, ResearchConclusion, ResearchError
from app.research_v2.runtime import ResearchRuntime
from app.research_v2.store import SessionStore
from test_research_v2 import RecordingModel, call


@pytest.mark.asyncio
async def test_model_can_conclude_an_uncapped_study_and_cite_its_verified_evidence(tmp_path):
    store = SessionStore(tmp_path / 'db')
    session = store.create('无上限研究', 'stock', approval_mode='auto', maximum_iterations=None)
    sid = session['id']
    evidence = str(uuid4())
    with store.transaction(sid) as records:
        records.put('evidence', {'id': evidence, 'quality': 'verified'})
    decision = {'outcome': 'mixed', 'answer': '不同区间结果不一致。', 'stop_reason': '可用观察已用尽。',
                'evidence_refs': [evidence[:8]], 'limitations': ['单一样本']}
    model = RecordingModel(responses=[call('conclude_research', {'decision': decision}), AIMessage(content='已收尾。')])

    async def director(rt, session_id, turn, key):
        return await run_agent(rt, session_id, turn, key, model_override=model)

    runtime = ResearchRuntime(store, None, agent=director)
    runtime.send(sid, Message(request_id='test-finish', message='评估现有研究'))
    await runtime.turns['test-finish']
    state = store.snapshot(sid)
    assert state['agent_error'] is None
    assert state['session']['conclusion']['evidence_refs'] == [evidence]
    assert state['session']['conclusion']['stop_reason'] == decision['stop_reason']
    assert state['session']['maximum_iterations'] is None and not state['proposals']
    assert store.experiment_register()[0]['activity_status'] == 'concluded'
    with store.transaction(sid) as records:
        assert sum(e['type'] == 'research.concluded' for e in records.events(0)) == 1
        invalid = ResearchConclusion(**{**decision, 'evidence_refs': [str(uuid4())]})
        with pytest.raises(ResearchError, match='evidence_refs'):
            runtime.validate_conclusion(records, invalid)
        records.put('evidence', {'id': evidence, 'quality': 'failed'}, update=True)
        with pytest.raises(ResearchError, match='已核实'):
            runtime.validate_conclusion(records, ResearchConclusion(**decision))
