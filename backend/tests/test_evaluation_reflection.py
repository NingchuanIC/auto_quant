import pytest
from app.contracts.base import ExecutionContext
from app.contracts.research import EvaluationInput, EvaluationOutput, ExperimentOutput, ReflectionInput
from app.integrations.qlib.evaluation import QlibEvaluationBackend, EvaluationError
from app.modules.reflection.llm import LLMReflection
from app.llm.gateway import LLMGateway, LLMResponse
from app.core.events import InMemoryEventBus

@pytest.mark.asyncio
async def test_evaluation_rejects_mock_experiment():
    from app.modules.experiment import MockExperiment
    from app.contracts.research import ExperimentInput, PreparationOutput
    ctx=ExecutionContext(run_id='r',iteration_id='iteration-1',correlation_id='c')
    exp=await MockExperiment().execute(ExperimentInput(preparation=PreparationOutput(factor_names=[],required_data=[],notes=[],status='READY'),factor_specifications=[],run_id='r',iteration_id='iteration-1'),ctx)
    with pytest.raises(EvaluationError): await QlibEvaluationBackend(InMemoryEventBus()).execute(EvaluationInput(experiment=exp),ctx)

@pytest.mark.asyncio
async def test_reflection_sends_structured_evidence_and_preserves_output():
    class Provider:
        async def generate(self,request):
            assert '0.12' in request.user_prompt and '实验组' not in request.user_prompt
            assert '不支持五日收益' in request.system_prompt
            assert '不得提出额外对比实验' in request.system_prompt
            assert 'csi300' in request.user_prompt
            return LLMResponse(request_id=request.request_id,model='test',mock=True,response={'proposed_next_hypothesis':{'experiment_settings':'LightGBM，沪深300，沿用现有日期','factor_prompt':{'description':'计算20日收盘价动量，不使用未来数据','qlib_expression':'$close / Ref($close, 20) - 1','required_fields':['$close']}},'rationale':'趋势可能延续；数据范围有限'})
    eval=EvaluationOutput(signal_analysis_results={},portfolio_analysis_results={},benchmark_comparison={},evaluation_artifacts=[],metadata={},warnings=[],evaluation_status='COMPLETED',groups=[{'group':'experiment','metrics':{'cumulative_return':0.12}}])
    ctx=ExecutionContext(run_id='r',iteration_id='iteration-1',correlation_id='c')
    out=await LLMReflection(LLMGateway(Provider(),InMemoryEventBus())).execute(ReflectionInput(evaluation=eval,factors=[],experiment_settings={"market":"csi300"}),ctx)
    assert '20日收盘价动量' in out.proposed_next_hypothesis and '沪深300' not in out.proposed_next_hypothesis
    assert '沪深300' in out.proposed_next_experiment_settings
    assert '趋势可能延续' in out.rationale and '趋势可能延续' not in out.proposed_next_hypothesis
    assert out.next_factor_specifications == []

@pytest.mark.parametrize(('expression', 'fields'), [('$unknown', ['$unknown']), ('$close', ['$volume']), ('Ref($close, -1)', ['$close'])])
def test_reflection_rejects_unregistered_or_unsafe_fields(expression, fields):
    from pydantic import ValidationError
    from app.modules.reflection.llm import FactorPrompt
    with pytest.raises(ValidationError):
        FactorPrompt(description='test', qlib_expression=expression, required_fields=fields)
