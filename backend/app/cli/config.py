"""Parse and freeze launch settings before importing the research runtime."""

import hashlib
import json
import os
import re
from datetime import date
from pathlib import Path
from typing import Literal

import yaml
from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from typing import Annotated

from app.integrations.qlib.run_protocol import PortfolioSettings, RunProtocol
from app.research_v2.mode import ResearchMode

BACKEND = Path(__file__).resolve().parents[2]
ROOT = BACKEND.parent
PROFILE_FILE = BACKEND / 'configs' / 'benchmark' / 'rd_agent_factor.yaml'
PROFILE_NAME = 'rd_agent_factor'
WINDOW_KEYS = ('train_start', 'train_end', 'valid_start', 'valid_end', 'test_start', 'test_end')
DIGEST = Annotated[str, StringConstraints(pattern=r'^[a-f0-9]{64}$')]
MARKETS = ('test250', 'csi300', 'csi500', 'all', 'main_dev')
AUTONOMOUS_GOAL = (
    '在给定金融市场、公开数据、初始因子库和固定评价环境下，自主发现能够改善收益预测及'
    '投资组合表现的新因子。自行提出下一项研究假设，设计实验，根据已有证据调整方向。'
)


class Settings(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True, allow_inf_nan=False)


class Acceptance(Settings):
    metric: Literal['IC', 'ICIR', 'Rank IC', 'Rank ICIR', 'ARR', 'IR', 'MDD', 'CR'] = 'Rank IC'
    minimum: float = 0
    min_delta: float = Field(default=0, ge=0)


class Holdout(Settings):
    stock_root: Path
    start: date
    end: date
    sha256: DIGEST


class LaunchOptions(Settings):
    research_mode: ResearchMode = ResearchMode.ADAPTIVE
    hypothesis: str | None = Field(default=None, min_length=1, max_length=4000)
    hypotheses: list[Annotated[str, StringConstraints(min_length=1, max_length=4000)]] = Field(default_factory=list, max_length=100)
    research_preferences: str = Field(default='', max_length=1000)
    profile: Literal['rd_agent_factor'] | None = None
    protocol: Literal['rd_agent_reproduction', 'independent_holdout', 'research'] | None = None
    market: Literal['test250', 'csi300', 'csi500', 'all', 'main_dev'] | None = None
    run_name: str | None = Field(default=None, pattern=r'^[a-zA-Z0-9][a-zA-Z0-9_-]{0,79}$')
    max_iterations: int = Field(default=3, ge=1, le=100)
    budget_hours: float | None = Field(default=None, gt=0, le=168)
    seed: int = Field(default=42, ge=0, le=2147483647)
    dataset_root: Path | None = None
    dataset_version: str | None = None
    dataset_sha256: DIGEST | None = None
    allowed_fields: list[str] | None = None
    allowed_stages: list[str] | None = None
    settings: dict = Field(default_factory=dict)
    portfolio: PortfolioSettings | None = None
    factor_policy: Literal['fixed_baseline', 'cumulative'] | None = None
    acceptance: Acceptance | None = None
    holdout: Holdout | None = None


def read_yaml(path):
    value = yaml.safe_load(path.read_text(encoding='utf-8-sig'))
    if not isinstance(value, dict):
        raise ValueError('配置文件必须为 YAML/JSON 对象。')
    return value


def write_json(path, value):
    payload = json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False)
    temp = path.with_name(path.name + '.tmp')
    temp.write_text(payload + '\n', encoding='utf-8')
    temp.replace(path)


