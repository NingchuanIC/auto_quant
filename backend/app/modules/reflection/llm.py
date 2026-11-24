import ast
import json
import re
from typing import Literal
from uuid import uuid4

from pydantic import Field, ValidationError, ValidationInfo, field_validator, model_validator
from app.contracts.base import Contract, ExecutionContext
from app.modules.reflection.contracts import ReflectionInput, ReflectionOutput
from app.modules.reflection import ReflectionModule
from app.llm.gateway import LLMGateway, LLMRequest
from app.llm.providers.deepseek import DeepSeekError
from app.integrations.qlib.feature_catalog import available_fields
from app.integrations.qlib.expressions import validate_expression, SUPPORTED_OPERATORS

FIELD = re.compile(r"\$[A-Za-z_][A-Za-z0-9_]*")
CROSS_ROUND_COMPARISON = re.compile(
    r'(?:滞后|窗口)\s*\d+\s*(?:日|天)[^。；;\n]{0,20}'
    r'(?:较|相比|相较|对比|优于|低于|好于|高于)[^。；;\n]{0,20}'
    r'(?:滞后|窗口)\s*\d+\s*(?:日|天)'
)


def expression_tree(expression):
    return ast.parse(FIELD.sub(lambda m: 'FIELD_' + m.group()[1:].lower(), expression.strip()), mode='eval')


def is_small_change(original, candidate):
    """Require exactly one bounded numeric or arithmetic/comparison operator edit."""
    before, after = expression_tree(original), expression_tree(candidate)
    changes = []
    operator_types = (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Gt, ast.GtE, ast.Lt, ast.LtE, ast.Eq, ast.NotEq)
    pairs = ({'Gt', 'Ge', 'Lt', 'Le', 'Eq', 'Ne'}, {'Add', 'Sub', 'Mul', 'Div'})

    def walk(a, b):
        if type(a) is not type(b):
            if isinstance(a, operator_types) and isinstance(b, operator_types):
                changes.append(True); return
            changes.append(False); return
        if isinstance(a, ast.Constant):
            if a.value != b.value:
                valid = type(a.value) in (int, float) and type(b.value) in (int, float)
                changes.append(valid and abs(b.value - a.value) <= max(1, abs(a.value) * .5))
            return
        if isinstance(a, ast.Name) and a.id != b.id:
            changes.append(any(a.id in group and b.id in group for group in pairs)); return
        if isinstance(a, ast.AST):
            for name in a._fields:
                walk(getattr(a, name), getattr(b, name))
        elif isinstance(a, list):
            if len(a) != len(b): changes.append(False); return
            for x, y in zip(a, b): walk(x, y)
        elif a != b:
            changes.append(False)

    walk(before, after)
    return len(changes) == 1 and all(changes)


def name_retains_removed_number(name, original, candidate):
    """Reject a displayed old parameter when it disappeared from the new expression."""
    def numbers(expression):
        return {node.value for node in ast.walk(expression_tree(expression))
                if isinstance(node, ast.Constant) and type(node.value) is int}
    removed = numbers(original) - numbers(candidate)
    return any(re.search(rf'(?<!\d){re.escape(str(value))}(?!\d)', name) for value in removed)


class FactorPrompt(Contract):
    factor_name: str = Field(min_length=1, max_length=120)
    description: str = Field(min_length=1)
    qlib_expression: str = Field(min_length=1)
    required_fields: list[str] = Field(min_length=1)

    @field_validator('factor_name')
    @classmethod
    def nonblank_name(cls, value):
        if not value.strip(): raise ValueError('因子名称不能为空')
        return value.strip()

    @model_validator(mode='after')
    def check_expression(self, info: ValidationInfo):
        asset_type = (info.context or {}).get('asset_type', 'stock')
        validate_expression(self.qlib_expression, asset_type)
        used = {field.lower() for field in FIELD.findall(self.qlib_expression)}
        if set(self.required_fields) != used or not used.issubset(available_fields(asset_type)):
            raise ValueError('新因子声明字段必须与表达式中的已注册 Feature 一致')
        return self


class Observation(Contract):
    hypothesis_assessment: str = Field(min_length=1)


class RiskDecision(Observation):
    decision: Literal['END', 'RECHECK_WINDOW', 'NEW_FACTOR']
    rationale: str = Field(min_length=1)
    evidence_field: Literal['periods', 'interval', 'triggers', 'gaps', 'status']
    validation_target: str = ''

    @model_validator(mode='after')
    def check_evidence(self, info: ValidationInfo):
        if not info.context['risk_evidence'].get(self.evidence_field) or not self.rationale.strip():
            raise ValueError('决定须引用报告中已有的证据并说明理由')
        if (self.decision != 'END') != bool(self.validation_target.strip()):
            raise ValueError('继续研究须说明下一轮待检验的问题，结束时留空')
        return self


class Proposal(Contract):
    original_factor_id: str = Field(min_length=1)
    factor_prompt: FactorPrompt
    rationale: str = Field(min_length=1)


