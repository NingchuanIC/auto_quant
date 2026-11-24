"""Interpret a triggered development check. Numerical fields are owned by Python."""
import asyncio
import json
import math
import re
from typing import Literal
from uuid import uuid4


from app.contracts.base import Contract
from app.llm.gateway import LLMRequest
from .block_bootstrap import BootstrapConfig, GainInterval, paired_gain_interval
from .contracts import ResearchError, ShortText


INSTRUCTIONS = (
    '你是 AutoQuant 的过拟合风险诊断助手。读取本轮触发原因、训练期和验证期增益、有效天数以及 Python 工具返回的区间。'
    '说明训练期改善在验证期保留了多少，哪些结论有数据支持，下一轮最值得验证什么。区间跨零时，写明不足以确认验证期有正向增益。'
    '只有结合训练期的表现，才能提示过拟合迹象。如果触发原因是回测收益异常，而工具只检查了排名成绩，请明确收益异常的原因仍待核验。'
    '证据不足时直接说明。所有数值引用工具产物。'
)
Reading = Literal['positive', 'includes_zero', 'negative', 'insufficient']
FINDINGS = {
    'positive': '区间整体高于零，支持本轮组合在该验证期的平均排名增益为正。',
    'includes_zero': '区间包含零，不足以确认验证期有正向增益。',
    'negative': '区间整体低于零，支持本轮组合在该验证期的平均排名增益为负。',
    'insufficient': '证据不足，无法判断验证期平均排名增益的方向。',
}


class DiagnosisInput(Contract):
    evaluation_id: str
    experiment_id: str
    basic_check: dict
    factor_ids: list[str]
    config: BootstrapConfig


class Interpretation(Contract):
    reading: Reading
    risk_interpretation: ShortText
    next_step: ShortText


class DiagnosisOutput(Contract):
    evaluation_id: str
    experiment_id: str
    daily_rank_ic_sha256: str
    triggers: list[dict]
    periods: dict
    evaluation_window: dict
    thresholds: dict
    absolute_gain_change: float | None
    cumulative_returns: dict
    factor_ids: list[str]
    scope: str = '本轮新增因子组合的整体增益'
    interval: GainInterval
    reading: Reading
    evidence_sufficient_for_interval: bool
    possible_overfitting: bool
    return_anomaly_unverified: bool
    findings: list[str]
    risk_interpretation: str
    next_step: str


def validate_interpretation(draft, reading, possible, return_trigger, factor_ids):
    if draft.reading != reading or re.search(r'[\d%％]|百分之', draft.risk_interpretation + draft.next_step):
        raise ValueError('结论或数值引用与工具产物不符')
    text = draft.risk_interpretation
    verbs = r'(?:确认|证明|证实|表明|支持|确定|判断)'
    claims = re.sub(r'(?:不足以|无法|不能|未能|尚未|没有|不)(?:据此)?' + verbs, '未定', text)
    if (not possible and '过拟合' in text) or re.search(verbs + r'(?:了|存在|发生)?过拟合', claims):
        raise ValueError('过拟合判断超出证据范围')
    if reading != 'positive' and re.search(verbs + r'[^，。；]{0,12}(?:正向增益|增益为正|稳定正增益)', claims):
        raise ValueError('正向增益判断超出区间证据')
    if reading != 'negative' and re.search(verbs + r'[^，。；]{0,12}(?:负向增益|增益为负)', claims):
        raise ValueError('负向增益判断超出区间证据')
    if len(factor_ids) > 1:
        individual = '|'.join(re.escape(f) for f in factor_ids)
        if re.search(r'(?:归因于|来自|完全由|主要由)(?:单个|某个|单一|' + individual + ')', claims):
            raise ValueError('本轮组合实验不能归因到单个因子')
    if return_trigger and re.search(r'(?:收益异常|异常收益)(?:是)?(?:由|源于|归因于|来自)', text):
        raise ValueError('排名工具无法确定异常收益的原因')


