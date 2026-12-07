"""Research actions plug into a registry, independently of Agent and HTTP."""
import asyncio
import hashlib
import json
import sys
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from uuid import UUID

from app.contracts.base import Contract, ExecutionContext
from app.core.config import CHARTS_ROOT, FUTURE_DATA_ROOT, MLRUNS_ROOT, STOCK_DATA_ROOT
from app.integrations.qlib.contracts import FactorSpecification
from app.integrations.qlib.evaluation import QlibEvaluationBackend
from app.integrations.qlib.experiment import QlibExperimentBackend
from app.integrations.qlib.expressions import UnsafeExpression, validate_expression
from app.integrations.qlib.feature_catalog import available_fields, list_available_features
from app.integrations.qlib.labels import label_expression, label_description
from app.integrations.qlib.preparation import LABEL_EXPRESSION
from app.llm.config import ModelKey
from app.modules.evaluation.contracts import EvaluationInput
from app.modules.experiment.contracts import ExperimentInput
from app.modules.hypothesis.contracts import HypothesisOutput
from app.modules.preparation.contracts import PreparationInput, PreparationOutput, PreparationSettings
from app.modules.preparation.settings import default_preparation_settings
from app.services.factor_library import FIELD
from app.services.worker_job import launch_worker

from .contracts import (
    AnalyzeInput, BranchEnd, BranchRecord, EmptyInput, FactorCheck, FactorInput, FitDiagnostics,
    PortfolioResult, PredictionSet, RegimeInput, RegimeResult, Report, ReportInput, ResearchError, RobustnessResult,
    SavedFactor, SignalResult, TrainInput, ValidatedFactor, Window,
)
from .iteration_summary import IterationSummary

SKILLS = (
    'research-methodology', 'factor-research', 'experiment-design',
    'model-and-signal-analysis', 'backtest-and-robustness', 'evidence-based-reflection',
    'backtest-report',
)


def check_expression(factor, market):
    fields = sorted({name.lower() for name in FIELD.findall(factor.expression)})
    unsupported = set(fields) - available_fields(market)
    if unsupported:
        raise ResearchError('UNSUPPORTED_FIELD', '当前市场缺少字段 ' + ', '.join(sorted(unsupported)))
    try:
        validate_expression(factor.expression, market)
    except UnsafeExpression as exc:
        code = 'DATA_LEAKAGE_RISK' if '未来' in str(exc) else 'INVALID_FACTOR'
        raise ResearchError(code, str(exc)) from None
    return fields


def dataset(market, pool=None, fields=()):
    root = FUTURE_DATA_ROOT if market == 'future' else STOCK_DATA_ROOT
    if pool and ((market == 'future') != (pool == 'main_dev')):
        raise ResearchError('INCOMPATIBLE_DATASET', '标的池与研究市场不一致')
    calendar = root / 'qlib_cn' / 'calendars' / 'day.txt'
    native_root = root / 'qlib_cn' / 'features'
    native = (native_root / 'sh000300' / 'close.day.bin').is_file()
    feature_root = native_root if native else root / 'features'
    paths = [calendar, feature_root / 'catalog.json']
    if pool:
        paths.append(root / 'qlib_cn' / 'instruments' / f'{pool}.txt')
    try:
        digest = hashlib.sha256()
        for path in paths:
            digest.update(path.read_bytes())
        dates = [date.fromisoformat(line.strip()) for line in calendar.read_text().splitlines() if line.strip()]
        for name in sorted(set(fields)):
            field = name.lstrip('$')
            entries = sorted(feature_root.glob(f'*/{field}.day.bin') if native
                             else (feature_root / f'{field}.day').glob('*.bin'))
            if not entries:
                raise ResearchError('UNSUPPORTED_FIELD', f'本地缺少 {name} 的行情文件')
            for path in entries:
                stat = path.stat()
                key = path.relative_to(feature_root).as_posix() if native else path.name
                digest.update(f'{name}/{key}:{stat.st_size}:{stat.st_mtime_ns}\n'.encode())
        if not dates:
            raise ValueError('empty calendar')
    except (OSError, ValueError) as exc:
        raise ResearchError('INSUFFICIENT_COVERAGE', '本地缺少有效行情日历、目录或所选标的池') from exc
    return {'fingerprint': digest.hexdigest(), 'market': market, 'pool': pool, 'frequency': 'day',
            'start': min(dates).isoformat(), 'end': max(dates).isoformat(),
            'fields': sorted(set(fields))}, dates


