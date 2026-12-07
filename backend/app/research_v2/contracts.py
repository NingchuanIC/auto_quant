from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, StringConstraints, model_validator

from app.contracts.base import Contract
from app.llm.config import ModelAccessRequest
from app.modules.experiment.contracts import ExperimentOutput
from app.modules.preparation.contracts import PreparationSettings
from .conclusion_evidence import MeasurementBasis

Market = Literal['stock', 'future']
ApprovalMode = Literal['manual', 'auto']
Pool = Literal['test250', 'csi300', 'csi500', 'all', 'main_dev']
ShortText = Annotated[str, StringConstraints(min_length=1, max_length=500)]
Reference = Annotated[str, StringConstraints(min_length=1, max_length=100)]
RequestID = Annotated[str, StringConstraints(min_length=8, max_length=100)]


class ResearchPolicy(Contract):
    approval_mode: ApprovalMode
    maximum_iterations: int | None = Field(default=None, ge=1, le=100)

    @model_validator(mode='after')
    def validate_budget(self):
        if self.approval_mode == 'manual' and self.maximum_iterations is not None:
            raise ValueError('最大迭代轮次仅用于自动审批')
        return self


class CreateSession(ResearchPolicy, ModelAccessRequest):
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)] | None = None
    hypothesis: str | None = Field(default=None, min_length=1, max_length=4000)
    research_preferences: Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)] = ''
    market: Market = 'stock'
    request_id: UUID | None = None
    original_seed_task_id: Reference | None = None
    approval_mode: ApprovalMode = 'auto'

    @model_validator(mode='before')
    @classmethod
    def default_policy(cls, data):
        if isinstance(data, dict) and 'approval_mode' not in data:
            if data.get('title') is not None:
                return {'approval_mode': 'manual', **data}
            return {'maximum_iterations': 3, **data}
        return data

    @model_validator(mode='after')
    def initial_input(self):
        if (self.title is None) == (self.hypothesis is None):
            raise ValueError('请提供首条研究假设，或通过兼容接口提供名称')
        if self.hypothesis is not None and not self.hypothesis.strip():
            raise ValueError('首条研究假设不能为空')
        if self.original_seed_task_id and self.hypothesis is None:
            raise ValueError('Original Seed 需要冻结的首条研究假设')
        return self


class ResearchTitle(Contract):
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=48, pattern=r'^[^\r\n]+$')]


class Message(ModelAccessRequest):
    request_id: RequestID
    message: str = Field(min_length=1, max_length=4000)


class RetryPlanning(ModelAccessRequest):
    pass


class ReviseConclusion(RetryPlanning):
    request_id: UUID
    base_turn_id: Reference


class ProposalDetails(Contract):
    title: ShortText
    research_question: ShortText
    rationale: ShortText
    evidence_refs: list[Reference] = Field(default_factory=list, max_length=20, description='Evidence IDs from reference_catalog.outputs[].evidence_ids.')
    input_artifact_ids: list[Reference] = Field(default_factory=list, max_length=20, description='Artifact IDs from reference_catalog.outputs[].artifact_id.')
    parent_node_ids: list[Reference] = Field(default_factory=list, max_length=20, description='Node IDs from reference_catalog[].node_id.')
    parameters: dict
    preserved_settings: list[ShortText] = Field(default_factory=list, max_length=15)
    changed_conditions: list[ShortText] = Field(default_factory=list, max_length=15)
    success_criteria: list[ShortText] = Field(min_length=1, max_length=10)
    failure_criteria: list[ShortText] = Field(min_length=1, max_length=10)
    limitations: list[ShortText] = Field(default_factory=list, max_length=10)
    confirmation_reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)] | None = None


class ProposalDraft(ProposalDetails):
    capability_id: Reference
    skill: Reference


class StageProposalDraft(ProposalDetails):
    capability_id: Reference = Field(description='ID from the current market capability catalog.')


class OutcomeConclusion(Contract):
    outcome: Literal['supported', 'contradicted', 'mixed', 'inconclusive']
    answer: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2400)]
    stop_reason: Annotated[str, StringConstraints(min_length=1, max_length=16000)]
    evidence_refs: list[Reference] = Field(max_length=20)
    limitations: list[ShortText] = Field(max_length=12)

    @model_validator(mode='after')
    def needs_evidence(self):
        if self.outcome != 'inconclusive' and not self.evidence_refs:
            raise ValueError('经验结论须引用已记录的证据')
        return self


