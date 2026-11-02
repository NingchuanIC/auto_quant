import json
from uuid import uuid4
from pydantic import Field, ValidationError
from app.contracts.base import Contract, ExecutionContext
from app.contracts.research import ReflectionInput, ReflectionOutput
from app.modules.reflection import ReflectionModule
from app.llm.gateway import LLMGateway, LLMRequest
from app.llm.providers.deepseek import DeepSeekError

class NextFactorHypothesis(Contract):
    universe: str = Field(min_length=1)
    factor_definition: str = Field(min_length=1)
    expected_relationship: str = Field(min_length=1)
    prediction_horizon: str = Field(min_length=1)
    economic_rationale: str = Field(min_length=1)

    def as_research_request(self):
        return (f"研究范围：{self.universe}；因子定义：{self.factor_definition}；"
                f"预期关系：{self.expected_relationship}；预测期限：{self.prediction_horizon}；"
                f"经济逻辑：{self.economic_rationale}")

class ReflectionAnalysis(Contract):
    hypothesis_assessment: str = Field(min_length=1)
    observations: list[str] = Field(min_length=1)
    proposed_next_hypothesis: NextFactorHypothesis
    rationale: str = Field(min_length=1)
    limitations: list[str] = Field(min_length=1)
    proposed_improvements: list[str] = Field(default_factory=list)

class LLMReflection(ReflectionModule):
    def __init__(self,gateway:LLMGateway): self.gateway=gateway
    async def execute(self,input_data:ReflectionInput,context:ExecutionContext)->ReflectionOutput:
        evidence={'hypothesis':input_data.hypothesis.model_dump(mode='json') if input_data.hypothesis else None,'groups':input_data.evaluation.groups,'metadata':input_data.evaluation.metadata,'warnings':input_data.evaluation.warnings}
        system='你是量化研究分析助手。基于提供的两组 Qlib 回测和信号指标，用中文分析，严格引用给定数字，不得编造数据。缺失或不可用指标必须说明；区分相关性与因果，指出样本期、数据质量、交易成本、基准与过拟合等限制。比较实验组和对照组，判断假设是否得到有限支持或证据不足，并提出一个可检验的下一轮因子假设；不得使用未来数据作为因子。新假设必须明确研究范围、可计算的因子定义、因子与未来收益的预期关系、预测期限和经济逻辑，不能只写改进措施或笼统方向；信息不足时注明合理假设而非虚构已验证事实。仅返回 JSON 对象：{"hypothesis_assessment":"假设验证结论","observations":["具体现象"],"proposed_next_hypothesis":{"universe":"研究范围","factor_definition":"因子定义及时间窗口","expected_relationship":"因子与未来收益预期关系","prediction_horizon":"预测期限","economic_rationale":"经济逻辑"},"rationale":"新假设原因","limitations":["局限"],"proposed_improvements":["后续验证建议"]}。'
        response=await self.gateway.generate(LLMRequest(request_id=str(uuid4()),run_id=context.run_id,module_name='reflection',model='deepseek-flash',system_prompt=system,user_prompt=json.dumps(evidence,ensure_ascii=False),temperature=0.2))
        try: result=ReflectionAnalysis.model_validate(response.response)
        except ValidationError: raise DeepSeekError('DeepSeek 返回的分析结果格式无效，请重试') from None
        return ReflectionOutput(evidence_summary='\n'.join(result.observations),hypothesis_assessment=result.hypothesis_assessment,limitations=result.limitations,proposed_improvements=result.proposed_improvements,proposed_next_hypothesis=result.proposed_next_hypothesis.as_research_request(),next_factor_specifications=[],decision='REVIEW',rationale=result.rationale)