class LLMReflection(ReflectionModule):
    def __init__(self, gateway: LLMGateway):
        self.gateway = gateway

    async def execute(self, input_data: ReflectionInput, context: ExecutionContext) -> ReflectionOutput:
        baseline = input_data.experiment_settings.get('baseline_factors')
        baseline_names = [f['name'] for f in baseline] if baseline is not None else None
        evidence = {'hypothesis_description': input_data.hypothesis.hypothesis_description if input_data.hypothesis else None,
                    'group_definitions': {'control': '使用本轮选择的对照因子，不包含本轮实验新增因子',
                                          'experiment': '相同对照因子加本轮新因子'},
                    'control_factors': baseline_names,
                    'groups': input_data.evaluation.groups,
                    'metadata': input_data.evaluation.metadata,
                    'warnings': input_data.evaluation.warnings}
        observation_system = ('你是量化研究助手。只观察给出的本轮实验组与对照组信号分析和回测结果，'
                              'control 对照组使用本轮选择的对照因子，不包含本轮实验新增因子；experiment 实验组是在相同对照因子上加入本轮新因子。'
                              '对照组不是上一轮、不是旧参数因子，也不是之前某个版本的因子；这里未提供跨轮比较数据，禁止声称跨轮结果。'
                              '比较实际提供的指标，说明支持或不支持假设的观察及数据局限。'
                              '不要推断未提供的结果、因果或提出新方案。仅返回 JSON：'
                              '{"hypothesis_assessment":"基于结果的观察与验证结论"}。')
        if 'analysis_report' in input_data.evaluation.metadata:
            observation_system += '依据 analysis_report 的发现与结论边界进行反思；基础检查或诊断证据不足时须明确缺口。'
        diagnosis = input_data.evaluation.metadata.get('overfitting_diagnosis')
        if diagnosis:
            observation_system += '结合本轮 overfitting_diagnosis 的区间结论、证据边界和因子组合范围进行反思。'
        if input_data.experiment_settings.get('asset_type') == 'future':
            observation_system += '这是期货信号收益研究性模拟，不是实际交易回测；不得声称已考虑成本、换月、保证金或实盘可交易性。'
        report = input_data.evaluation.metadata.get('analysis_report') or {}
        risk = report.get('risk_evidence')
        async def ask(system, payload, schema):
            for attempt in range(3):
                request = LLMRequest(request_id=str(uuid4()), run_id=context.run_id, module_name='reflection',
                                     model='deepseek-flash', system_prompt=system,
                                     user_prompt=json.dumps(payload, ensure_ascii=False), temperature=0.2)
                response = await self.gateway.generate(request)
                try:
                    result = schema.model_validate(response.response, context={'asset_type': input_data.experiment_settings.get('asset_type', 'stock'), 'risk_evidence': risk})
                    explanation = getattr(result, 'hypothesis_assessment', None) or getattr(result, 'rationale', '')
                    if CROSS_ROUND_COMPARISON.search(explanation):
                        raise ValueError('未提供跨轮对照结果')
                    return result
                except (ValidationError, ValueError):
                    if attempt == 2: raise DeepSeekError('DeepSeek 多次返回的研究分析格式无效，请重试') from None
                    system += '\n上次输出格式错误或声称了没有提供证据的跨轮比较；仅使用本轮实验组与基础对照组数据。'
        decision = None
        evidence_summary = ''
        if risk is not None:
            instruction = ('你是本轮研究反思负责人。根据 analysis_report.risk_evidence、两组回测指标和报告边界做决定。'
                           '区间包含零时保留验证期正向增益尚未确认的结论。收益触发与排名证据分开解释。'
                           '返回 JSON：hypothesis_assessment、decision、rationale、evidence_field、validation_target。'
                           'decision 三选一：END 结束研究；RECHECK_WINDOW 在不同开发窗口保持整组公式复核；'
                           'NEW_FACTOR 提出具体的局部新因子假设。rationale 说明所引证据如何支持决定。'
                           'evidence_field 选择实际有值的 periods、interval、triggers、gaps 或 status。'
                           '继续时 validation_target 明确下一轮要验证什么，结束时留空。数值用报告原值。')
            decision = await ask(instruction, evidence, RiskDecision)
            observation = decision
            evidence_summary = f"来源评估 {risk['evaluation_id']}"
            if risk['diagnosis_id']:
                evidence_summary += f"，诊断 {risk['diagnosis_id']}"
            for split, label in [('train', '训练期'), ('validation', '验证期')]:
                gain = (risk['periods'].get(split) or {}).get('mean_gain')
                if gain is not None:
                    evidence_summary += f'。{label}平均增益 {gain:+.4f}'
            ci = risk['interval']
            if ci and ci['lower'] is not None and ci['upper'] is not None:
                evidence_summary += f"。验证期 {ci['config']['confidence']:.0%} 区间 [{ci['lower']:+.4f}, {ci['upper']:+.4f}]"
            if risk['conclusion']:
                evidence_summary += '。' + risk['conclusion']
            if decision.decision != 'NEW_FACTOR':
                recheck = decision.decision == 'RECHECK_WINDOW'
                return ReflectionOutput(
                    evidence_summary=evidence_summary, hypothesis_assessment=decision.hypothesis_assessment,
                    decision=decision.decision, rationale=decision.rationale, evidence_field=decision.evidence_field,
                    validation_target=decision.validation_target,
                    proposed_next_hypothesis=('保持原公式，在另一个开发验证窗口复核：' + decision.validation_target) if recheck else '',
                    next_factor_specifications=input_data.factors if recheck else [], limitations=[], proposed_improvements=[])
        else:
            observation = await ask(observation_system, evidence, Observation)
        factors = {f.factor_id: f for f in input_data.factors if f.qlib_expression}
        if not factors: raise DeepSeekError('缺少本轮可执行的新因子，无法提出局部改进')
        # Only the actual factor fields are included. No feature catalog or experiment settings.
        payload = {'group_definitions': {'control': '本轮选择的对照因子；不是上一轮实验组或旧参数版本',
                                         'experiment': '相同对照因子加本轮所列新因子'},
                   'factors': [{'factor_id': f.factor_id, 'factor_name': f.factor_name,
                                'qlib_expression': f.qlib_expression,
                                'required_fields': sorted({x.lower() for x in FIELD.findall(f.qlib_expression)})}
                               for f in factors.values()],
                   'hypothesis_assessment': observation.hypothesis_assessment,
                   'groups': input_data.evaluation.groups}
        if decision:
            payload.update(risk_evidence=risk, validation_target=decision.validation_target, decision_reason=decision.rationale)
        if diagnosis:
            payload['diagnosis_reference'] = {'artifact_id': diagnosis['artifact_id'], 'findings': diagnosis['findings'],
                                              'next_step': diagnosis['next_step']}
        system = ('你是量化因子研究助手。结合本轮验证观察与实验结果，在所给新因子中选择一个做局部改进，'
                  'control 是不含本轮新增因子的对照组，experiment 是在相同对照因子上加入当前新因子的实验组；两组不是当前参数与旧参数的对比。'
                  '没有给出上一轮结果，不得声称不同轮次、不同窗口或不同版本之间已有表现差异，也不能把对照组标为旧因子。'
                  '必须改变原表达式中的恰好一处数值常数或一处算术/比较运算符，不能保持原表达式不变；'
                  '其他结构、字段和表达式写法保持不变，数值变化应小幅，不得新增字段、函数或大幅改变逻辑。'
                  '若证据不足以确定哪处最佳，选择一个小幅调整作为待验证假设，并明确说明不确定性，不得声称改动已被验证。'
                  '禁止提出模型、股票池、训练日期或实验设置。使用原因子中已有的字段，不能引用未来数据；'
                  '可用 Qlib 算子：' + ', '.join(sorted(SUPPORTED_OPERATORS)) + '。'
                  'Qlib Greater/Less 是数值极值而非比较；TResample 不可用。'
                  '为改进后的表达式提供准确简洁的因子名称，名称中的周期、数值和运算含义必须与新表达式一致；不要保留已被修改的旧参数。'
                  '根据实际结果说明改动位置与原因，不能编造因子单独贡献或结果。仅返回 JSON：'
                  '{"original_factor_id":"原因子ID","factor_prompt":{"factor_name":"符合新表达式的因子名称","description":"改进后的因子含义",'
                  '"qlib_expression":"完整Qlib表达式","required_fields":["表达式字段"]},"rationale":"依据及原因"}。')
        for attempt in range(3):
            proposal = await ask(system, payload, Proposal)
            base = factors.get(proposal.original_factor_id)
            candidate = proposal.factor_prompt
            if (base and set(candidate.required_fields) == {x.lower() for x in FIELD.findall(base.qlib_expression)}
                    and is_small_change(base.qlib_expression, candidate.qlib_expression)
                    and not name_retains_removed_number(candidate.factor_name, base.qlib_expression, candidate.qlib_expression)):
                break
            system += '\n上次方案未实际修改、超出局部改动范围或名称保留了已修改的旧数字；必须且只能调整一个常数或运算符，名称应与新表达式一致。'
        else:
            raise DeepSeekError('DeepSeek 未能生成使用原字段且恰好修改一处的局部因子方案')
        next_factor = base.model_copy(update={'factor_name': candidate.factor_name, 'description': candidate.description,
                                               'qlib_expression': candidate.qlib_expression,
                                               'required_fields': candidate.required_fields})
        return ReflectionOutput(
            evidence_summary=evidence_summary, hypothesis_assessment=observation.hypothesis_assessment,
            limitations=[], proposed_improvements=[],
            proposed_next_hypothesis=f'新因子名称：{candidate.factor_name}\n新因子详细要求：{candidate.description}\nQlib表达式：{candidate.qlib_expression}\n所需注册Feature：{", ".join(candidate.required_fields)}',
            proposed_next_experiment_settings='', next_factor_specifications=[next_factor],
            decision='NEW_FACTOR' if decision else 'REVIEW', evidence_field=decision.evidence_field if decision else '',
            validation_target=decision.validation_target if decision else '',
            rationale=(decision.rationale + ' ' + proposal.rationale) if decision else proposal.rationale,
        )
