"""Parse the optional experiment settings independently of factor hypotheses."""

import json
from pathlib import Path
from uuid import uuid4

from pydantic import Field, ValidationError

from app.contracts.base import Contract, ExecutionContext
from app.llm.gateway import LLMGateway, LLMRequest
from app.llm.providers.deepseek import DeepSeekError


class ParsedExperimentSettings(Contract):
    experiment_settings: dict = Field(default_factory=dict)
    model_interpretation: str = ""
    data_interpretation: str = ""
    unsupported_requirements: list[str] = Field(default_factory=list)


async def parse_experiment_settings(gateway: LLMGateway, text: str, context: ExecutionContext) -> dict:
    if not text.strip():
        return {"experiment_settings": {}, "model_interpretation": "", "data_interpretation": ""}
    prompt = Path(__file__).parents[2] / "llm" / "prompts" / "experiment_settings.txt"
    system = prompt.read_text(encoding="utf-8")
    guide = Path(__file__).resolve().parents[4] / 'models' / 'README.md'
    if guide.is_file():
        system += "\n模型参考资料：\n" + guide.read_text(encoding='utf-8')
    for attempt in range(3):
        request = LLMRequest(
            request_id=str(uuid4()), run_id=context.run_id, module_name="experiment_settings",
            model="deepseek-flash", system_prompt=system,
            user_prompt=json.dumps({"experiment_settings_request": text}, ensure_ascii=False), temperature=0.2,
        )
        response = await gateway.generate(request)
        try:
            result = ParsedExperimentSettings.model_validate(response.response)
            if result.unsupported_requirements:
                raise DeepSeekError("实验设置包含暂不支持的要求：" + "；".join(result.unsupported_requirements))
            return result.model_dump(exclude={"unsupported_requirements"})
        except ValidationError:
            if attempt == 2:
                raise DeepSeekError("DeepSeek 返回的实验设置格式无效，请重试") from None
    raise AssertionError("unreachable")
