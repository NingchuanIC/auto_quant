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
            return LLMResponse(request_id=request.request_id,model='test',mock=True,response={'hypothesis_assessment':'证据有限','observations':['实验组累计收益 12%'],'proposed_next_hypothesis':{'universe':'沪深300','factor_definition':'20日动量','expected_relationship':'与未来收益正相关','prediction_horizon':'一日','economic_rationale':'趋势可能延续'},'rationale':'需进一步比较','limitations':['数据范围有限'],'proposed_improvements':['扩大样本']})
    eval=EvaluationOutput(signal_analysis_results={},portfolio_analysis_results={},benchmark_comparison={},evaluation_artifacts=[],metadata={},warnings=[],evaluation_status='COMPLETED',groups=[{'group':'experiment','metrics':{'cumulative_return':0.12}}])
    ctx=ExecutionContext(run_id='r',iteration_id='iteration-1',correlation_id='c')
    out=await LLMReflection(LLMGateway(Provider(),InMemoryEventBus())).execute(ReflectionInput(evaluation=eval,factors=[]),ctx)
    assert out.hypothesis_assessment=='证据有限' and '12%' in out.evidence_summary
    assert '20日动量' in out.proposed_next_hypothesis and out.next_factor_specifications==[]
