"""Produce a report whose displayed numbers come from one committed evaluation."""
import json
from pathlib import Path
from uuid import uuid4
from typing import Literal

from pydantic import Field, ValidationError

from app.contracts.base import Contract
from app.llm.gateway import LLMRequest

from .report_evidence import risk_evidence
from .contracts import ResearchError, ShortText


class ReportInput(Contract):
    walk_forward: dict | None = Field(default=None, exclude_if=lambda value: value is None)
    evaluation_id: str
    market: str
    basic_check: dict | None = Field(default=None, exclude_if=lambda value: value is None)
    diagnosis: dict | None = Field(default=None, exclude_if=lambda value: value is None)
    test_window: str  # Persisted field name used by historical reports.
    window_role: Literal['validation', 'test'] = 'test'
    control: dict[str, float | None]
    experiment: dict[str, float | None]
    warnings: list[str]


class FindingDraft(Contract):
    metric: ShortText
    interpretation: ShortText


class ReportDraft(Contract):
    summary: ShortText
    findings: list[FindingDraft] = Field(min_length=1, max_length=6)
    limitations: list[ShortText] = Field(min_length=1, max_length=6)


class Finding(FindingDraft):
    control: float | None
    experiment: float | None


class ReportOutput(Contract):
    risk_evidence: dict | None = Field(default=None, exclude_if=lambda value: value is None)
    evaluation_id: str
    basic_check: dict | None = Field(default=None, exclude_if=lambda value: value is None)
    diagnosis: dict | None = Field(default=None, exclude_if=lambda value: value is None)
    test_window: str  # Persisted field name used by historical reports.
    window_role: Literal['validation', 'test'] = 'test'
    summary: ShortText
    findings: list[Finding]
    limitations: list[ShortText]
    evaluation_warnings: list[str]


async def generate_report(gateway, inp: ReportInput, context) -> ReportOutput:
    risk = risk_evidence(inp.evaluation_id, inp.basic_check, inp.diagnosis, inp.walk_forward)
    if (inp.basic_check and inp.basic_check['status'] == 'insufficient_evidence'
            and all(value is None for group in (inp.control, inp.experiment) for value in group.values())):
        return ReportOutput(risk_evidence=risk, evaluation_id=inp.evaluation_id, test_window=inp.test_window, window_role=inp.window_role,
                            basic_check=inp.basic_check, diagnosis=inp.diagnosis, findings=[],
                            summary='证据不足。本轮评估缺少可比较的回测指标。',
                            limitations=[gap['message'] for gap in inp.basic_check['evidence_gaps']],
                            evaluation_warnings=inp.warnings)
    skill = (Path(__file__).with_name('skills') / 'backtest-report' / 'SKILL.md').read_text(encoding='utf-8')
    system = (skill + '\n使用中文。仅返回 JSON，字段为 summary、findings、limitations。'
              'findings 中每项只有 metric 和 interpretation。metric 必须是输入中实际存在且有值的指标键，不能重复。'
              'interpretation 和 summary 描述方向与意义，报告系统会填入原始数值。'
              'summary 是字符串，findings 是 1 到 6 项的数组，limitations 是 1 到 6 个字符串的数组。'
              '每段文字不超过 500 个字符。metric 只能原样选取 allowed_metrics 中的键。')
    if inp.basic_check:
        system += '\n依据 basic_check 给出结论。证据不足时说明缺口，保留尚不能判断的事项。'
    if inp.diagnosis:
        system += '\n结合本轮 diagnosis.findings 和 next_step 解释证据边界。区间与单因子归因范围以诊断产物为准。'
    evidence = inp.model_dump(mode='json', exclude={'test_window'})
    evidence['risk_evidence'] = risk
    evidence['evaluation_window'] = inp.test_window
    allowed = sorted(key for key in inp.control.keys() | inp.experiment.keys()
                     if inp.control.get(key) is not None or inp.experiment.get(key) is not None)
    evidence['allowed_metrics'] = allowed
    for _ in range(2):
        request = LLMRequest(request_id=str(uuid4()), run_id=context.run_id, module_name='report',
                             model='deepseek-flash', system_prompt=system,
                             user_prompt=json.dumps(evidence, ensure_ascii=False), temperature=0.2)
        response = await gateway.generate(request)
        try:
            report = ReportDraft.model_validate(response.response)
            keys = {item.metric for item in report.findings}
            if len(keys) != len(report.findings) or not keys.issubset(allowed):
                raise ValueError('findings.metric 必须来自 allowed_metrics，每个指标只列一次')
            break
        except ValidationError as exc:
            errors = [f"{'.'.join(map(str, err['loc']))}: {err['type']}" for err in exc.errors()[:4]]
            system += '\n请修正上次 JSON 的以下字段：' + '、'.join(errors)
        except ValueError as exc:
            system += '\n请修正上次输出：' + str(exc)
    else:
        if not allowed:
            raise ResearchError('REPORT_VALIDATION_FAILED', '本轮评估缺少可引用的回测指标。', retryable=True)
        # Persist only the approved numbers when neither narrative passes validation.
        priority = ['rank_ic', 'ic', 'cumulative_return', 'annualized_return', 'max_drawdown', 'days']
        selected = [key for key in dict.fromkeys(priority + allowed) if key in allowed][:6]
        comparisons = []
        for key in selected:
            a, b = inp.control.get(key), inp.experiment.get(key)
            if a is None or b is None:
                interpretation = '仅一组有记录，无法比较。'
            elif a == b:
                interpretation = '两组记录值相同。'
            else:
                interpretation = '实验组数值高于对照组。' if b > a else '实验组数值低于对照组。'
            comparisons.append(FindingDraft(metric=key, interpretation=interpretation))
        report = ReportDraft(summary='模型解读未通过校验。以下比较由系统根据本轮已保存的评估指标生成。',
                             findings=comparisons,
                             limitations=['本报告仅列已核实的数值及风险检查，未采用模型生成的解读。'])
    findings = [Finding(**item.model_dump(), control=inp.control.get(item.metric),
                        experiment=inp.experiment.get(item.metric)) for item in report.findings]
    limitations = list(report.limitations)
    if inp.basic_check:
        limitations.extend(gap['message'] for gap in inp.basic_check['evidence_gaps'])
    if inp.diagnosis and not inp.diagnosis['evidence_sufficient_for_interval']:
        limitations.extend(inp.diagnosis['findings'])
    return ReportOutput(risk_evidence=risk, evaluation_id=inp.evaluation_id, basic_check=inp.basic_check, diagnosis=inp.diagnosis,
                        test_window=inp.test_window, window_role=inp.window_role, summary=report.summary,
                        findings=findings, limitations=list(dict.fromkeys(limitations)), evaluation_warnings=inp.warnings)
