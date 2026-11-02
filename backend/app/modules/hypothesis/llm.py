import json
import re
from pathlib import Path
from uuid import uuid4
from pydantic import ValidationError, Field, model_validator
from app.contracts.base import Contract, ExecutionContext
from app.contracts.research import HypothesisInput, HypothesisOutput, DataRequirement, FormulaDescription
from app.integrations.qlib.contracts import FactorSpecification
from app.llm.gateway import LLMGateway, LLMRequest
from app.llm.providers.deepseek import DeepSeekError
from app.modules.hypothesis import HypothesisModule
from app.integrations.qlib.feature_catalog import feature_guidance, available_fields

class ParsedHypothesis(Contract):
    hypothesis_description: str = Field(min_length=1)
    detailed_explanation: str = Field(min_length=1)
    data_requirements: list[DataRequirement] = Field(min_length=1)
    formulas: list[FormulaDescription] = Field(min_length=1)
    factor_specifications: list[FactorSpecification] = Field(min_length=1, max_length=5)
    required_variables: list[str]
    expected_effect: str
    assumptions: list[str]
    rationale: str
    experiment_settings: dict = Field(default_factory=dict)
    model_interpretation: str = ""
    data_interpretation: str = ""

    @model_validator(mode="after")
    def link_formulas(self):
        ids = [factor.factor_id for factor in self.factor_specifications]
        formula_ids = [formula.factor_id for formula in self.formulas]
        if len(ids) != len(set(ids)) or any(not value for value in formula_ids):
            raise ValueError("Factor IDs must be unique and formulas must reference a factor")
        if set(ids) != set(formula_ids) or len(formula_ids) != len(set(formula_ids)):
            raise ValueError("Each factor must have exactly one formula")
        return self

class LLMHypothesis(HypothesisModule):
    def __init__(self, gateway: LLMGateway): self.gateway = gateway
    async def execute(self, input_data: HypothesisInput, context: ExecutionContext) -> HypothesisOutput:
        prompt = Path(__file__).parents[2] / "llm" / "prompts" / "hypothesis.txt"
        guidance = feature_guidance()
        fields = ', '.join(sorted(available_fields()))
        system = prompt.read_text(encoding="utf-8") + (f'\n当前可用字段：{fields}。以下是字段参考资料，缺失或无法确认的数据不可视为已验证：\n{guidance}' if guidance else '')
        model_guide = Path(__file__).resolve().parents[4] / 'models' / 'README.md'
        if model_guide.is_file(): system += '\n模型参考资料：\n' + model_guide.read_text(encoding='utf-8')
        request = LLMRequest(request_id=str(uuid4()), run_id=context.run_id, module_name="hypothesis", model="deepseek-flash", system_prompt=system, user_prompt=json.dumps(input_data.model_dump(mode="json"), ensure_ascii=False), temperature=0.2)
        response = await self.gateway.generate(request)
        try:
            parsed = ParsedHypothesis.model_validate(response.response)
        except ValidationError:
            raise DeepSeekError("DeepSeek 返回的研究方案不符合预期格式，请重试") from None
        converted = []
        for factor in parsed.factor_specifications:
            formula = next((f for f in parsed.formulas if f.factor_id == factor.factor_id), None)
            if factor.implementation_type != "CUSTOM_PYTHON" or factor.qlib_expression or not formula:
                continue
            # This is a deliberately narrow equivalence, not a general LaTeX parser.
            match = re.fullmatch(r"\s*[^=]+?\s*=\s*\\frac\s*\{P_\{?t\}?\}\s*\{P_\{t\s*-\s*(\d+)\}\}\s*-\s*1\s*", formula.expression)
            if not match: continue
            window = int(match.group(1))
            current = formula.variables.get("P_t", "")
            prior = formula.variables.get(f"P_{{t-{window}}}", "")
            if not (1 <= window <= 1000 and window == factor.lookback_window and set(factor.required_fields) == {"$close"} and "收盘价" in current and "收盘价" in prior):
                continue
            factor.implementation_type = "QLIB_EXPRESSION"
            factor.expression_type = "qlib"
            factor.qlib_expression = f"$close / Ref($close, {window}) - 1"
            converted.append(factor.factor_name)
        if converted:
            parsed.assumptions.append("根据明确的收盘价动量公式映射为 Qlib 表达式，训练前仍需验证：" + "、".join(converted))
        return HypothesisOutput(hypothesis_id=context.iteration_id, **parsed.model_dump(), source="DEEPSEEK")
