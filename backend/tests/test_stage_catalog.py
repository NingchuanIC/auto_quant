"""The same registered contracts drive analysis, reporting, and the next approval."""
import pytest

from app.contracts.base import ExecutionContext
from app.modules.hypothesis import HypothesisInput, MockHypothesis
from app.research_v2.capabilities import Action
from app.research_v2.contracts import ResearchError
from app.research_v2.stages import registered_stage_registry


@pytest.mark.asyncio
async def test_parallel_validation_results_can_feed_one_report_and_followup():
    registry = registered_stage_registry()
    report = registry.get('stage.report')
    reflection = registry.get('stage.reflection')
    artifacts = [{
        'id': method, 'type': 'StageReport', 'node_stage': method,
        'input_artifact_ids': ['training'],
        'metadata': {'iteration': 2, 'stage_lineage': {'hypothesis': 'h', 'experiment': 'training'}},
        'content': {'method': method, 'experiment_id': 'training', 'window': {'start': '2020-01-01', 'end': '2020-06-01'},
                    'metrics': [{'name': 'value', 'group': 'control', 'value': i}], 'limitations': []},
    } for i, method in enumerate(('fit_gap', 'validation_stability'))]
    action = Action({'market': 'stock'}, artifacts, [], None)
    report.preconditions(action, report.input_schema())
    output = await report.executor(action, report.input_schema())
    content = report.output_schema.model_validate(output.content.model_dump()).model_dump(mode='json')
    assert [row['artifact_id'] for row in content['sections']] == [a['id'] for a in artifacts]

    context = ExecutionContext(run_id='study', iteration_id='iteration-2', correlation_id='study')
    question = HypothesisInput(research_request='检验动量', iteration_id='iteration-2')
    hypothesis = await MockHypothesis().execute(question, context)
    source = {'id': 'h', 'type': 'StageHypothesis', 'node_stage': 'hypothesis',
              'metadata': {'iteration': 2, 'stage_lineage': {}, 'stage_input': question.model_dump(mode='json')},
              'content': hypothesis.model_dump(mode='json')}
    review = Action(action.session, [source, {'id': 'r', 'type': 'StageReport', 'node_stage': 'report',
                                              'metadata': action.metadata, 'content': content}], [], None)
    reflection.preconditions(review, reflection.input_schema(mode='propose_followup'))
    assert review.metadata['stage_input']['mode'] == 'propose_followup'
    assert len(review.metadata['stage_input']['aggregate_sections']) == 2
    assert not review.metadata['stage_input']['experiment_history']
    for artifact_type in ('StageHypothesis', 'StageExperiment', 'StageMeasurement', 'StageDiagnostic'):
        with pytest.raises(ResearchError):
            report.preconditions(Action(action.session, [{**artifacts[0], 'type': artifact_type}], [], None), report.input_schema())
    artifacts[1]['metadata']['iteration'] += 1
    with pytest.raises(ResearchError, match='同一轮'):
        report.preconditions(action, report.input_schema())


def test_report_accepts_evaluation_and_an_independent_report_only_from_the_same_hypothesis():
    from app.modules.evaluation.contracts import EvaluationOutput
    report = registered_stage_registry().get('stage.report')
    meta = {'iteration': 1, 'stage_lineage': {'hypothesis': 'h'}}
    analysis = {'id': 'custom', 'type': 'StageReport', 'node_stage': 'new_analysis', 'metadata': meta,
                'content': {'observed': [1, 2]}}
    evaluation = EvaluationOutput(signal_analysis_results={}, portfolio_analysis_results={}, benchmark_comparison={},
                                  evaluation_artifacts=[], metadata={}, warnings=[], evaluation_status='COMPLETED',
                                  groups=[{'group': group, 'metrics': {'rank_ic': .01}} for group in ('control', 'experiment')])
    backtest = {'id': 'bt', 'type': 'StageEvaluation', 'node_stage': 'evaluation',
                'metadata': meta, 'content': evaluation.model_dump()}
    for sources in ([analysis], [analysis, backtest], [backtest, analysis]):
        action = Action({'market': 'stock'}, sources, [], None)
        report.preconditions(action, report.input_schema())
        assert [s['artifact_id'] for s in action.metadata['stage_input']['sections']] == [s['id'] for s in sources]
    analysis['metadata'] = {**meta, 'stage_lineage': {'hypothesis': 'other'}}
    with pytest.raises(ResearchError, match='同一假设'):
        report.preconditions(Action({}, [analysis, backtest], [], None), report.input_schema())