def inspect_dataset(market):
    pools = ['main_dev'] if market == 'future' else ['test250', 'csi300', 'csi500', 'all']
    available = []
    for pool in pools:
        try:
            metadata, _ = dataset(market, pool)
        except ResearchError:
            continue
        available.append(metadata)
    defaults = default_preparation_settings(market)
    return {'pools': available, 'fields': list_available_features(market), 'frequency': 'day',
            'label': LABEL_EXPRESSION,
            'label_options': [{'label_horizon_days': value, 'expression': label_expression(value), 'description': label_description(value)}
                              for value in ((1,) if market == 'future' else (1, 5))],
            'training_defaults': defaults.model_dump(mode='json', exclude={'baseline_factors'})}


def verify_windows(windows, dates, minimum):
    for window in windows:
        if (window.start < min(dates) or window.end > max(dates)
                or sum(window.start <= day <= window.end for day in dates) < minimum):
            raise ResearchError('INSUFFICIENT_COVERAGE', f'交易日历不覆盖 {window.start} 至 {window.end}，或区间交易日不足')


def respect_holdout(session, end):
    if session['holdout_start'] and end >= date.fromisoformat(session['holdout_start']):
        raise ResearchError('DATA_LEAKAGE_RISK', f'研究窗口触及保留测试集（{session["holdout_start"]} 起）')


@dataclass
class Action:
    session: dict
    artifacts: list[dict]
    parents: list[dict]
    library: object
    frozen: dict | None = None
    metadata: dict = field(default_factory=dict)
    context: ExecutionContext | None = None
    events: object = None
    proposal_id: str = ''
    research_question: str = ''
    model_key: ModelKey = field(default='', repr=False)


@dataclass
class Result:
    content: Contract
    files: list[Path] = field(default_factory=list)
    evidence: dict | None = None
    error: ResearchError | None = None


@dataclass(frozen=True)
class Capability:
    capability_id: str
    description: str
    input_schema: type[Contract]
    output_schema: type[Contract]
    artifact_type: str
    preconditions: Callable
    executor: Callable[..., Awaitable[Result]]
    output_validator: Callable
    compatible_markets: tuple[str, ...] = ('stock', 'future')
    approval_policy: str = 'explicit'
    version: int = 1
    timeout_seconds: int = 120
    worker: bool = False
    module_input: type[Contract] | None = None
    requires_model: bool = False

    prepare_parameters: Callable | None = None
    approval_check: Callable | None = None
    stage: dict | None = None
    iteration_update: Callable[[Contract], IterationSummary] | None = None

    def describe(self):
        return {**(self.stage or {}),
                **({'executor': f'{self.executor.__module__}.{self.executor.__name__}',
                    'preflight': f'{self.preconditions.__module__}.{self.preconditions.__name__}',
                    'result_card': f"stages/{self.capability_id.split('.')[-1]}/Result.tsx",
                    'approval_card': f"stages/{self.capability_id.split('.')[-1]}/Approval.tsx"} if self.stage else {}),
                'id': self.capability_id, 'version': self.version, 'description': self.description,
                'markets': self.compatible_markets, 'approval': self.approval_policy,
                'input_schema': self.input_schema.model_json_schema(), 'output_schema': self.output_schema.model_json_schema(),
                'artifact_type': self.artifact_type, 'resources': {'worker': self.worker, 'timeout_seconds': self.timeout_seconds},
                **({'module_input_schema': self.module_input.model_json_schema()} if self.module_input else {})}


