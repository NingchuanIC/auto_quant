"""Produce a report whose displayed numbers come from one committed evaluation."""
import json
from pathlib import Path
from uuid import uuid4

from pydantic import Field, ValidationError

from app.contracts.base import Contract
from app.llm.gateway import LLMRequest

from .contracts import ResearchError, ShortText


class ReportInput(Contract):
    evaluation_id: str
    market: str
    test_window: str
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
    evaluation_id: str
    test_window: str
    summary: ShortText
    findings: list[Finding]
    limitations: list[ShortText]
    evaluation_warnings: list[str]


async def generate_report(gateway, inp: ReportInput, context) -> ReportOutput:
    skill = (Path(__file__).with_name('skills') / 'backtest-report' / 'SKILL.md').read_text(encoding='utf-8')
    system = (skill + '\n使用中文。仅返回 JSON，字段为 summary、findings、limitations。'
              'findings 中每项只有 metric 和 interpretation。metric 必须是输入中实际存在且有值的指标键，不能重复。'
              'interpretation 和 summary 描述方向与意义，报告系统会填入原始数值。')
    for _ in range(2):
        request = LLMRequest(request_id=str(uuid4()), run_id=context.run_id, module_name='report',
                             model='deepseek-flash', system_prompt=system,
                             user_prompt=json.dumps(inp.model_dump(mode='json'), ensure_ascii=False), temperature=0.2)
        response = await gateway.generate(request)
        try:
            report = ReportDraft.model_validate(response.response)
            keys = {item.metric for item in report.findings}
            if len(keys) != len(report.findings) or any(inp.control.get(key) is None and inp.experiment.get(key) is None for key in keys):
                raise ValueError('invalid or duplicate metric')
        except (ValidationError, ValueError):
            system += '\n上次输出不符合格式或引用了无值、重复的指标；请严格使用本次证据中的键。'
            continue
        findings = [Finding(**item.model_dump(), control=inp.control.get(item.metric),
                            experiment=inp.experiment.get(item.metric)) for item in report.findings]
        return ReportOutput(evaluation_id=inp.evaluation_id, test_window=inp.test_window, summary=report.summary,
                            findings=findings, limitations=report.limitations, evaluation_warnings=inp.warnings)
    raise ResearchError('REPORT_VALIDATION_FAILED', '报告没有返回可关联到本轮评估的有效指标，请重试。', retryable=True)