def digest_json(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def root_path(path, base):
    return (base / path).resolve()


def configure_process(run, asset_type, dataset_root, worker, *, output=None, load_project_env=True):
    if load_project_env:
        load_dotenv(ROOT / '.env', override=False)
    os.environ.update(QUANT_STATE_ROOT=str(run), QUANT_FACTOR_DB=str(run / 'factor_library.sqlite3'),
                      QUANT_ARTIFACT_ROOT=str(output or run / 'outputs'), AUTOQUANT_HEADLESS='1',
                      AUTOQUANT_HEADLESS_PROTOCOL=worker.model_dump_json(), QUANT_COMPUTE_SLOTS='1',
                      QUANT_TRIAL_MODE='0')
    os.environ['QUANT_FUTURE_DATA_ROOT' if asset_type == 'future' else 'QUANT_STOCK_DATA_ROOT'] = str(dataset_root)


def dataset_root_for(asset_type, explicit):
    load_dotenv(ROOT / '.env', override=False)
    folder, key = ('futures', 'QUANT_FUTURE_DATA_ROOT') if asset_type == 'future' else ('stock', 'QUANT_STOCK_DATA_ROOT')
    default = root_path(Path(os.environ.get('QUANT_DATASETS_ROOT', 'datasets')), ROOT) / folder
    override = os.environ.get(key)
    return explicit or (root_path(Path(override).expanduser(), ROOT) if override else default)


def dataset_fingerprint(root, market):
    """Hash actual field files plus calendar, membership and metadata with stable paths."""
    native = (root / 'qlib_cn/features/sh000300/close.day.bin').is_file()
    features = 'qlib_cn/features' if native else 'features'
    sections = (root / 'qlib_cn' / 'calendars' / 'day.txt',
                root / 'qlib_cn' / 'instruments' / (market + '.txt'), root / features / 'catalog.json')
    if any(not p.is_file() for p in sections):
        raise ValueError(f'缺少 {market} 日历、标的池或特征目录，请设置实际数据路径。')
    folders = (features, 'qlib_cn/calendars', 'qlib_cn/instruments')
    files = {*sections, *(p for folder in folders for p in (root / folder).rglob('*') if p.is_file())}
    key_root = root
    if native:
        key_root = root / 'qlib_cn'
        files.discard(sections[2])

    def key(path):
        relative = path.relative_to(key_root).as_posix()
        return relative.casefold() if native else relative

    digest = hashlib.sha256()
    resolved_root = root.resolve()
    checked_directories = set()
    for path in sorted(files, key=key):
        if path.parent not in checked_directories:
            if not path.parent.resolve().is_relative_to(resolved_root):
                raise ValueError('数据清单目录越过冻结数据根目录。')
            checked_directories.add(path.parent)
        if path.is_symlink():
            raise ValueError('数据清单文件越过冻结数据根目录。')
        with path.open('rb') as stream:
            file_hash = hashlib.file_digest(stream, 'sha256').hexdigest()
        digest.update(f'{key(path)}\0{file_hash}\n'.encode())
    days = [date.fromisoformat(line) for line in sections[0].read_text(encoding='utf-8-sig').splitlines() if line]
    if not days or days != sorted(set(days)):
        raise ValueError('行情日历为空、乱序或含重复日期。')
    return digest.hexdigest(), days


def validate_csi300_membership(root, periods):
    instruments = root / 'qlib_cn' / 'instruments'
    if not (instruments / 'all.txt').is_file():
        raise ValueError('固定组合协议需要 Qlib 全市场行情清单 all.txt。')
    path = instruments / 'csi300.txt'
    members = []
    for line in path.read_text(encoding='utf-8-sig').splitlines():
        if not line.strip():
            continue
        code, start, end = line.split()
        members.append((code, date.fromisoformat(start), date.fromisoformat(end)))
    if any(start > end for _, start, end in members):
        raise ValueError('CSI300 成分历史包含无效成员区间。')
    covers = [{code for code, first, last in members if first <= end and last >= start} for start, end in periods]
    changes = any(periods[0][0] < day < periods[-1][1] for _, start, end in members for day in (start, end))
    if any(not active for active in covers) or not changes:
        raise ValueError('CSI300 需要覆盖各冻结窗口且可随时间变化的历史成员。')


def load_options(args):
    data = read_yaml(args.config) if args.config else {}
    base = args.config.resolve().parent if args.config else Path.cwd()
    if data.get('dataset_root'):
        data['dataset_root'] = root_path(Path(data['dataset_root']).expanduser(), base)
    if data.get('holdout') and 'stock_root' in data['holdout']:
        data['holdout']['stock_root'] = root_path(Path(data['holdout']['stock_root']).expanduser(), base)
    for key in ('hypothesis', 'profile', 'market', 'max_iterations', 'budget_hours', 'seed', 'run_name', 'research_mode'):
        value = getattr(args, key, None)
        if value is not None:
            data[key] = value
    return LaunchOptions.model_validate(data)


def select_protocol(options, command):
    profile = read_yaml(PROFILE_FILE) if options.profile else None
    if command == 'benchmark' and not (profile or options.protocol == 'independent_holdout'):
        raise ValueError('Benchmark 需要 --profile rd_agent_factor 或 independent_holdout 配置。')
    protocol = options.protocol or ('rd_agent_reproduction' if profile else 'research')
    if (protocol == 'rd_agent_reproduction') != bool(profile):
        raise ValueError('rd_agent_reproduction 与 rd_agent_factor profile 必须配套使用。')
    if (protocol == 'independent_holdout') != bool(options.holdout):
        raise ValueError('independent_holdout 需要独立 holdout 配置。')
    if profile:
        if options.settings or options.portfolio or (options.market and options.market != profile['dataset_market']):
            raise ValueError('该 Profile 的模型、股票池、切分和组合配置已冻结。')
    default_stock = 'csi300' if (dataset_root_for('stock', options.dataset_root) /
                                 'qlib_cn/dataset_manifest.json').is_file() else 'test250'
    market = (profile['dataset_market'] if profile else options.market or options.settings.get('market') or default_stock)
    asset_type = 'future' if market == 'main_dev' else 'stock'
    if options.holdout and asset_type != 'stock':
        raise ValueError('当前独立 Holdout 协议仅支持股票。')
    if options.portfolio and asset_type == 'future':
        raise ValueError('期货研究模拟不使用股票组合参数。')
    portfolio = options.portfolio or PortfolioSettings(benchmark='SH000905' if market == 'csi500' else 'SH000300')
    worker = RunProtocol(seed=options.seed, portfolio=portfolio)
    if profile:
        worker = RunProtocol.model_validate({**profile['worker'], 'seed': options.seed})
    if market not in MARKETS:
        raise ValueError('不支持的标的池。')
    return profile, protocol, market, asset_type, worker


def freeze_options(options, command, profile, protocol, market, asset_type, worker, root, *, verified_sha256=None):
    from app.integrations.qlib.feature_catalog import list_available_features
    from app.modules.preparation.contracts import PreparationSettings
    from app.modules.preparation.settings import default_preparation_settings
    from app.services.factor_library import FIELD, builtins, validate_factor

    if verified_sha256:
        days = [date.fromisoformat(line) for line in (root / 'qlib_cn/calendars/day.txt').read_text(
            encoding='utf-8-sig').splitlines() if line]
        if not days or days != sorted(set(days)):
            raise ValueError('行情日历为空、乱序或含重复日期。')
        data_hash = verified_sha256
    else:
        data_hash, days = dataset_fingerprint(root, market)
    strict = protocol != 'research'
    if strict and not (options.dataset_version and options.dataset_sha256):
        raise ValueError('固定协议需要 dataset_version 和实际行情文件的 dataset_sha256。')
    if options.dataset_sha256 and data_hash != options.dataset_sha256:
        raise ValueError(f'行情 SHA-256 与冻结值不符，发现 {data_hash}。')
    custom = profile['settings'] if profile else options.settings
    if set(custom) & {'baseline_factors', 'baseline_factor_ids'}:
        raise ValueError('初始基线由运行协议提供。')
    if any(custom.get(k, v) != v for k, v in {'market': market, 'asset_type': asset_type}.items()):
        raise ValueError('配置的资产或标的池存在冲突。')
    defaults = default_preparation_settings(asset_type, market).model_dump(mode='json')
    settings = PreparationSettings.model_validate({**defaults, 'label_horizon_days': 1, **custom})
    periods = [(getattr(settings, WINDOW_KEYS[i]), getattr(settings, WINDOW_KEYS[i+1])) for i in range(0, 6, 2)]
    if periods[0][0] < days[0] or periods[-1][1] > days[-1] or any(
        sum(start <= day <= end for day in days) < settings.label_horizon_days + 2 for start,end in periods
    ):
        raise ValueError('交易日历无法覆盖所配置的训练、验证或反馈区间。')
    if profile:
        validate_csi300_membership(root, periods)
    if options.holdout:
        holdout = options.holdout
        if (holdout.stock_root.is_relative_to(root) or root.is_relative_to(holdout.stock_root)
                or days[-1] >= holdout.start or holdout.start > holdout.end):
            raise ValueError('开发数据需要独立目录，且开发交易日历不得触及 Holdout。')
        holdout_hash, holdout_days = dataset_fingerprint(holdout.stock_root, market)
        if holdout_hash != holdout.sha256:
            raise ValueError('保留行情文件的 SHA-256 与独立协议不符。')
        if (holdout_days[0] > settings.train_start or holdout_days[-1] <= holdout.end
                or sum(holdout.start <= day <= holdout.end for day in holdout_days) < settings.label_horizon_days + 2):
            raise ValueError('保留行情需要覆盖冻结训练起点、保留区间和回测尾日。')
        # Qlib day bins begin with a float32 calendar offset followed by one float32 per session.
        import struct
        native_features = root / 'qlib_cn' / 'features'
        binaries = (native_features.glob('*/*.day.bin') if (native_features / 'sh000300/close.day.bin').is_file()
                    else (root / 'features').glob('*.day/*.bin'))
        for binary in binaries:
            size = binary.stat().st_size
            if size < 8 or size % 4:
                raise ValueError('开发行情文件的日频格式无效。')
            with binary.open('rb') as stream:
                offset, = struct.unpack('<f', stream.read(4))
            if not offset.is_integer() or offset < 0 or offset + size // 4 - 1 > len(days):
                raise ValueError('开发行情文件的数值长度超过独立开发日历。')
    present = {item['name'] for item in list_available_features(asset_type)}
    allowed = {value.lstrip('$').lower() for value in (present if options.allowed_fields is None else options.allowed_fields)}
    if not allowed or not allowed <= present:
        raise ValueError('冻结特征包含未安装的字段或没有可用字段。')
    initial = builtins()
    if profile:
        initial = [
            {'id': f'rd-alpha20:{name}', 'name': name, 'expression': expression,
             'required_fields': sorted({m.lower() for m in FIELD.findall(expression)}), 'category': 'base',
             'asset_type': 'stock', 'description': '', 'source': 'RD-Agent v0.7.0 / Table 5'}
            for name, expression in profile['alpha20'].items()
        ]
    for entry in initial:
        validate_factor(entry['name'], entry['expression'], entry['required_fields'], asset_type)
        if not {field.lstrip('$') for field in entry['required_fields']} <= allowed:
            raise ValueError(f'初始基线因子 {entry["name"]} 的字段超出冻结目录。')
    tasks = list(dict.fromkeys(q.strip() for q in ([options.hypothesis] if options.hypothesis else []) + options.hypotheses if q.strip()))
    autonomous = command == 'benchmark' and profile is not None and not tasks
    if (not tasks and not autonomous) or (command == 'research' and len(tasks) != 1):
        raise ValueError('research 需要一个初始研究问题。')
    from app.research_v2.stages import registered_stage_registry

    supported = set(registered_stage_registry().entries)
    stages = sorted(supported if options.allowed_stages is None else set(options.allowed_stages))
    if not stages or not set(stages) <= supported:
        raise ValueError('冻结 Stage 列表含未知操作或为空。')
    budget_driven = options.research_mode == ResearchMode.BUDGET_DRIVEN
    if budget_driven and len(tasks) != 1:
        raise ValueError('预算驱动模式需要一个明确的研究问题。')
    return dict(
        command=command, protocol=protocol, protocol_version=profile['protocol_version'] if profile else protocol + '-1',
        profile=options.profile, reference_release=profile['reference_release'] if profile else None,
        reference_commit=profile['reference_commit'] if profile else None, hypotheses=tasks,
        autonomous=autonomous, autonomous_goal=AUTONOMOUS_GOAL if autonomous else None,
        candidate_limit=5 if autonomous else None,
        research_preferences=options.research_preferences, max_iterations=options.max_iterations,
        research_mode=options.research_mode.value,
        budget_hours=options.budget_hours or (0.5 if budget_driven else 1),
        dataset_root=str(root), dataset_version=options.dataset_version,
        dataset_sha256=data_hash, allowed_fields=sorted(allowed), allowed_stages=stages,
        settings=settings.model_dump(mode='json'), worker=worker.model_dump(mode='json'),
        factor_policy=options.factor_policy or ('cumulative' if budget_driven else
                                                 profile['factor_policy'] if profile else 'fixed_baseline'),
        acceptance=(options.acceptance or Acceptance.model_validate(profile['acceptance'] if profile else {})).model_dump(),
        holdout=options.holdout.model_dump(mode='json') if options.holdout else None,
        initial_factors=initial,
    )


def validate_name(run_name):
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,79}', run_name):
        raise ValueError('运行名称只支持字母、数字、下划线和短横线。')