class Registry:
    def __init__(self):
        self.entries = {}

    def register(self, capability):
        if capability.capability_id in self.entries:
            raise ValueError(f'重复的研究能力 {capability.capability_id}')
        self.entries[capability.capability_id] = capability

    def get(self, identifier):
        if identifier not in self.entries:
            raise ResearchError('UNSUPPORTED_CAPABILITY', f'未注册研究能力 {identifier}')
        return self.entries[identifier]

    def catalog(self, market):
        return [{**(item.stage or {}), 'id': item.capability_id, 'description': item.description, 'output': item.artifact_type,
                 'parameters': list(item.input_schema.model_fields)}
                for item in self.entries.values() if market in item.compatible_markets]


def no_inputs(action, params):
    if action.artifacts:
        raise ResearchError('INCOMPATIBLE_ARTIFACT', '此操作不读取输入产物')


def require_types(action, kinds, minimum=1, maximum=1):
    if not minimum <= len(action.artifacts) <= maximum or any(a['type'] not in kinds for a in action.artifacts):
        raise ResearchError('INCOMPATIBLE_ARTIFACT', f'需要 {minimum}–{maximum} 份产物，类型为 {", ".join(kinds)}')


def construct_check(action, params):
    no_inputs(action, params)
    check_expression(params, action.session['market'])


async def construct(action, params):
    return Result(params)


def factor_precheck(action, params):
    if params.factor is not None:
        no_inputs(action, params)
        factor = params.factor
    else:
        require_types(action, ('FactorSpec', 'ValidatedFactor'))
        source = action.artifacts[0]
        factor = FactorInput.model_validate(source['content'] if source['type'] == 'FactorSpec' else source['content']['factor'])
    market = action.session['market']
    fields = check_expression(factor, market)
    respect_holdout(action.session, params.window.end)
    data, dates = dataset(market, params.pool, fields)
    verify_windows([params.window], dates, 1)
    action.metadata.update(dataset=data, resolved_factor=factor.model_dump(mode='json'))


async def run_worker(operation, action, payload):
    descriptions = {
        'factor': 'Qlib 正在抽样计算表达式', 'prepare': 'Qlib 正在核验两组样本和训练配置',
        'verify_predictions': '正在校验 Recorder 预测、日期与标签',
        'signal': '正在计算共同样本的 IC 与 Rank IC', 'robustness': '正在计算各时间窗的信号指标',
        'regime': '正在计算滞后波动率分层的信号指标',
        'factor_diagnostic': '正在对齐冻结实验样本并计算独立因子诊断',
        'experiment_check': '正在计算冻结预测的配对检验',
    }
    action.events.emit(action.context.run_id, 'ANALYSIS_PROGRESS', descriptions[operation])
    process = await launch_worker(
        sys.executable, '-X', 'utf8', '-u', '-m', 'app.research_v2.analysis_worker',
        cwd=Path(__file__).resolve().parents[2], stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
    )
    action.events.emit(action.context.run_id, 'ANALYSIS_WORKER_STARTED', descriptions[operation],
                       payload={'worker_pid': process.pid})
    try:
        stdout, _ = await process.communicate((json.dumps(
            {'operation': operation, 'market': action.session['market'], **payload}, ensure_ascii=False,
        ) + '\n').encode('utf-8'))
        for line in reversed(stdout.decode('utf-8', errors='replace').splitlines()):
            try:
                report = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(report, dict) and report.get('kind') == 'result' and process.returncode == 0:
                return report['value']
            if isinstance(report, dict) and report.get('kind') == 'error':
                raise ResearchError(report.get('code', 'WORKER_VALIDATION_FAILED'), report['message'])
        raise ResearchError('EXECUTION_FAILED', 'Qlib 子进程未返回有效结果', retryable=True)
    finally:
        if process.returncode is None:
            try:
                process.kill()
            except ProcessLookupError:
                pass
            await process.wait()


