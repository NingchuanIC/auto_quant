import pytest
from pydantic import ValidationError
from app.contracts.base import ExecutionContext
from app.modules.hypothesis import HypothesisInput, HypothesisOutput, MockHypothesis
from app.modules.preparation import PreparationInput, PreparationOutput, MockPreparation
from app.modules.experiment import ExperimentInput, ExperimentOutput, MockExperiment
from app.modules.evaluation import EvaluationInput, EvaluationOutput, MockEvaluation
from app.modules.reflection import ReflectionInput, ReflectionOutput, MockReflection

@pytest.mark.asyncio
async def test_each_boundary_validates():
    ctx = ExecutionContext(run_id='r', iteration_id='i', correlation_id='c')
    h = await MockHypothesis().execute(HypothesisInput(research_request='test', iteration_id='i'), ctx)
    p = await MockPreparation().execute(PreparationInput(hypothesis=h), ctx)
    x = await MockExperiment().execute(ExperimentInput(preparation=p, factor_specifications=h.factor_specifications, run_id='r', iteration_id='i'), ctx)
    e = await MockEvaluation().execute(EvaluationInput(experiment=x), ctx)
    f = await MockReflection().execute(ReflectionInput(evaluation=e, factors=h.factor_specifications), ctx)
    for value, model in [(h,HypothesisOutput),(p,PreparationOutput),(x,ExperimentOutput),(e,EvaluationOutput),(f,ReflectionOutput)]:
        assert model.model_validate_json(value.model_dump_json()) == value
    for model in [HypothesisInput,PreparationInput,ExperimentInput,EvaluationInput,ReflectionInput,HypothesisOutput,PreparationOutput,ExperimentOutput,EvaluationOutput,ReflectionOutput]:
        with pytest.raises(ValidationError): model.model_validate({'unexpected': True})


def test_legacy_contract_imports_and_pickles_resolve_to_stage_contracts():
    import pickle
    from app.contracts.research import PreparationSettings as LegacySettings
    from app.modules.preparation.contracts import PreparationSettings
    from app.modules.hypothesis.contracts import HypothesisOutput
    from app.contracts.research import HypothesisOutput as LegacyHypothesisOutput

    assert LegacySettings is PreparationSettings
    assert LegacyHypothesisOutput is HypothesisOutput
    # Old pickle GLOBAL references must still resolve after moving the class.
    assert pickle.loads(b'capp.contracts.research\nPreparationSettings\n.') is PreparationSettings
