import pytest
import json
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda

from app.research_v2.conclusion_review import RegisteredTextAudit, model_evidence, review_frozen_conclusion, review_packet
from app.research_v2.contracts import ResearchError
from app.research_v2.criterion_review import (ClauseReading, ClauseReadings, ClosingDraft, OutcomeEmpiricalAnswer,
    StopReferences, bind_stop, check_free_fields, observation_index)
from app.research_v2.criterion_validation import bind_paths, criterion_catalog
from app.research_v2.criterion_witnesses import WitnessSelections, cited_readings, indexed_witnesses
from app.research_v2.runtime import ResearchRuntime
from app.research_v2.measurement_statistics import reporting_values
from app.research_v2.store import SessionStore


def evidence_rule(text, *, predicted_scope='study'):
    facts = {'hypotheses': [], 'evidence': [
        {'id': 'lab', 'quality': 'verified', 'kind': 'Timing', 'observations': {'elapsed': 42}}],
        'measurement_criteria': [{'evidence_id': 'lab', 'iteration': 2, 'success_criteria': [], 'failure_criteria': [text]}]}
    clause = criterion_catalog(facts)[0]
    reading = ClauseReading(criterion_id=clause['criterion_id'], status='met', evidence_refs=['lab'],
                            observation_paths=['/elapsed'], stop_scope=predicted_scope)
    draft = ClosingDraft(outcome='inconclusive', answer='现有样本的精度有限。', evidence_refs=['lab'], limitations=[],
                         stop_refs=[clause['criterion_id']], researcher_reason='现有材料无法分清两个解释。')
    return facts, ([reading], [reading]), draft


@pytest.mark.parametrize('rule,scope', [
    ('发现重复样本，停止本次重复测量。', 'as_written'),
    ('等待时间过长，终止整个研究。', 'study'),
    ('After reaching saturation, stop the entire study.', 'study'),
])
def test_public_stop_keeps_verbatim_scope_and_blind_reader_only_reviews_public_authored_prose(rule, scope):
    facts, readings, draft = evidence_rule(rule)
    decision, receipt = bind_stop(facts, readings, draft)
    assert receipt['criteria'][0]['stop_scope'] == scope
    assert rule in decision.stop_reason
    blind = review_packet(model_evidence(facts), decision, receipt)
    assert blind['submission']['stop_reason'] == draft.researcher_reason
    assert rule not in blind['submission']['stop_reason'] and 'outcome' not in blind['submission']
    assert blind['registered_stop_refs'] == draft.stop_refs


@pytest.mark.parametrize('rule', [
    '给出可比较的读数。', '观测过少，不得终止整个研究。', 'Do not stop the entire study.',
    '若数据采集停止，则切换到备用源并继续研究。', '若误差不再下降，则增加样本继续实验。',
    '若读数缺失，则停止条件尚未满足。', '若观测变少，则停止本实验是不允许的。',
    'If readings stop, then switch to the backup and continue the study.',
    'If readings no longer improve, then collect additional samples.',
    'If readings are missing, then the stop condition should be reviewed.',
    'If a monitor fails, do not, under any circumstances, stop the study.',
    '观测偏低，记录这个结果；否则，停止整个研究。',
])
def test_agreeing_readers_cannot_turn_observation_or_prohibition_into_authority_to_stop(rule):
    facts, readings, draft = evidence_rule(rule)
    with pytest.raises(ResearchError, match='授权停止'):
        bind_stop(facts, readings, draft)


@pytest.mark.parametrize('rule', [
    '若数据采集停止，则重新审视来源，不再在当前路径上继续重复测量。',
    'If a source fails, then discontinue this calibration run.',
])
def test_explicit_consequent_allows_only_the_registered_local_action(rule):
    facts, readings, draft = evidence_rule(rule)
    decision, receipt = bind_stop(facts, readings, draft)
    assert receipt['criteria'][0]['stop_scope'] == 'as_written'
    assert rule in decision.stop_reason


def test_old_free_form_claim_is_blocked_even_if_observed_conditions_coincide():
    _, _, draft = evidence_rule('停止重复测量。')
    old = draft.model_copy(update={'answer': '第一轮与第二轮的成功判据均要求提高精度。'})
    with pytest.raises(ResearchError) as exc:
        check_free_fields(old)
    assert exc.value.code == 'CRITERION_UNBOUND_CLAIM'
    check_free_fields(draft.model_copy(update={'answer': '本次观测中 A 和 B 同时发生。'}))


def test_observation_index_preserves_rfc6901_keys_values_and_arrays():
    data = {'timing/report': {'p~95': 42, 'units': ['ms']}}
    assert observation_index(data) == {'/timing~1report/p~095': 42, '/timing~1report/units': ['ms']}