async def validate_factor(action, params):
    factor = action.metadata['resolved_factor']
    data = await run_worker('factor', action, {**params.model_dump(mode='json'), 'factor': factor})
    result = ValidatedFactor(factor=FactorInput.model_validate(factor), pool=params.pool, window=params.window,
                             fields=action.metadata['dataset']['fields'], **data)
    return Result(result, evidence={'finite_rows': result.finite_rows, 'total_rows': result.total_rows,
                                   'instruments': result.instruments, 'trading_days': result.trading_days})


def train_precheck(action, params):
    require_types(action, ('ValidatedFactor',), maximum=8)
    settings = params.settings
    if settings.asset_type != action.session['market'] or (settings.baseline_factors is not None and action.frozen is None):
        raise ResearchError('INCOMPATIBLE_DATASET', '请使用当前市场及因子库中的对照因子 ID')
    baseline = action.frozen['baseline'] if action.frozen is not None else action.library.resolve(
        settings.asset_type, settings.baseline_factor_ids,
    )
    if (settings.num_boost_round > 2000 or settings.max_depth > 12 or settings.num_leaves > 512
            or settings.mlp_max_steps > 2000 or settings.mlp_hidden_size > 512
            or settings.mlp_batch_size > 10000 or (settings.market == 'all' and (settings.instrument_limit or 3000) > 1000)):
        raise ResearchError('RESOURCE_LIMIT', '模型参数超出 V2 计算配额，全市场训练最多 1000 个标的')
    factors = [ValidatedFactor.model_validate(artifact['content']) for artifact in action.artifacts]
    if any(factor.pool != settings.market for factor in factors):
        raise ResearchError('INCOMPATIBLE_ARTIFACT', '因子验证池与训练标的池不同')
    if len({factor.factor.name for factor in factors}) != len(factors):
        raise ResearchError('INCOMPATIBLE_ARTIFACT', '一次训练中的新增因子名称必须唯一')
    baseline_expressions = {''.join(item['expression'].split()).lower() for item in baseline}
    new_expressions = {''.join(factor.factor.expression.split()).lower() for factor in factors}
    if baseline_expressions & new_expressions or len(new_expressions) != len(factors):
        raise ResearchError('INCOMPATIBLE_ARTIFACT', '新增因子重复或已经在对照池中')
    for artifact, factor in zip(action.artifacts, factors):
        current, _ = dataset(settings.asset_type, settings.market, factor.fields)
        if artifact['metadata']['dataset'] != current:
            raise ResearchError('INCOMPATIBLE_ARTIFACT', '因子验证所用行情已更新，请重新验证')
    fields = {'$close', *(field for factor in factors for field in factor.fields),
              *(field for item in baseline for field in item['required_fields'])}
    data, dates = dataset(settings.asset_type, settings.market, fields)
    windows = [Window(start=start, end=end) for start, end in (
        (settings.train_start, settings.train_end), (settings.valid_start, settings.valid_end),
        (settings.test_start, settings.test_end),
    )]
    verify_windows(windows, dates, settings.label_horizon_days + 2)
    respect_holdout(action.session, settings.valid_end)
    if action.session['holdout_start'] and settings.test_start.isoformat() != action.session['holdout_start']:
        raise ResearchError('DATA_LEAKAGE_RISK', '当前会话的保留测试集起始日期已冻结')
    action.metadata.update(dataset=data, baseline=baseline, holdout=windows[-1].model_dump(mode='json'))
    if settings.label_horizon_days != 1 or (action.frozen or {}).get('label_expression'):
        action.metadata['label_expression'] = label_expression(settings.label_horizon_days)


def recorder_files(groups, names):
    paths = []
    for group in groups:
        # Only accept IDs from the trusted worker and local artifact keys.
        experiment = str(int(group['experiment_id']))
        recorder = UUID(group['recorder_id']).hex
        paths.extend(MLRUNS_ROOT / experiment / recorder / 'artifacts' / name for name in names)
    return paths


