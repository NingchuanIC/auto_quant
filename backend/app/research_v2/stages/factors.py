from ..contracts import ResearchError
from app.integrations.qlib.preparation import canonical
from app.modules.hypothesis.contracts import HypothesisOutput


def save_stage_factor(runtime, session_id, artifact_id, factor_id):
    with runtime.store.transaction(session_id, write=False) as records:
        session = records.session()
        reflection = records.get('artifact', artifact_id)
        if reflection['type'] != 'StageReflection' or reflection['quality'] != 'verified':
            raise ResearchError('INCOMPATIBLE_ARTIFACT', '本轮尚未完成评估与反思')
        hypothesis = records.get('artifact', reflection['metadata']['stage_lineage']['hypothesis'])
    factors = HypothesisOutput.model_validate(hypothesis['content']).factor_specifications
    factor = next((item for item in factors if item.factor_id == factor_id), None)
    if not factor or factor.implementation_type != 'QLIB_EXPRESSION' or not factor.qlib_expression:
        raise ResearchError('INVALID_FACTOR', '未找到本轮可执行因子')
    market = session['market']
    return runtime.library.add(
        asset_type=market, category='research', name=factor.factor_name, expression=factor.qlib_expression,
        required_fields=[canonical(field, market) for field in factor.required_fields], description=factor.description,
        source=f'研究 {session_id} · 因子 {factor_id}', research_key=f'{session_id}:{hypothesis["id"]}:{factor_id}',
        specification=factor.model_dump(mode='json'),
    )
