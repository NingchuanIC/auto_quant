"""Parse the optional experiment settings independently of factor hypotheses."""

import json
from pathlib import Path
from uuid import uuid4

from pydantic import Field, ValidationError

from app.contracts.base import Contract, ExecutionContext
from app.llm.gateway import LLMGateway, LLMRequest
from app.llm.providers.deepseek import DeepSeekError
from .contracts import MeasurementRequest


class ParsedExperimentSettings(Contract):
    experiment_settings: dict = Field(default_factory=dict)
    model_interpretation: str = ""
    data_interpretation: str = ""
    unsupported_requirements: list[str] = Field(default_factory=list)


class RegisteredExperimentSettings(ParsedExperimentSettings):
    measurement_request: MeasurementRequest | None = None


async def parse_experiment_settings(gateway: LLMGateway, text: str, context: ExecutionContext, asset_type='stock',
                                    *, registered_measurement=False) -> dict:
    if not text.strip():
        return {"experiment_settings": {}, "model_interpretation": "", "data_interpretation": ""}
    prompt = Path(__file__).parents[2] / "llm" / "prompts" / "experiment_settings.txt"
    system = prompt.read_text(encoding="utf-8")
    schema = RegisteredExperimentSettings if registered_measurement else ParsedExperimentSettings
    if registered_measurement:
        system += ('\n当前工作台还注册了独立的观察性测量工具。将明确要求的测量口径放入单独的 measurement_request，'
                   '它们由后续测量执行，不属于训练参数。sample 为 validation 或 test；metrics 可含 ic、rank_ic、'
                   'quantile_returns（等频分组均值、最高减最低和最高减其余）、low_minus_rest（最低组减其余）。'
                   '等频分组数 quantiles 为 2 至 10；不扣费用的观察收益 return_basis 为 gross。'
                   '保留原要求的方向和分组口径；未指定的字段省略。无法表达的要求仍填 unsupported_requirements。')
    if asset_type == 'future':
        system += '\n本次为期货研究，可用期货池仅 main_dev（普通合约动态主力开发池），不支持股票池或固定合约数量上限；对于不支持的设置填入 unsupported_requirements。其他模型和时间设置规则不变。'
    system += ('\n账户已选择资产类型。stock、future、股票、A 股和期货如果只是在说明或重复当前资产类型，'
               '不填入 market，也不算不支持的要求。market 记录用户指定的具体标的池。'
               '用户确认沿用系统默认标签时无需填入标签设置。标签表达式如果与默认表达式等价，以表达式为准。')
    guide = Path(__file__).resolve().parents[4] / 'models' / 'README.md'
    if guide.is_file():
        system += "\n模型参考资料：\n" + guide.read_text(encoding='utf-8')
    feedback = ''
    for attempt in range(3):
        request = LLMRequest(
            request_id=str(uuid4()), run_id=context.run_id, module_name="experiment_settings",
            model="deepseek-flash", system_prompt=system + feedback,
            user_prompt=json.dumps({"experiment_settings_request": text}, ensure_ascii=False), temperature=0.2,
        )
        response = await gateway.generate(request)
        try:
            result = schema.model_validate(response.response)
            if result.unsupported_requirements:
                if attempt == 0:
                    feedback = ('\n上次回答列出了不支持的设置。请核对每项是否是用户真正要求并且确实无法支持的设置。'
                                '资产类型、时间区间、默认值的同义词按上述规则解释，务必保留真正不支持的要求。')
                    continue
                raise DeepSeekError("实验设置包含暂不支持的要求：" + "；".join(result.unsupported_requirements))
            horizon = result.experiment_settings.get('label_horizon_days', 1)
            if type(horizon) is not int or horizon not in ((1,) if asset_type == 'future' else (1, 5)):
                raise DeepSeekError('收益期限设置无效：股票支持 1 或 5 个交易日，期货支持 1 个交易日。')
            if asset_type == 'future' and (result.experiment_settings.get('market', 'main_dev') != 'main_dev' or result.experiment_settings.get('instrument_limit') is not None):
                raise DeepSeekError('期货研究仅支持动态主力开发池，不支持股票池或固定标的上限')
            return result.model_dump(exclude={"unsupported_requirements"}, exclude_none=True)
        except ValidationError:
            if attempt == 2:
                raise DeepSeekError("DeepSeek 返回的实验设置格式无效，请重试") from None
    raise AssertionError("unreachable")