async def train(action, params):
    ctx = action.context
    settings = params.settings.model_copy(update={'baseline_factors': action.metadata['baseline']})
    specifications = []
    for artifact in action.artifacts:
        item = ValidatedFactor.model_validate(artifact['content'])
        specifications.append(FactorSpecification(
            factor_id=artifact['id'], factor_name=item.factor.name, description=item.factor.description,
            hypothesis=item.factor.hypothesis, qlib_expression=item.factor.expression, required_fields=item.fields,
            lookback_window=item.factor.lookback_window, expected_direction=item.factor.expected_direction,
            implementation_type='QLIB_EXPRESSION',
        ))
    hypothesis = HypothesisOutput(hypothesis_id=ctx.run_id, hypothesis_description=action.session['brief'] or '',
                                  factor_specifications=specifications, required_variables=[], expected_effect='',
                                  assumptions=[], rationale='', source='APPROVED_PROPOSAL')
    preparation = PreparationInput(hypothesis=hypothesis, settings=settings, research_validation_only=True)
    prepared = PreparationOutput.model_validate(await run_worker('prepare', action, {
        'input': preparation.model_dump(mode='json'), 'context': ctx.model_dump(mode='json'),
    }))
    if prepared.status != 'READY':
        raise ResearchError('INSUFFICIENT_COVERAGE', f'{prepared.data_detail} {prepared.model_detail}')
    experiment = await QlibExperimentBackend(action.events).execute(
        ExperimentInput(preparation=prepared, factor_specifications=specifications,
                        run_id=ctx.run_id, iteration_id=ctx.iteration_id, research_validation_only=True),
        ctx,
    )
    if experiment.execution_status != 'COMPLETED':
        raise ResearchError('OUTPUT_VALIDATION_FAILED', '训练 Worker 未确认完成')
    segments = experiment.training_metadata['segments']
    window = Window(start=segments['valid'][0], end=segments['valid'][1])
    verified = await run_worker('verify_predictions', action, {
        'experiment': experiment.model_dump(mode='json'), 'window': window.model_dump(mode='json'),
    })
    result = PredictionSet(experiment=experiment, window=window,
                           fit_window=Window(start=segments['train'][0], end=segments['train'][1]),
                           reserved_holdout=Window(start=settings.test_start, end=settings.test_end),
                           label=label_expression(settings.label_horizon_days), **verified)
    return Result(result, recorder_files(experiment.group_results,
                                         ('model.pkl', 'dataset_config.pkl', 'pred.pkl', 'label.pkl')),
                  {'validation_window': window.model_dump(mode='json'), **verified})


def analysis_check(action, params):
    require_types(action, ('PredictionSet',))
    source = action.artifacts[0]
    prediction = PredictionSet.model_validate(source['content'])
    window = getattr(params, 'window', None) or prediction.window
    if window.start < prediction.window.start or window.end > prediction.window.end:
        raise ResearchError('INCOMPATIBLE_ARTIFACT', '请求的窗口超出预测产物的验证区间')
    respect_holdout(action.session, window.end)
    action.metadata.update(window=window.model_dump(mode='json'), dataset=source['metadata']['dataset'])


async def signal(action, params, *, robust=False):
    data = await run_worker('robustness' if robust else 'signal', action, {
        'experiment': action.artifacts[0]['content']['experiment'], 'window': action.metadata['window'],
    })
    result = (RobustnessResult if robust else SignalResult).model_validate(data)
    return Result(result, evidence=data)


async def robustness(action, params):
    return await signal(action, params, robust=True)


def regime_check(action, params):
    analysis_check(action, params)
    source = action.metadata['dataset']
    current, _ = dataset(source['market'], source['pool'], source['fields'])
    if current != source:
        raise ResearchError('INCOMPATIBLE_DATASET', '分层使用的收盘行情已更新')
    action.metadata['regime_proxy'] = {'pool': source['pool'], 'method': 'lagged_universe_volatility',
                                       'uses_prices_before_window': True}


async def regime(action, params):
    data = await run_worker('regime', action, {
        'experiment': action.artifacts[0]['content']['experiment'], 'window': action.metadata['window'],
        'pool': action.metadata['regime_proxy']['pool'], 'lookback': params.lookback,
        'split_quantile': params.split_quantile,
    })
    return Result(RegimeResult.model_validate(data), evidence=data)


