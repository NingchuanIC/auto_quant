"""Produce a report whose displayed numbers come from one committed evaluation."""
import json
from pathlib import Path
from uuid import uuid4

from pydantic import Field, ValidationError

from app.contracts.base import Contract
from app.llm.gateway import LLMRequest
from app.llm.settings import model_id

from .contracts import ResearchError, ShortText


class AnalysisSection(Contract):
    artifact_id: str
    stage: str
    observations: dict


class AnalysisBundle(Contract):
    hypothesis_id: str
    sections: list[AnalysisSection] = Field(min_length=1, max_length=20)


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
    valid_metrics = sorted(key for key in inp.control.keys() | inp.experiment.keys()
                           if inp.control.get(key) is not None or inp.experiment.get(key) is not None)
    system += ('\n只输出符合此 JSON Schema 的对象：' + json.dumps(ReportDraft.model_json_schema(), ensure_ascii=False)
               + '\nmetric 请逐字选用以下键：' + ', '.join(valid_metrics))
    for _ in range(2):
        request = LLMRequest(request_id=str(uuid4()), run_id=context.run_id, module_name='report',
                             model=model_id(), system_prompt=system,
                             user_prompt=json.dumps(inp.model_dump(mode='json'), ensure_ascii=False), temperature=0.2)
        response = await gateway.generate(request)
        try:
            report = ReportDraft.model_validate(response.response)
            keys = [item.metric for item in report.findings]
            if set(keys) - set(valid_metrics):
                raise ValueError('findings.metric 含有未提供有效数值的指标，请使用列出的指标键。')
            if len(set(keys)) != len(keys):
                raise ValueError('findings.metric 重复，请把同一指标的解读合并为一条。')
        except ValidationError as exc:
            detail = '、'.join(f"{'.'.join(map(str, err['loc']))} {err['msg']}"
                              for err in exc.errors(include_input=False)[:5])
            system += f'\n上次输出未通过格式校验，请修正这些字段：{detail}'
            continue
        except ValueError as exc:
            detail = str(exc)
            system += f'\n上次输出未通过指标校验：{detail}'
            continue
        findings = [Finding(**item.model_dump(), control=inp.control.get(item.metric),
                            experiment=inp.experiment.get(item.metric)) for item in report.findings]
        return ReportOutput(evaluation_id=inp.evaluation_id, test_window=inp.test_window, summary=report.summary,
                            findings=findings, limitations=report.limitations, evaluation_warnings=inp.warnings)
    raise ResearchError('REPORT_VALIDATION_FAILED', f'报告校验失败：{detail} 请重试。', retryable=True)