class ResearchConclusion(OutcomeConclusion):
    measurement_basis: MeasurementBasis | None = Field(default=None, description=(
        'Use only for cited verified StageMeasurement records. Cite training and backtest results through evidence_refs.'))


class StageDecision(Contract):
    action: StageProposalDraft | None
    message: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2400)]
    conclusion: ResearchConclusion | None = None

    @model_validator(mode='after')
    def single_decision(self):
        if self.action and self.conclusion:
            raise ValueError('同一回合只能提交下一步或收尾')
        return self


class Decision(ModelAccessRequest):
    version: int = Field(ge=1)
    digest: str = Field(min_length=64, max_length=64)
    feedback: str = Field(default='', max_length=2000)


class EditProposal(Decision):
    parameters: dict


class FactorInput(Contract):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    expression: str = Field(min_length=1, max_length=1000)
    hypothesis: ShortText
    description: ShortText
    expected_direction: Literal['positive', 'negative', 'unknown'] = 'unknown'
    lookback_window: int = Field(default=0, ge=0, le=1000)


class Window(Contract):
    start: date
    end: date

    @model_validator(mode='after')
    def ordered(self):
        if self.start > self.end:
            raise ValueError('起始日期须早于或等于结束日期')
        return self


class FactorCheck(Contract):
    factor: FactorInput | None = None
    pool: Pool
    window: Window
    sample_size: int = Field(default=15, ge=1, le=50)


class ValidatedFactor(Contract):
    factor: FactorInput
    pool: Pool
    window: Window
    fields: list[str]
    finite_rows: int = Field(gt=0)
    total_rows: int = Field(gt=0)
    instruments: int = Field(gt=0)
    trading_days: int = Field(gt=0)
    qlib_version: str


class TrainInput(Contract):
    settings: PreparationSettings


class PredictionSet(Contract):
    experiment: ExperimentOutput
    window: Window
    fit_window: Window
    reserved_holdout: Window
    sample_fingerprint: str
    rows: int = Field(gt=0)
    instruments: int = Field(gt=0)
    label: str
    frequency: Literal['day'] = 'day'
    sample_role: Literal['validation'] = 'validation'


class AnalyzeInput(Contract):
    window: Window | None = None


class RegimeInput(AnalyzeInput):
    lookback: int = Field(default=20, ge=5, le=60)
    split_quantile: float = Field(default=0.5, ge=0.1, le=0.9)


class EmptyInput(Contract):
    pass


class Score(Contract):
    ic: float
    rank_ic: float
    icir: float | None
    rank_icir: float | None


class SignalWindow(Contract):
    window: Window
    shared_rows: int = Field(gt=0)
    days: int = Field(gt=0)
    scores: dict[Literal['control', 'experiment'], Score]
    rank_ic_delta: float


class SignalResult(Contract):
    window: Window
    overall: SignalWindow


class RobustnessResult(SignalResult):
    subperiods: list[SignalWindow] = Field(min_length=2)


class RegimeResult(SignalResult):
    method: Literal['lagged_universe_volatility']
    lookback: int
    split_quantile: float
    threshold: float
    regimes: dict[Literal['low_volatility', 'high_volatility'], SignalWindow]
    limitations: list[str]


class FitDiagnostics(Contract):
    method: Literal['train_validation_loss']
    groups: dict[Literal['control', 'experiment'], dict[str, float]]
    limitations: list[str]


class PortfolioResult(Contract):
    mode: Literal['QLIB', 'FUTURE_RESEARCH_SIMULATION']
    groups: list[dict] = Field(min_length=2, max_length=2)
    window: Window
    settings: dict
    warnings: list[str]


class ReportInput(Contract):
    question: ShortText


class Report(Contract):
    question: ShortText
    findings: list[dict] = Field(min_length=1)
    limitations: list[str]


class SavedFactor(Contract):
    library_id: str
    name: str


class BranchEnd(Contract):
    reason: ShortText


class BranchRecord(BranchEnd):
    parent_node_id: str


class ResearchError(Exception):
    def __init__(self, code: str, message: str, http_status=422, retryable=False, *, reason: str | None = None,
                 capability_id: str | None = None):
        super().__init__(message)
        self.code = code
        self.http_status = http_status
        self.retryable = retryable
        self.reason = reason
        self.capability_id = capability_id

    def detail(self):
        result = {'code': self.code, 'message': str(self), 'retryable': self.retryable}
        if self.reason:
            result['reason'] = self.reason
        if self.capability_id:
            result['capability_id'] = self.capability_id
        return result
