from math import isfinite

from pydantic import FiniteFloat

from app.contracts.base import Contract


class IterationSummary(Contract):
    rank_ic: FiniteFloat | None = None
    cumulative_return: FiniteFloat | None = None
    max_drawdown: FiniteFloat | None = None
    assessment: str | None = None


def evaluation_summary(groups):
    metrics = next((group.get('metrics') for group in groups if group.get('group') == 'experiment'), None)
    if not isinstance(metrics, dict):
        metrics = {}

    def metric(name):
        value = metrics.get(name)
        return value if type(value) in (int, float) and isfinite(value) else None

    return IterationSummary(rank_ic=metric('rank_ic'), cumulative_return=metric('cumulative_return'),
                            max_drawdown=metric('max_drawdown'))


def assessment_summary(assessment):
    text = assessment.strip() if isinstance(assessment, str) else ''
    return IterationSummary(assessment=text or None)


def merge_summary(summaries, iteration, update):
    key = str(iteration)
    summary = IterationSummary.model_validate(summaries.get(key, {}))
    summaries[key] = {**summary.model_dump(), **update.model_dump(exclude_unset=True)}


def legacy_summaries(artifacts):
    reflections = {item['id']: item['content'] for item in artifacts
                   if item['type'] == 'StageReflection' and item.get('quality') == 'verified'}
    summaries = {}
    for item in artifacts:
        if item.get('quality') != 'verified':
            continue
        content = item['content']
        if item['type'] == 'StageEvaluation' and content.get('evaluation_status') == 'COMPLETED':
            iteration = item['metadata'].get('iteration')
            update = evaluation_summary(content.get('groups') or [])
        elif item['type'] == 'StageIteration':
            iteration = content.get('completed_iteration')
            reflection = reflections.get(content.get('reflection_id'), {})
            update = assessment_summary(content.get('assessment', reflection.get('hypothesis_assessment')))
        else:
            continue
        if type(iteration) is int and iteration > 0:
            merge_summary(summaries, iteration, update)
    return summaries