def test_display_units_and_extrema_use_observed_returns_preserve_ties_and_missing_values():
    statistics = {'estimates': [{'metric': 'low_minus_rest', 'mean': -0.000431, 'ci95_low': None},
                                {'metric': 'ic', 'mean': .18}],
                  'groups': [{'group': i, 'mean_return': v} for i, v in enumerate([.012, -.002, None, -.002], 1)]}
    display = reporting_values(statistics)
    spread = display['return_spreads']['low_minus_rest']
    assert spread['mean']['basis_points'] == pytest.approx(-4.31)
    assert spread['mean']['percentage_points'] == pytest.approx(-.0431)
    assert spread['ci95_low'] is None and 'ic' not in display['return_spreads']
    assert display['observed_group_return_extrema']['minimum']['groups'] == [2, 4]
    assert display['observed_group_return_extrema']['maximum']['groups'] == [1]


def test_cross_record_path_may_use_one_leading_slash_only_for_a_cited_frozen_id():
    evidence = {'prior': {'observations': {'tries': 3}}}
    assert bind_paths('r', 'current', ['prior'], ['/prior#/tries'], evidence) == [
        {'evidence_id': 'prior', 'path': '/tries', 'value': 3}]
    with pytest.raises(ResearchError):
        bind_paths('r', 'current', ['current'], ['/prior#/tries'], evidence)


def test_numbered_observations_repair_cross_record_bindings_without_inventing_fields():
    records = {key: {'observations': {'timing': {'median/ms': v}}} for key, v in [('first', 5), ('second', 8)]}
    index = indexed_witnesses(records)
    ids = [r['id'] for r in index if r['path'] == '/timing/median~1ms']
    selection = {'criterion_id': 'rule', 'status': 'met', 'stop_scope': 'none', 'witness_ids': ids,
                 'atoms': [{'atom_id': 'a', 'status': 'met', 'witness_ids': [ids[0]]}]}
    batch = cited_readings(WitnessSelections(readings=[selection]), index, 'second')
    assert batch.readings[0].evidence_refs == ['first', 'second']
    assert batch.readings[0].observation_paths == ['first#/timing/median~1ms', '/timing/median~1ms']
    assert batch.readings[0].atoms[0].observation_paths == ['first#/timing/median~1ms']
    with pytest.raises(ResearchError):
        cited_readings(WitnessSelections(readings=[{**selection, 'witness_ids': [0]}]), index, 'second')


@pytest.mark.asyncio
async def test_research_author_and_stop_selector_have_separate_inputs_and_receipts(tmp_path):
    rule = '观测期届满，停止本次研究。'
    facts, reads, draft = evidence_rule(rule)
    facts['brief'] = '数值是否改善？'
    facts['evidence'][0]['kind'] = 'StageEvaluation'
    runtime = ResearchRuntime(SessionStore(tmp_path / 'db'), None)
    sid = runtime.store.create('检查', 'stock')['id']
    with runtime.store.transaction(sid) as records:
        records.put('evidence', facts['evidence'][0])
    packets = {}
    class Model:
        def with_structured_output(self, schema, **kwargs):
            def generate(messages):
                packet = json.loads(messages[-1].content)
                packets[schema] = packet
                values = {ClauseReadings: lambda: ClauseReadings(readings=reads[0]),
                    StopReferences: lambda: StopReferences(stop_refs=draft.stop_refs),
                    OutcomeEmpiricalAnswer: lambda: OutcomeEmpiricalAnswer(
                        **draft.model_dump(exclude={'stop_refs', 'measurement_basis'})),
                    RegisteredTextAudit: lambda: RegisteredTextAudit(position='undetermined', design_claims=[],
                                                                     discrepancies=[], unbound_rule_claims=[])}
                return {'raw': AIMessage(content='', id=schema.__name__), 'parsed': values[schema]()}
            return RunnableLambda(generate)
    result = await review_frozen_conclusion(runtime, sid, {'id': 'test', 'frozen': facts}, None, model=Model())
    assert rule not in str(packets[OutcomeEmpiricalAnswer]) and 'stop_refs' not in str(packets[OutcomeEmpiricalAnswer])
    assert 'measurement_basis' not in OutcomeEmpiricalAnswer.model_json_schema()['properties']
    assert result.conclusion.evidence_refs == ['lab'] and result.conclusion.measurement_basis is None
    assert packets[StopReferences]['available_stop_sources'][0]['text'] == rule
    assert 'outcome' not in packets[RegisteredTextAudit]['submission']
    assert result.conclusion.stop_reason.count(rule) == 1
    assert [c['role'] for c in result.conclusion_audit['calls']][-3:] == ['stop_selector', 'author', 'independent_reader']
