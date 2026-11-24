import json
from uuid import uuid4

import pytest
from langchain_core.runnables import RunnableLambda

from app.research_v2.agent import AgentReply, finalize_stage_decision
from app.research_v2.capabilities import default_registry
from app.research_v2.contracts import ProposalDraft, ResearchError, StageDecision
from app.research_v2.runtime import ResearchRuntime
from app.research_v2.store import SessionStore


def test_proposal_receipt_binds_typed_references_and_rejects_ambiguous_or_foreign_ids(tmp_path):
    store = SessionStore(tmp_path / 'db')
    runtime = ResearchRuntime(store, None, registry=default_registry())
    session_id = store.create('研究', 'stock')['id']
    other = store.create('其他研究', 'stock')['id']
    node, artifact, evidence = (str(uuid4()) for _ in range(3))
    with store.transaction(session_id) as records:
        records.put('node', {'id': node, 'iteration': 2, 'status': 'completed', 'output_artifact_ids': [artifact]})
        records.put('artifact', {'id': artifact, 'type': 'FitDiagnostics', 'version': 1, 'market': 'stock',
                                 'quality': 'verified', 'node_id': node, 'evidence_ids': [evidence]})
        records.put('evidence', {'id': evidence, 'node_id': node, 'artifact_id': artifact})
        catalog, = records.reference_catalog(records.items('node'))
        assert catalog['node_id'] == node and catalog['iteration'] == 2
        assert catalog['outputs'] == [{'artifact_id': artifact, 'type': 'FitDiagnostics', 'evidence_ids': [evidence]}]
    with store.transaction(other) as records:
        foreign = str(uuid4())
        records.put('artifact', {'id': foreign})
        records.put('artifact', {'id': artifact[:8] + str(uuid4())[8:]})
    draft = ProposalDraft(title='摘要', research_question='问题', rationale='引用证据', success_criteria=['已提交'],
                          failure_criteria=['无证据'], capability_id='research.generate_report', skill='backtest-report',
                          parameters={'question': '问题'}, input_artifact_ids=[artifact[:8]],
                          parent_node_ids=[node[:8]], evidence_refs=[evidence[:8]])
    proposal = runtime.preview(session_id, draft)
    assert proposal['input_artifact_ids'] == [artifact]
    assert proposal['parent_node_ids'] == [node]
    assert proposal['evidence_refs'] == [evidence]
    assert proposal['input_versions'] == {artifact: 1}
    for bad, explanation in ((evidence, '指向 evidence'), (foreign, '没有匹配'), ('%', '没有匹配')):
        with pytest.raises(ResearchError, match='input_artifact_ids') as error:
            runtime.preview(session_id, draft.model_copy(update={'input_artifact_ids': [bad]}))
        assert bad in str(error.value) and explanation in str(error.value)
    with store.transaction(session_id) as records:
        records.put('artifact', {'id': artifact[:8] + str(uuid4())[8:]})
    with pytest.raises(ResearchError, match='前缀匹配多条'):
        runtime.preview(session_id, draft)
    with pytest.raises(ResearchError, match='不能重复'):
        runtime.preview(session_id, draft.model_copy(update={'input_artifact_ids': [artifact, artifact[:20]]}))


@pytest.mark.asyncio
async def test_final_preflight_keeps_detailed_attempts_and_fails_the_turn(tmp_path):
    store = SessionStore(tmp_path / 'db')
    runtime = ResearchRuntime(store, None)
    session_id = store.create('研究', 'stock')['id']
    with store.transaction(session_id) as records:
        records.update_session(brief='研究问题')
        turn = runtime._start_turn(records, str(uuid4()), '已有结果', 'event')
    missing = str(uuid4())
    contexts = []

    class Model:
        def with_structured_output(self, schema, method):
            def decide(messages):
                contexts.append(json.loads(messages[-1].content))
                return StageDecision(message='继续', action={
                    'title': '阶段', 'capability_id': 'stage.report', 'parameters': {}, 'rationale': '依据记录',
                    'research_question': '问题', 'success_criteria': ['有产物'], 'failure_criteria': ['无产物'],
                    'evidence_refs': [missing],
                })
            return RunnableLambda(decide)

    with pytest.raises(ResearchError) as error:
        await finalize_stage_decision(runtime, session_id, turn, Model(), AgentReply('继续'))
    assert error.value.code == 'PLANNING_PREFLIGHT_FAILED' and error.value.retryable
    assert error.value.reason == 'NOT_FOUND'
    assert 'reference_catalog' in contexts[0]
    assert 'evidence_refs' in contexts[1]['preflight_error']['message']
    assert missing in contexts[1]['preflight_error']['message']
    with store.transaction(session_id, write=False) as records:
        attempts = [event['payload'] for event in records.events(0) if event['type'] == 'agent.activity']
        assert [item['attempt'] for item in attempts] == [1, 2]
        assert all(item['status'] == 'error' and item['requested']['evidence_refs'] == [missing] for item in attempts)
        assert records.items('proposal') == []
