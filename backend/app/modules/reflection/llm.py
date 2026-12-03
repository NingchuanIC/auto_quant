import ast
import json
import re
from uuid import uuid4

from pydantic import Field, ValidationError, ValidationInfo, field_validator, model_validator
from app.contracts.base import Contract, ExecutionContext
from app.modules.reflection.contracts import RegisteredReflectionInput, ReflectionInput, ReflectionMode, ReflectionOutput
from app.modules.reflection import ReflectionModule
from app.llm.gateway import LLMGateway, LLMRequest
from app.llm.settings import model_id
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


def infer_lookback_window(expression: str, fallback: int | None = None) -> int:
    windows = [
        arg.value
        for node in ast.walk(expression_tree(expression))
        if isinstance(node, ast.Call)
        for arg in node.args[1:]
        if isinstance(arg, ast.Constant) and type(arg.value) is int and arg.value > 0
    ]
    if windows:
        return max(windows)
    return fallback if fallback is not None else 0


class FactorPrompt(Contract):
    factor_name: str = Field(min_length=1, max_length=120)
    description: str = Field(min_length=1)
    qlib_expression: str = Field(min_length=1)
    lookback_window: int | None = Field(default=None, ge=0)
    required_fields: list[str] = Field(min_length=1)

    @field_validator('factor_name')
    @classmethod
    def nonblank_name(cls, value):
        if not value.strip(): raise ValueError('因子名称不能为空')
        return value.strip()

    @field_validator('required_fields', mode='before')
    @classmethod
    def normalize_required_fields(cls, value):
        if not isinstance(value, list):
            return value
        normalized: list[str] = []
        for item in value:
            if not isinstance(item, str):
                return value
            cleaned = item.strip().lower()
            if not cleaned:
                continue
            if not cleaned.startswith('$'):
                cleaned = '$' + cleaned
            if cleaned not in normalized:
                normalized.append(cleaned)
        return normalized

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


class Assessment(Observation):
    evidence_summary: str = Field(min_length=1)
    limitations: list[str]
    rationale: str = Field(min_length=1)

    @field_validator('limitations', mode='before')
    @classmethod
    def normalize_limitations(cls, value):
        if isinstance(value, str):
            return [value.strip()] if value.strip() else []
        return value


class ReflectionChoice(Assessment):
    disposition: ReflectionMode


class Proposal(Contract):
    original_factor_id: str = Field(min_length=1)
    factor_prompt: FactorPrompt
    rationale: str = Field(min_length=1)