async def diagnose(inp, daily, gateway, context):
    check = inp.basic_check
    if check['status'] != 'needs_diagnosis' or not check['triggers'] or check['evaluation_window']['split'] != 'validation':
        raise ResearchError('INCOMPATIBLE_ARTIFACT', '诊断需要本轮已触发异常的验证期基础检查')
    if (daily['status'] != 'available' or daily['experiment_artifact_id'] != inp.experiment_id
            or check['experiment_artifact_id'] != inp.experiment_id
            or daily['sha256'] != check['daily_rank_ic_sha256']):
        raise ResearchError('INCOMPATIBLE_ARTIFACT', '逐日增益与基础检查的来源或摘要不符')
    interval = await asyncio.to_thread(paired_gain_interval, daily['rows'], check['thresholds'], inp.config)
    train, valid = (check['periods'][key] for key in ('train', 'validation'))
    train_gain, valid_gain = train['mean_gain'], valid['mean_gain']
    if not interval.reason and (interval.valid_days != valid['valid_days'] or valid_gain is None
                                or not math.isclose(interval.mean_gain, valid_gain, abs_tol=1e-12)):
        raise ResearchError('INCOMPATIBLE_ARTIFACT', '验证期样本或平均增益与本轮基础检查不一致')
    if interval.reason:
        reading = 'insufficient'
    elif interval.lower > 0:
        reading = 'positive'
    elif interval.upper < 0:
        reading = 'negative'
    else:
        reading = 'includes_zero'
    decay_codes = {'gain_reversed', 'gain_disappeared', 'gain_shrank'}
    codes = {item['code'] for item in check['triggers']}
    possible = (not interval.reason and train_gain is not None and valid_gain is not None
                and train_gain >= check['thresholds']['positive_train_gain'] - 1e-12
                and train_gain > valid_gain and bool(codes & decay_codes))
    findings = [FINDINGS[reading]]
    if train_gain is not None and valid_gain is not None:
        findings.insert(0, f'本轮组合的训练期平均增益为 {train_gain:+.4f}，验证期为 {valid_gain:+.4f} 个 Rank IC 点。')
    if interval.reason:
        findings.append(interval.reason)
    if possible:
        findings.append('结合训练期的改善与验证期的衰减，可提示过拟合迹象，原因还需独立验证。')
    if 'high_cumulative_return' in codes:
        findings.append('工具检查了排名增益，回测收益异常的原因仍待核验。')
    if len(inp.factor_ids) > 1:
        findings.append('结论适用于本轮新增因子组合，单个因子的贡献待单独验证。')
    facts = dict(evaluation_id=inp.evaluation_id, experiment_id=inp.experiment_id, daily_rank_ic_sha256=daily['sha256'],
                 triggers=check['triggers'], periods=check['periods'], evaluation_window=check['evaluation_window'],
                 thresholds=check['thresholds'], absolute_gain_change=check['absolute_gain_change'],
                 cumulative_returns=check['cumulative_returns'], factor_ids=inp.factor_ids,
                 interval=interval.model_dump(), evidence_sufficient_for_interval=not bool(interval.reason),
                 reading=reading, possible_overfitting=possible, return_anomaly_unverified='high_cumulative_return' in codes,
                 findings=findings)
    prompt = (INSTRUCTIONS + '\n用中文输出 JSON，字段仅限 reading、risk_interpretation 和 next_step。'
              'reading 必须与工具结论相同。findings 由系统原样附在解释前。请针对这些证据写一句审慎的风险解释及一项可执行的验证建议。'
              '数值由系统从工具产物展示，两段自由文字不要自行写数值、比例或日期。不得宣称已证实原因或推断某个因子的独立贡献。'
              '只有 possible_overfitting 为真时才可在文字中提及过拟合。')
    for _ in range(2):
        response = await gateway.generate(LLMRequest(request_id=str(uuid4()), run_id=context.run_id,
            module_name='diagnosis', model='deepseek-flash', system_prompt=prompt,
            user_prompt=json.dumps(facts, ensure_ascii=False), temperature=0))
        try:
            draft = Interpretation.model_validate(response.response)
            validate_interpretation(draft, reading, possible, 'high_cumulative_return' in codes, inp.factor_ids)
        except ValueError:
            prompt += '\n请按工具给出的 reading 和证据范围重写，数值只由程序填充。'
            continue
        return DiagnosisOutput(**facts, risk_interpretation=draft.risk_interpretation, next_step=draft.next_step)
    raise ResearchError('DIAGNOSIS_VALIDATION_FAILED', '诊断回复未通过证据校验，请重试。', retryable=True)
