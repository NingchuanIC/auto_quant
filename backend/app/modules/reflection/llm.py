import json
import re
from uuid import uuid4
from pydantic import Field, ValidationError, model_validator
from app.contracts.base import Contract, ExecutionContext
from app.modules.reflection.contracts import ReflectionInput, ReflectionOutput
from app.modules.reflection import ReflectionModule
from app.llm.gateway import LLMGateway, LLMRequest
from app.llm.providers.deepseek import DeepSeekError
from app.integrations.qlib.feature_catalog import available_fields
from app.integrations.qlib.expressions import validate_expression, SUPPORTED_OPERATORS

class FactorPrompt(Contract):
    description: str = Field(min_length=1)
    qlib_expression: str = Field(min_length=1)
    required_fields: list[str] = Field(min_length=1)

    @model_validator(mode="after")
    def check_expression(self):
        validate_expression(self.qlib_expression)
        used = {field.lower() for field in re.findall(r"\$[A-Za-z_][A-Za-z0-9_]*", self.qlib_expression)}
        if set(self.required_fields) != used or not used.issubset(available_fields()):
            raise ValueError("新因子声明字段必须与表达式中的已注册 Feature 一致")
        return self

class NextFactorHypothesis(Contract):
    experiment_settings: str = Field(min_length=1)
    factor_prompt: FactorPrompt

    def as_research_request(self):
        f = self.factor_prompt
        return f"新因子详细要求：{f.description}\nQlib表达式：{f.qlib_expression}\n所需注册Feature：{', '.join(f.required_fields)}"

class ReflectionAnalysis(Contract):
    proposed_next_hypothesis: NextFactorHypothesis
    rationale: str = Field(min_length=1)

class LLMReflection(ReflectionModule):
    def __init__(self, gateway: LLMGateway):
        self.gateway = gateway

    async def execute(self, input_data: ReflectionInput, context: ExecutionContext) -> ReflectionOutput:
        evidence = {
            'hypothesis': input_data.hypothesis.model_dump(mode='json') if input_data.hypothesis else None,
            'groups': input_data.evaluation.groups,
            'metadata': input_data.evaluation.metadata,
            'warnings': input_data.evaluation.warnings,
            'current_experiment_settings': input_data.experiment_settings,
        }
        system = ('你是量化研究助手。结合本轮结果思考下一轮方案，仅返回一个 JSON 对象。'
                  'proposed_next_hypothesis 只能包含 experiment_settings 和 factor_prompt 两项：'
                  'experiment_settings 写明下一轮实际使用的一个模型、参数、股票池和训练、验证、测试区间；'
                  '没有充分理由变更时沿用当前实验设置，不要提出额外的对比实验。'
                  'factor_prompt 详细描述新因子的计算方法、字段、窗口、时间约束及完整可执行 Qlib 表达式，不使用未来数据。'
                  '只能使用以下已注册 Feature：' + ', '.join(sorted(available_fields())) + '；不得使用任何未注册字段。'
                  '只使用这些允许的 Qlib 算子：' + ', '.join(sorted(SUPPORTED_OPERATORS)) + '，以及基本运算；'
                  'Max(x,n) 和 Min(x,n) 是过去 n 日滚动极值，不能用于与常数比较；逐元素比较用 Greater(x,c) 或 Less(x,c)。'
                  '条件分支可用 If、比较和逻辑算子；时间窗口必须是正整数，不可使用未来数据。'
                  '当前数据索引不支持 TResample，跨标的须使用存在的数据，不得要求其他无法用这些运算实现的逻辑。'
                  '无法实现的方案应改为简单可执行的因子，不得要求 Python 实现。'
                  '系统只支持 t+1 收盘至 t+2 收盘的一日收益标签，不支持五日收益或其他期限标签，'
                  '不得将五日收益或其他期限作为标签或稳健性检验。'
                  '经济学解释、结果依据、假设判断、局限和其他说明只写入 rationale，'
                  '不得写入新假设；不得提出额外对比实验。引用指标不得编造。'
                  '格式：{"proposed_next_hypothesis":{"experiment_settings":"实验设置",'
                  '"factor_prompt":{"description":"新因子的详细要求","qlib_expression":"Qlib表达式","required_fields":["$close"]}},"rationale":"提出原因及其他说明"}。')
        for attempt in range(3):
            request = LLMRequest(
                request_id=str(uuid4()), run_id=context.run_id, module_name='reflection',
                model='deepseek-flash', system_prompt=system,
                user_prompt=json.dumps(evidence, ensure_ascii=False), temperature=0.2,
            )
            response = await self.gateway.generate(request)
            try:
                result = ReflectionAnalysis.model_validate(response.response)
                break
            except ValidationError:
                if attempt == 2:
                    raise DeepSeekError('DeepSeek 多次返回的分析结果格式无效，请重试') from None
        return ReflectionOutput(
            evidence_summary='', hypothesis_assessment='', limitations=[], proposed_improvements=[],
            proposed_next_hypothesis=result.proposed_next_hypothesis.as_research_request(),
            proposed_next_experiment_settings=result.proposed_next_hypothesis.experiment_settings,
            next_factor_specifications=[], decision='REVIEW', rationale=result.rationale,
        )
