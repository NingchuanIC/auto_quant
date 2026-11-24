import json

import pytest
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda

from app.research_v2.conclusion_review import (
    DirectResearchConclusion, TextAudit, check_text, digest, model_evidence, public_claims, review_frozen_conclusion,
    structured_call,
)
from app.research_v2.contracts import OutcomeConclusion, ResearchConclusion, ResearchError
from app.research_v2.runtime import ResearchRuntime
from app.research_v2.store import SessionStore


def decision(**changes):
    fields = dict(outcome='inconclusive', answer='现有证据无法判断方向。', stop_reason='观察期已结束。',
                  evidence_refs=['record'], limitations=['单一研究时段'])
    return ResearchConclusion(**{**fields, **changes})


def reader(position='undetermined', **changes):
    return TextAudit(**{'position': position, 'discrepancies': [], 'design_claims': [], **changes})


def test_direct_author_form_has_no_context_and_reader_cannot_see_nested_verdict():
    assert 'context' not in DirectResearchConclusion.model_json_schema()['$defs']['DirectMeasurementBasis']['properties']
    candidate = decision(measurement_basis={'expected_direction': 'positive', 'inference': 'directional_association',
        'comparisons': [{'metric': 'ic', 'evidence_id': 'component'}],
        'context': {'claim': '因子与收益的关系', 'outcome': 'contradicted', 'primary_evidence_refs': ['record']}})
    blind = public_claims(candidate)
    assert 'outcome' not in blind
    assert blind['measurement_basis']['context'] == {'claim': '因子与收益的关系', 'primary_evidence_refs': ['record']}


def test_closing_inputs_express_artifact_links_as_citable_evidence():
    view = model_evidence({'evidence': [{'id': 'obs', 'artifact_id': 'file', 'quality': 'verified',
                         'observations': {'hypothesis_id': 'file-hyp', 'returns': [0.1]}}],
                         'hypotheses': [{'id': 'file-hyp', 'node_id': 'node', 'evidence_ids': ['hyp']}]})
    assert 'file' not in str(view)
    assert view['evidence'][0]['observations'] == {'hypothesis_evidence_refs': ['hyp'], 'returns': [0.1]}


@pytest.mark.asyncio
async def test_retry_reader_format_preserves_candidate_and_tracks_both_provider_calls(tmp_path):
    objects = iter([None, reader()])
    packets = []
    class Model:
        def with_structured_output(self, *args, **kwargs):
            def run(messages):
                packets.append(json.loads(messages[-1].content))
                return {'parsed': next(objects), 'raw': AIMessage(content='', id=str(len(packets)))}
            return RunnableLambda(run)
    runtime = ResearchRuntime(SessionStore(tmp_path / 'db'), None)
    runtime.activity = lambda *args: None
    receipts = []
    original = {'research': {}, 'submission': public_claims(decision())}
    audit = await structured_call(Model(), TextAudit, 'audit', original, runtime, 'study', {'id': 'turn'},
                                  'independent_reader', 1, receipts)
    assert audit.position == 'undetermined'
    assert packets[0] == original
    assert {k: v for k, v in packets[1].items() if k != 'format_error'} == original
    assert [(r['role'], r['status']) for r in receipts] == [
        ('independent_reader', 'error'), ('independent_reader', 'success')]


def test_confirmed_observation_does_not_hide_or_become_a_rejection():
    confirmed = {'field': 'answer', 'excerpt': '现有证据无法判断方向。', 'assessment': 'confirmed',
                 'discrepancy': '所引区间确实包含零。'}
    check_text(reader(discrepancies=[confirmed]), decision())
    problem = {**confirmed, 'assessment': 'contradiction', 'excerpt': '相反的观测',
               'discrepancy': '与记录的观测方向相反。'}
    with pytest.raises(ResearchError, match='相反的观测'):
        check_text(reader(discrepancies=[confirmed, problem]), decision())


@pytest.mark.parametrize('field,kind,assertion', [
    ('answer', 'equivalence', '两个模型等效。'),
    ('stop_reason', 'mechanism_exclusion', '可以排除行业构成的影响。'),
    ('limitations', 'causal_identification', '收益变化是由行业构成导致的。'),
])
def test_affirmative_design_claims_block_publication_across_public_text(field, kind, assertion):
    candidate = decision(**{field: [assertion] if field == 'limitations' else assertion})
    result = reader(design_claims=[{'kind': kind, 'excerpt': assertion}])
    with pytest.raises(ResearchError) as rejection:
        check_text(result, candidate)
    assert rejection.value.code == 'CONCLUSION_DESIGN_MISMATCH'


@pytest.mark.asyncio
async def test_fresh_author_repairs_label_without_receiving_reader_verdict(tmp_path):
    store = SessionStore(tmp_path / 'db')
    sid = store.create('市场研究', 'stock')['id']
    observed = {'id': 'record', 'kind': 'SignalEvaluation', 'quality': 'verified', 'artifact_id': 'file-id',
                'observations': {'metrics': {'rank_ic': -0.015}}}
    with store.transaction(sid) as records:
        records.put('evidence', observed)
    facts = {'brief': '动量能预测收益吗', 'evidence': [observed], 'hypotheses': [], 'measurement_criteria': []}
    runtime = ResearchRuntime(store, None)
    events = []
    runtime.activity = lambda sid, tid, event: events.append(event)
    def author(**changes):
        return OutcomeConclusion.model_validate(decision(**changes).model_dump(exclude={'measurement_basis'}))
    responses = iter([author(outcome='contradicted'), reader(), author(), reader()])
    packets = []

    class Model:
        def with_structured_output(self, schema, *, method, include_raw):
            def generate(messages):
                value = next(responses)
                assert isinstance(value, schema)
                packets.append(json.loads(messages[-1].content))
                return {'parsed': value, 'raw': AIMessage(content='', id=f'response-{len(packets)}')}
            return RunnableLambda(generate)

    initial = decision(measurement_basis={
        'expected_direction': 'positive', 'inference': 'directional_association',
        'comparisons': [{'evidence_id': observed['id'], 'metric': 'rank_ic'}],
    })
    with store.transaction(sid, write=False) as records:
        with pytest.raises(ResearchError) as error:
            runtime.validate_conclusion(records, initial)
        assert error.value.code == 'CONCLUSION_EVIDENCE_MISMATCH'
    reply = await review_frozen_conclusion(runtime, sid, {'id': 'review', 'frozen': facts}, None,
                                           model=Model(), initial=initial)
    assert reply.conclusion.measurement_basis is None
    assert reply.content == reply.conclusion.answer and reply.conclusion.outcome == 'inconclusive'
    assert packets[0]['research']['evidence'][0]['evidence_id'] == observed['id']
    assert 'outcome' not in packets[1]['submission'] and 'outcome' not in packets[3]['submission']
    rejection = packets[2]['validation_error']
    assert rejection['code'] == 'CONCLUSION_TEXT_MISMATCH'
    assert all(word not in str(rejection) for word in ('inconclusive', 'undetermined'))
    assert not any('validation_error' in packet for packet in [packets[0], packets[1], packets[3]])
    assert reply.conclusion_audit['evidence_sha256'] == digest(facts)
    assert reply.conclusion_audit['submission_sha256'] == digest(reply.conclusion.model_dump(mode='json'))
    assert [item['input_sha256'] for item in reply.conclusion_audit['calls']] == [digest(p) for p in packets]
    assert [e['submission']['outcome'] for e in events if e.get('submission')] == ['contradicted']
