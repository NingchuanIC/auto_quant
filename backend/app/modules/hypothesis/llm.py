import json
import re
from pathlib import Path
from typing import Literal
from uuid import uuid4
from pydantic import ValidationError, Field, model_validator
from app.contracts.base import Contract, ExecutionContext
from app.modules.hypothesis.contracts import HypothesisInput, HypothesisOutput, DataRequirement, FormulaDescription
from app.integrations.qlib.contracts import FactorSpecification
from app.llm.gateway import LLMGateway, LLMRequest
from app.llm.settings import model_id
from app.llm.providers.deepseek import DeepSeekError
from app.modules.hypothesis import HypothesisModule
from app.integrations.qlib.feature_catalog import feature_guidance, available_fields
from app.integrations.qlib.expressions import validate_expression, UnsafeExpression, SUPPORTED_OPERATORS, WINDOW_SIGNATURES
from app.integrations.qlib.labels import LabelHorizon, label_description
from app.integrations.qlib.preparation import canonical, label_base, label_matches_horizon
from app.modules.hypothesis.settings_llm import parse_experiment_settings
from app.modules.hypothesis.seed_arithmetic import check_seed_arithmetic, compile_seed_arithmetic


class HypothesisBlockedError(DeepSeekError):
    def __init__(self, message: str, reason: str | None = None):
        super().__init__(message)
        self.reason = reason


class BlockReason(Contract):
    reason: Literal['unsupported_operator', 'unsupported_feature', 'unsupported_label', 'unclear_hypothesis']
    detail: str = Field(min_length=1, max_length=500)


class BlockedHypothesis(Contract):
    blocked: BlockReason

class ParsedHypothesis(Contract):
    label_horizon_days: LabelHorizon | None = None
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

def requests_weekly_return(text: str) -> bool:
    """Guard an unambiguous forward weekly target when validating model output."""
    compact = re.sub(r'\s+', '', text)
    if re.search(r'不要|不看|改为|改成|而非|或者|改用|不再|放弃|次日收益|单日收益|[一1]个交易日的?收益', compact):
        return False
    return bool(re.search(r'(?:(?:接下来|未来|随后|之后)(?:的)?(?:[一1]周|[五5]个交易日)|下周)(?:的)?(?:(?:累计|平均|持有期)?收益|出现亏损时[，,]?平均跌幅)', compact))


def check_return_direction(expression: str, source_text: str) -> None:
    # For a plain trailing-gain ranking, reject the reciprocal that ranks losers first.
    inverse = re.fullmatch(r'Ref\(\$close,(\d+)\)/\$close-1(?:\.0+)?', re.sub(r'\s+', '', expression), re.I)
    if not inverse or '$' in source_text or any(word in source_text for word in ('倒数', '取反', '反向因子')):
        return
    days = int(inverse[1])
    if re.search(rf'(?:过去|近|最近)\s*{days}\s*(?:个交易日|天|日)(?:的|累计|累积)*涨幅(?:靠前|居前|最大|最高)', source_text):
        raise ValueError(f'过去 {days} 日涨幅排名应使用 $close / Ref($close, {days}) - 1，当前公式的分子分母颠倒。')