class LLMReflection(ReflectionModule):
    def __init__(self, gateway: LLMGateway, *, isolate_holdout=False):
        self.gateway = gateway
        self.isolate_holdout = isolate_holdout

    async def execute(self, input_data: ReflectionInput, context: ExecutionContext) -> ReflectionOutput:
        baseline = input_data.experiment_settings.get('baseline_factors')
        baseline_names = [f['name'] for f in baseline] if baseline is not None else None
        evidence = {'hypothesis_description': input_data.hypothesis.hypothesis_description if input_data.hypothesis else None,
                    'group_definitions': {'control': '使用本轮选择的对照因子，不包含本轮实验新增因子',
                                          'experiment': '相同对照因子加本轮新因子'},
                    'control_factors': baseline_names,
                    'groups': input_data.evaluation.groups if input_data.evaluation else [],
                    'metadata': input_data.evaluation.metadata if input_data.evaluation else {},
                    'warnings': input_data.evaluation.warnings if input_data.evaluation else []}
        if self.isolate_holdout:
            evidence['validation_diagnostics'] = input_data.experiment_history
        observation_system = ('你是量化研究助手。只观察给出的本轮实验组与对照组信号分析和回测结果，'
                              'control 对照组使用本轮选择的对照因子，不包含本轮实验新增因子；experiment 实验组是在相同对照因子上加入本轮新因子。'
                              '对照组不是上一轮、不是旧参数因子，也不是之前某个版本的因子；这里未提供跨轮比较数据，禁止声称跨轮结果。'
                              '比较实际提供的指标，说明支持或不支持假设的观察及数据局限。'
                              '不要推断未提供的结果、因果或提出新方案。仅返回 JSON：'
                              '{"hypothesis_assessment":"基于结果的观察与验证结论"}。')
        if input_data.evaluation is None:
            observation_system += '本次只有验证集诊断。尚未执行测试期回测，不能推断其收益或风险。'
        if input_data.experiment_settings.get('asset_type') == 'future':
            observation_system += '这是期货信号收益研究性模拟，不是实际交易回测；不得声称已考虑成本、换月、保证金或实盘可交易性。'
        async def ask(system, payload, schema):
            for attempt in range(3):
                request = LLMRequest(request_id=str(uuid4()), run_id=context.run_id, module_name='reflection',
                                     model=model_id(), system_prompt=system,
                                     user_prompt=json.dumps(payload, ensure_ascii=False), temperature=0.2)
                response = await self.gateway.generate(request)
                try:
                    result = schema.model_validate(response.response, context={'asset_type': input_data.experiment_settings.get('asset_type', 'stock')})
                    explanation = getattr(result, 'hypothesis_assessment', None) or getattr(result, 'rationale', '')
                    if CROSS_ROUND_COMPARISON.search(explanation):
                        raise ValueError('未提供跨轮对照结果')
                    return result
                except (ValidationError, ValueError) as err:
                    if attempt == 2: raise DeepSeekError('DeepSeek 多次返回的研究分析格式无效，请重试') from None
                    detail = str(err).splitlines()[0][:160]
                    system += f'\n上次输出格式错误或声称了没有提供证据的跨轮比较（{detail}）；仅使用本轮实验组与基础对照组数据，严格按要求返回 JSON 对象。'
        registered = isinstance(input_data, RegisteredReflectionInput)
        if registered:
            evidence['review_request'] = input_data.review_request
            evidence['mode'] = input_data.mode
            if input_data.aggregate_sections:
                evidence['aggregate_sections'] = input_data.aggregate_sections
            evidence['test_measurements'] = input_data.test_measurements
            if input_data.evaluation is None:
                evidence.pop('group_definitions')
                evidence.pop('control_factors')
            schema = Assessment if input_data.mode else ReflectionChoice
            observation_system = (
                '你是量化研究评审负责人。请全程使用专业、清晰的简体中文撰写所有分析、证据摘要、局限性与理由字段（禁止输出英文段落）；'
                'control 对照组使用本轮基础对照因子（不含本轮新增实验因子），experiment 实验组在相同对照因子上加入本轮新因子；'
                '仅使用所提供的本轮指标与验证期诊断，禁止编造未提供的跨轮结果。'
                '依据本次任务与所提供的证据返回符合下列契约的 JSON。\n'
                + json.dumps(schema.model_json_schema(), ensure_ascii=False)
            )
            observation = await ask(observation_system, evidence, schema)
            disposition = input_data.mode or observation.disposition
            if disposition == 'assessment_only':
                return ReflectionOutput(**observation.model_dump(exclude={'disposition'}), proposed_improvements=[],
                                        proposed_next_hypothesis='', next_factor_specifications=[], decision='ASSESSMENT_ONLY')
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
                   'groups': input_data.evaluation.groups if input_data.evaluation else []}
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
        prior_asts: set[str] = set()
        if self.isolate_holdout:
            # The next experiment can use validation diagnostics, never the observed test returns
            # or a model-generated summary of those returns.
            payload.pop('hypothesis_assessment')
            payload.pop('groups')
            payload['validation_diagnostics'] = input_data.experiment_history
            prior_exprs = getattr(input_data, 'prior_expressions', None) or []
            if prior_exprs:
                payload['prior_expressions'] = prior_exprs
                for expr in prior_exprs:
                    try:
                        prior_asts.add(ast.dump(expression_tree(expr)))
                    except Exception:
                        pass
            system = ('你是量化因子研究负责人。提出一项可证伪、可执行的下一轮实验。只参考给出的原始因子及验证期诊断。'
                      '没有验证期证据时，仅依据原因子的经济机制提出探索性变体，标明仍待验证。'
                      '在相同已知字段中选择一个原因子，写出一个不同的 Qlib 表达式（且不得与 prior_expressions 中任何历史轮次已测过的表达式重复）。'
                      '可以调整窗口、组合历史变换或改进归一化。'
                      '将可检验的变化和保持固定的条件写入 rationale。禁止声称未提供的测试表现或实盘收益。'
                      '不得使用未来数据。Qlib 算子范围：' + ', '.join(sorted(SUPPORTED_OPERATORS)) +
                      '。仅返回 JSON 对象：{"original_factor_id":"原因子factor_id","factor_prompt":'
                      '{"factor_name":"与新表达式一致的因子名称","description":"改进后的因子含义","qlib_expression":"完整Qlib表达式",'
                      '"required_fields":["$字段名"],"lookback_window":20},"rationale":"依据及保持固定的条件"}。')
        def resolve_base_factor(factor_id: str):
            exact = factors.get(factor_id)
            if exact or not self.isolate_holdout:
                return exact
            lowered = factor_id.strip().lower()
            for item in factors.values():
                if item.factor_id.lower() == lowered or item.factor_name.strip().lower() == lowered:
                    return item
            return next(iter(factors.values())) if len(factors) == 1 else None

        resolved_lookback: int | None = None
        for attempt in range(3):
            proposal = await ask(system, payload, Proposal)
            base = resolve_base_factor(proposal.original_factor_id)
            candidate = proposal.factor_prompt
            if base:
                original_fields = {x.lower() for x in FIELD.findall(base.qlib_expression)}
                if self.isolate_holdout:
                    cand_ast = ast.dump(expression_tree(candidate.qlib_expression))
                    changed = cand_ast != ast.dump(expression_tree(base.qlib_expression)) and cand_ast not in prior_asts
                    resolved_lookback = candidate.lookback_window if candidate.lookback_window is not None else infer_lookback_window(candidate.qlib_expression, base.lookback_window)
                    allowed = changed and resolved_lookback is not None and set(candidate.required_fields) <= original_fields
                else:
                    resolved_lookback = candidate.lookback_window
                    allowed = set(candidate.required_fields) == original_fields and is_small_change(base.qlib_expression, candidate.qlib_expression)
                if allowed and not name_retains_removed_number(candidate.factor_name, base.qlib_expression, candidate.qlib_expression):
                    break
            system += ('\n请选取本轮真实因子 ID，使用其已有字段并写出与当前及 prior_expressions 历史轮次均不同的新表达式，确保因子名称不保留已移除的旧周期数字且 lookback_window 与新表达式一致。' if self.isolate_holdout else
                       '\n上次方案未实际修改、超出局部改动范围或名称保留了已修改的旧数字；必须且只能调整一个常数或运算符，名称应与新表达式一致。')
        else:
            raise DeepSeekError('未能生成通过字段、表达式及名称校验的下一轮因子方案' if self.isolate_holdout else
                                'DeepSeek 未能生成使用原字段且恰好修改一处的局部因子方案')
        next_factor = base.model_copy(update={'factor_name': candidate.factor_name, 'description': candidate.description,
                                               'qlib_expression': candidate.qlib_expression,
                                               'required_fields': candidate.required_fields,
                                               'lookback_window': resolved_lookback if resolved_lookback is not None else base.lookback_window})
        return ReflectionOutput(
            evidence_summary=observation.evidence_summary if registered else '',
            hypothesis_assessment=observation.hypothesis_assessment,
            limitations=observation.limitations if registered else [], proposed_improvements=[],
            proposed_next_hypothesis=f'新因子名称：{candidate.factor_name}\n新因子详细要求：{candidate.description}\nQlib表达式：{candidate.qlib_expression}\n所需注册Feature：{", ".join(candidate.required_fields)}',
            proposed_next_experiment_settings='', next_factor_specifications=[next_factor],
            decision='PROPOSE_FOLLOWUP' if registered else 'REVIEW',
            rationale=f'{observation.rationale}\n\n{proposal.rationale}' if registered else proposal.rationale,
        )