def paired_fit_losses(group_results):
    groups = {}
    for group in group_results:
        metrics = group['best_metrics']
        pair = next(((key, value, metrics['valid_' + key[6:]]) for key, value in metrics.items()
                     if key.startswith('train_') and 'valid_' + key[6:] in metrics), None)
        if pair is None:
            raise ResearchError('INSUFFICIENT_COVERAGE', '此模型的 Recorder 未记录配对的训练与验证损失')
        key, train_loss, validation_loss = pair
        groups[group['group']] = {'train_' + key[6:]: train_loss, 'valid_' + key[6:]: validation_loss,
                                  'validation_minus_train': validation_loss - train_loss}
    return groups


async def fit_diagnostics(action, params):
    groups = paired_fit_losses(action.artifacts[0]['content']['experiment']['group_results'])
    result = FitDiagnostics(method='train_validation_loss', groups=groups,
                            limitations=['验证集参与模型选择，损失差不能代替独立样本外检验。'])
    return Result(result, evidence=result.model_dump(mode='json'))


def portfolio_check(action, params):
    analysis_check(action, params)
    source = action.metadata['dataset']
    if action.session['market'] == 'stock':
        fields = {'$close', '$change', '$factor', '$volume', *source['fields']}
        action.metadata['portfolio_dataset'], _ = dataset(source['market'], source['pool'], fields)
        action.metadata['simulation'] = {
            'strategy': 'TopkDropoutStrategy', 'topk': 50, 'n_drop': 5,
            'deal_price': 'close', 'open_cost': 0.0005, 'close_cost': 0.0015,
            'benchmark': 'SH000905' if source['pool'] == 'csi500' else 'SH000300',
        }
    else:
        action.metadata['simulation'] = {'method': 'equal_weight_forward_return', 'top_fraction': 0.2, 'costs_modeled': False}


async def portfolio(action, params):
    prediction = PredictionSet.model_validate(action.artifacts[0]['content'])
    metadata = action.metadata['dataset']
    current, _ = dataset(metadata['market'], metadata['pool'], metadata['fields'])
    if current != metadata:
        raise ResearchError('INCOMPATIBLE_DATASET', '回测所需的行情版本与训练记录不一致')
    window = prediction.window
    # Historical PredictionSet artifacts already guarantee a validation prediction.
    prediction.experiment.training_metadata.setdefault('prediction_split', 'validation')
    result = await QlibEvaluationBackend(action.events).execute(
        EvaluationInput(experiment=prediction.experiment, evaluation_criteria={'isolate_recorder': True}), action.context,
    )
    if result.evaluation_status != 'COMPLETED' or {g['group'] for g in result.groups} != {'control', 'experiment'}:
        raise ResearchError('OUTPUT_VALIDATION_FAILED', '组合 Worker 缺少两组已完成的结果')
    output = PortfolioResult(mode=result.metadata['mode'], groups=result.groups, window=window,
                             settings=result.metadata, warnings=result.warnings)
    path = CHARTS_ROOT / action.context.run_id / f'{action.context.iteration_id}.json'
    curves = json.loads(path.read_text(encoding='utf-8'))
    if set(curves) != {'control', 'experiment'} or any(not series for series in curves.values()):
        raise ResearchError('OUTPUT_VALIDATION_FAILED', '组合曲线缺少有效数据')
    return Result(output, [path], {g['group']: g['metrics'] for g in result.groups})


def report_check(action, params):
    require_types(action, ('SignalEvaluation', 'RobustnessResult', 'RegimeResult', 'FitDiagnostics', 'BacktestResult', 'ValidatedFactor'),
                  maximum=20)
    if any(not artifact['evidence_ids'] for artifact in action.artifacts):
        raise ResearchError('REPORT_EVIDENCE_MISMATCH', '报告引用缺少可验证的证据记录')