class LLMHypothesis(HypothesisModule):
    def __init__(self, gateway: LLMGateway):
        self.gateway = gateway
        self.source = getattr(getattr(gateway, 'provider', None), 'name', 'DeepSeek').upper()

    async def execute(self, input_data: HypothesisInput, context: ExecutionContext) -> HypothesisOutput:
        asset_type = input_data.context.get('asset_type', 'stock')
        prompt = Path(__file__).parents[2] / "llm" / "prompts" / "hypothesis_factors_full_ops.txt"
        user_input = input_data.context.get('user_input') or {}
        original = user_input.get('original_question') or input_data.research_request
        clarification = user_input.get('latest_clarification') or input_data.context.get('review_feedback') or ''
        source_text = original if not clarification else original + '\n' + clarification
        weekly = requests_weekly_return(clarification or original)
        # Missing market configuration cannot be repaired by asking the model for another proposal.
        registered = available_fields(asset_type)
        if not registered:
            raise HypothesisBlockedError('当前市场还没有登记可用行情字段。请先接入对应市场的数据包，再检查「可用字段」。',
                                         'unsupported_feature')
        if weekly and asset_type == 'future':
            raise HypothesisBlockedError('期货研究当前仅支持一个交易日的收益。请确认是否调整比较期。', 'unsupported_label')
        constrained = input_data.context.get('factor_constraints') or []
        if constrained:
            factors = [FactorSpecification.model_validate(item) for item in constrained]
            for factor in factors:
                if factor.implementation_type != 'QLIB_EXPRESSION' or not factor.qlib_expression:
                    raise DeepSeekError('下一轮因子缺少可执行的 Qlib 表达式')
                try:
                    validate_expression(factor.qlib_expression, asset_type)
                except (ValueError, UnsafeExpression):
                    raise DeepSeekError('下一轮因子表达式不符合安全限制') from None
                used = {field.lower() for field in re.findall(r'\$[A-Za-z_][A-Za-z0-9_]*', factor.qlib_expression)}
                if not used or used != {canonical(field, asset_type) for field in factor.required_fields}:
                    raise DeepSeekError('下一轮因子字段与表达式不一致')
            fields = sorted({field for factor in factors for field in factor.required_fields})
            horizon = (input_data.context.get('previous_settings') or {}).get('label_horizon_days', 1)
            return HypothesisOutput(
                hypothesis_id=context.iteration_id, hypothesis_description=input_data.research_request,
                detailed_explanation='沿用反思阶段提出并校验的因子表达式；结果仍需实验验证。',
                factor_specifications=factors, required_variables=fields,
                data_requirements=[DataRequirement(name=field, description='因子所需的已注册数据字段', frequency='日', source='本地 Qlib 数据') for field in fields] + [
                    DataRequirement(name='期货池列表' if asset_type == 'future' else '股票池列表', description='实验设置指定的期货池' if asset_type == 'future' else '实验设置指定的股票池', frequency='日', source='本地 Qlib 数据'),
                    DataRequirement(name='未来收益标签', description=label_description(horizon), frequency='日', source='由收盘价派生'),
                ],
                formulas=[FormulaDescription(factor_id=factor.factor_id, expression='Qlib: ' + factor.qlib_expression,
                                             variables={field: '因子使用的已注册数据字段' for field in factor.required_fields},
                                             explanation='直接展示反思阶段提出的完整 Qlib 表达式。') for factor in factors],
                expected_effect='待实验验证', assumptions=['沿用上一轮实验设置；因子表达式需通过数据与模型检查。'],
                rationale='使用反思阶段基于已观察结果提出的局部改进。', source=self.source,
                experiment_settings={'label_horizon_days': horizon} if horizon != 1 else {},
            )
        guidance = feature_guidance(asset_type)
        fields = ', '.join(sorted(registered))
        system = prompt.read_text(encoding="utf-8") + (f'\n当前可用字段：{fields}。以下是字段参考资料，缺失或无法确认的数据不可视为已验证：\n{guidance}' if guidance else '')
        system += '\n本次研究类型：' + ('期货普通合约，使用期货池与期货交易日历，不应要求股票指数成分或股票专用交易规则' if asset_type == 'future' else '股票') + '；仅可使用本次列出的字段。'
        # The hypothesis request must never contain the separate settings text.
        hypothesis_input = input_data.model_dump(mode="json", exclude={"experiment_settings_request"})
        if user_input:
            hypothesis_input['research_request'] = original
            interpretation = input_data.context.get('proposed_interpretation') or input_data.research_request
            if interpretation != original:
                hypothesis_input['proposed_interpretation'] = interpretation
        system += "\ncontext.user_input 是用户原话；proposed_interpretation 是提案的解读。解读里的公式与原话冲突时，按用户原话重新推导，最新的明确澄清优先。"
        system += "\n若用户只给出方向，请在已支持的数据与操作中选择合理、可证伪的一种定义，把自主选择的窗口、口径及其原因记入 assumptions。保留全部显式约束。缺少必要数据或没有忠实的可检验定义时才返回 blocked。"
        system += "\n允许的 Qlib 算子：" + ", ".join(sorted(SUPPORTED_OPERATORS)) + "。"
        system += '\n' + WINDOW_SIGNATURES
        system += ('\n完整窗口可用 FullMean(X,N)、FullStd(X,N)、FullSum(X,N)，任一天不有限则返回缺失，'
                   'FullStd 使用样本标准差。PositiveDiv(X,Y) 要求输入有限且 Y 严格为正，失败返回缺失。'
                   'IsFinite(X) 判断有限性，FiniteOrZero(X) 只在需要最终输出0时使用。'
                   '按原任务指定的口径选择这些算子，不替换明确要求的原生算子。')
        request = LLMRequest(request_id=str(uuid4()), run_id=context.run_id, module_name="hypothesis", model=model_id(), system_prompt=system, user_prompt=json.dumps(hypothesis_input, ensure_ascii=False), temperature=0.2)
        require_executable = True
        if require_executable:
            request.system_prompt += ("\n每轮因子必须提供完整、受支持的 QLIB_EXPRESSION，"
                                      "禁止 CUSTOM_PYTHON；条件与筛选只能使用允许的 Qlib 算子。"
                                      "不得自行改变已给出的因子定义。"
                                      "若用户在问题中提及基础对照因子或对照组基准特征（例如作为基础对照的 ROC10、ROC20、MA10、MA20 等），"
                                      "它们属于准备阶段的对照组配置（baseline_factor_ids），切勿放入 factor_specifications 或 formulas；"
                                      "factor_specifications 仅填写本轮待检验的新增实验因子。")
        if input_data.context.get('original_seed_task_id'):
            request.system_prompt += ('\n仅将你提交为用户原始定义的实现标为 submission_role="original_seed"。'
                                      '修正此前 Seed 实现时用 "seed_revision"，改变设计的候选用 "derived_candidate"。'
                                      '每次最多提交一个原始 Seed，身份不确定时省略该字段。')
        if input_data.context.get('validate_seed_arithmetic'):
            request.system_prompt += ('\n按原文实现完整窗口、分母正值及使用常数的约束。'
                                      '原文要求完整窗口时用 FullMean、FullStd、FullSum；'
                                      '原文要求分母严格为正时用 PositiveDiv；原文要求最终无效值为0时可用 FiniteOrZero。'
                                      '不要以极小常数替代分母有效性判断，也不要把缺失填充值加入中间序列。')
        request.system_prompt += (
            '\n如果原假设依赖缺失的特征、不支持的算子或标签，或无法确定关键计算口径，'
            '返回唯一字段 blocked，例如 {"blocked":{"reason":"unsupported_feature","detail":"缺少某个字段，无法计算某一步"}}。'
            'reason 可选 unsupported_operator、unsupported_feature、unsupported_label、unclear_hypothesis。'
            'detail 须指明缺失字段、算子、标签或待确认条件。可用白名单内算子等价展开的复杂逻辑必须翻译，不能仅因为复杂而拒绝。'
            '序列取负写 Mul(-1,X)；负数常量可直接写 -1。')
        request.system_prompt += '\n在 data_requirements 中将目标统一命名为「未来收益标签」，在 description 中写明持有期和收盘价区间。'
        for attempt in range(3 if require_executable else 1):
            response = await self.gateway.generate(request)
            try:
                if 'blocked' in response.response:
                    blocked = BlockedHypothesis.model_validate(response.response).blocked
                    if (attempt == 0 and blocked.reason == 'unsupported_operator'
                            and re.search(r'前\s*\d+%|五分之一|分组', source_text)
                            and re.search(r'横截面|截面排名|跨股票', blocked.detail)):
                        raise ValueError('请分别核对单个标的的原始分数与同日分组的比较规则。若单标的信号可计算，'
                                         '生成该表达式并保留评价条件；若信号本身必须使用不支持的算子，仍返回 blocked。')
                    raise HypothesisBlockedError(blocked.detail, blocked.reason)
                parsed = ParsedHypothesis.model_validate(response.response)
                if require_executable:
                    for factor in parsed.factor_specifications:
                        if factor.implementation_type == "CUSTOM_PYTHON" and not factor.qlib_expression:
                            formula = next((f for f in parsed.formulas if f.factor_id == factor.factor_id), None)
                            match = re.fullmatch(r"\s*[^=]+?\s*=\s*\\frac\s*\{P_\{?t\}?\}\s*\{P_\{t\s*-\s*(\d+)\}\}\s*-\s*1\s*", formula.expression) if formula else None
                            if match and int(match.group(1)) == factor.lookback_window and set(factor.required_fields) == {"$close"} and "收盘价" in formula.variables.get("P_t", "") and "收盘价" in formula.variables.get(f"P_{{t-{int(match.group(1))}}}", ""):
                                factor.implementation_type = "QLIB_EXPRESSION"
                                factor.expression_type = "qlib"
                                factor.qlib_expression = f"$close / Ref($close, {int(match.group(1))}) - 1"
                                parsed.assumptions.append("根据明确的收盘价动量公式映射为 Qlib 表达式，训练前仍需验证：" + factor.factor_name)
                        if factor.implementation_type != "QLIB_EXPRESSION" or not factor.qlib_expression:
                            raise ValueError("因子缺少可执行表达式")
                        check_return_direction(factor.qlib_expression, source_text)
                        validate_expression(factor.qlib_expression, asset_type)
                        if input_data.context.get('validate_seed_arithmetic'):
                            normalized = compile_seed_arithmetic(factor.qlib_expression, original)
                            validate_expression(normalized, asset_type)
                            check_seed_arithmetic(normalized, original)
                            if normalized != factor.qlib_expression:
                                parsed.assumptions.append(f'{factor.factor_name} 按冻结原文应用数值约束，严格算术使用双精度。')
                                factor.qlib_expression = normalized
                        declared = {canonical(field, asset_type) for field in factor.required_fields}
                        used = {field.lower() for field in re.findall(r"\$[A-Za-z_][A-Za-z0-9_]*", factor.qlib_expression)}
                        if not declared or not declared.issubset(available_fields(asset_type)) or declared != used:
                            raise ValueError("因子字段必须是注册 Feature 且与表达式一致")
                if weekly:
                    if parsed.label_horizon_days == 1:
                        raise ValueError('用户明确要求比较接下来一周，请按五个交易日生成目标并核对数据需求。')
                    parsed.label_horizon_days = 5
                horizon = parsed.label_horizon_days or 1
                if horizon == 5 and asset_type == 'future':
                    raise HypothesisBlockedError('期货研究当前支持一个交易日的收益，不能用它检验五日收益。', 'unsupported_label')
                for requirement in parsed.data_requirements:
                    if label_base(requirement.name) and not label_matches_horizon(requirement.name, requirement.description, horizon):
                        raise ValueError(f'「{requirement.name}」与本轮选择的{label_description(horizon)}不一致。'
                                         '根据用户原话同时修正 label_horizon_days 和标签描述。')
                break
            except (ValidationError, ValueError) as exc:
                if isinstance(exc, ValidationError):
                    detail = '、'.join('.'.join(map(str, error['loc'])) + ' ' + error['msg'] for error in exc.errors()[:4])
                    summary = '研究假设格式未通过校验。'
                else:
                    detail = str(exc)
                    summary = '研究假设内容未通过校验。'
                if attempt == 2:
                    raise HypothesisBlockedError(summary + detail[:500]) from None
                request.system_prompt += f'\n上次校验失败：{detail[:500]}。请重新生成方案，保留原始计算口径。'
        settings = await parse_experiment_settings(self.gateway, input_data.experiment_settings_request, context,
                                                   asset_type=asset_type)
        configured = settings['experiment_settings'].get('label_horizon_days')
        if parsed.label_horizon_days and configured and configured != parsed.label_horizon_days:
            raise HypothesisBlockedError('研究问题和实验设置选择了不同的收益期限。请确认本轮比较一个还是五个交易日。', 'unclear_hypothesis')
        if parsed.label_horizon_days:
            settings['experiment_settings']['label_horizon_days'] = parsed.label_horizon_days
        elif configured == 5:
            for requirement in parsed.data_requirements:
                if label_base(requirement.name):
                    requirement.name = '未来收益标签'
                    requirement.description = label_description(configured)
        # Ignore unrelated experiment settings returned in the hypothesis-only response.
        data = parsed.model_dump(exclude={"label_horizon_days", "experiment_settings", "model_interpretation", "data_interpretation"})
        return HypothesisOutput(hypothesis_id=context.iteration_id, **data, **settings, source=self.source)