async def report(action, params):
    findings = [{'artifact_id': item['id'], 'type': item['type'], 'evidence_ids': item['evidence_ids'],
                 'observations': {key: value for key, value in item['content'].items()
                                  if key in ('overall', 'subperiods', 'regimes', 'groups', 'finite_rows', 'total_rows')}}
                for item in action.artifacts]
    return Result(Report(question=params.question, findings=findings,
                         limitations=['结果基于经验证的已保存产物。保留测试集尚未用于迭代。']))


def save_check(action, params):
    require_types(action, ('ValidatedFactor',))


async def save_factor(action, params):
    artifact = action.artifacts[0]
    checked = ValidatedFactor.model_validate(artifact['content'])
    factor = checked.factor
    identifier = action.library.add(asset_type=action.session['market'], category='research', name=factor.name,
                                    expression=factor.expression, required_fields=checked.fields,
                                    description=factor.description, source=f'AutoAgent V2 {artifact["id"]}',
                                    research_key=f'v2:{artifact["id"]}', specification=factor.model_dump(mode='json'))
    return Result(SavedFactor(library_id=identifier, name=factor.name))


def branch_check(action, params):
    no_inputs(action, params)
    if len(action.parents) != 1 or action.parents[0]['status'] not in {'completed', 'failed', 'canceled'}:
        raise ResearchError('INCOMPATIBLE_ARTIFACT', '请选择一个已有终态的分支节点')


async def end_branch(action, params):
    return Result(BranchRecord(reason=params.reason, parent_node_id=action.parents[0]['id']))


def verify_output(value):
    # JSON rejects IEEE NaN/Inf anywhere, including fields in composite outputs.
    json.dumps(value.model_dump(mode='python'), default=str, allow_nan=False)


def default_registry():
    registry = Registry()
    definitions = (
        ('factor.construct', '保存可追溯的日频因子定义；仅检查表达式结构。', FactorInput, FactorInput, 'FactorSpec', construct_check, construct, 15, False),
        ('factor.validate', '接受因子定义或历史因子产物，在指定标的池和窗口运行 Qlib 抽样。', FactorCheck, ValidatedFactor, 'ValidatedFactor', factor_precheck, validate_factor, 120, True),
        ('model.train', '读取已验证因子，训练对照与实验模型，提交验证集预测；保留测试集。', TrainInput, PredictionSet, 'PredictionSet', train_precheck, train, 2700, True),
        ('signal.evaluate', '读取一份预测，计算共同样本上的 IC 和 Rank IC。', AnalyzeInput, SignalResult, 'SignalEvaluation', analysis_check, signal, 180, True),
        ('signal.robustness', '在预测验证窗内按时间分半，测量两组 Rank IC 稳定性。', AnalyzeInput, RobustnessResult, 'RobustnessResult', analysis_check, robustness, 180, True),
        ('signal.regime_analysis', '用滞后标的池波动率分层，计算高波动和低波动信号指标。', RegimeInput, RegimeResult, 'RegimeResult', regime_check, regime, 240, True),
        ('model.overfitting_diagnostics', '读取训练和验证损失，诊断拟合差距。', EmptyInput, FitDiagnostics, 'FitDiagnostics', analysis_check, fit_diagnostics, 60, False),
        ('portfolio.backtest', '读取验证预测运行股票组合回测；期货运行研究性收益模拟。', EmptyInput, PortfolioResult, 'BacktestResult', portfolio_check, portfolio, 600, True),
        ('research.generate_report', '从已验证证据产物编制带引用的结果摘要。', ReportInput, Report, 'ResearchReport', report_check, report, 30, False),
        ('factor.save', '将已验证的因子保存至当前账号的因子库。', EmptyInput, SavedFactor, 'SavedFactor', save_check, save_factor, 30, False),
        ('research.end_branch', '终止指定分支节点的新后继操作，保留已执行的历史。', BranchEnd, BranchRecord, 'BranchRecord', branch_check, end_branch, 30, False),
    )
    for identifier, description, input_schema, output_schema, artifact_type, precheck, executor, timeout, worker in definitions:
        registry.register(Capability(identifier, description, input_schema, output_schema, artifact_type, precheck,
                                     executor, verify_output, timeout_seconds=timeout, worker=worker))
    return registry
