"""Check local market coverage and sample validated Qlib factor expressions."""
import asyncio
import re
import unicodedata
from pathlib import Path
from app.core.config import STOCK_DATA_ROOT, FUTURE_DATA_ROOT
from app.contracts.base import ExecutionContext
from app.contracts.research import PreparationInput, PreparationOutput, PreparedFactor, PreparedRequirement
from app.integrations.qlib.labels import label_description, label_expression, last_signal_day
from app.integrations.qlib.feature_catalog import FEATURE_ROOT, FUTURE_FEATURE_ROOT, available_fields, load_catalog
from app.integrations.qlib.expressions import compile_expression
from app.integrations.qlib.feature_store import feature_provider_options
from app.integrations.qlib.guarded_ops import GUARDED_OPERATORS
from app.services.factor_library import builtins, validate_factor

DATA_ROOT = STOCK_DATA_ROOT  # Compatibility export for existing integrations.
DATA_DIR = DATA_ROOT / "qlib_cn"
SUPPORTED = {"$open", "$high", "$low", "$close", "$volume", "$change", "$factor"}
ALIASES = {"open":"$open", "high":"$high", "low":"$low", "close":"$close", "volume":"$volume", "vwap":"$vwap", "开盘价":"$open", "最高价":"$high", "最低价":"$low", "收盘价":"$close", "成交量":"$volume"}
INSTRUMENT_ALIASES = {"期货池列表", "期货池", "期货合约池", "期货合约池列表", "期货合约池成分", "期货合约池成分列表", "期货合约列表", "合约列表", "股票池列表", "股票池", "标的列表", "股票列表", "证券列表", "股票池成分", "股票池成分列表", "instruments", "instrument list", "stock universe", "universe"}
CALENDAR_ALIASES = {"交易日历", "交易日", "交易日期", "trading calendar", "trading days", "calendar"}
INSTRUMENT_CALENDAR_ALIASES = {"股票池与交易日历", "股票池和交易日历", "股票池及交易日历", "标的列表与交易日历", "标的和交易日历", "股票池与交易日", "股票池和交易日", "universe and trading calendar"}
LABEL_ALIASES = {"未来收益标签", "未来收益率标签", "前瞻收益标签", "未来收益", "预测目标", "收益标签", "future return label", "forward return label"}
LABEL_EXPRESSION = label_expression(1)

def missing_stock_feature_files(feature_root, instruments, fields):
    """Find absent fields for instruments having local close data.

    Historical universe listings can include codes with no local price file;
    Qlib normally produces no rows for those, so they are excluded here.
    """
    missing = {}
    root = Path(feature_root)
    native = (root / 'sh000300' / 'close.day.bin').is_file()

    def feature_file(code, field):
        if native:
            return root / code.lower() / f'{field}.day.bin'
        return root / f'{field}.day' / f'{code.lower()}.bin'

    instruments = [code for code in instruments if feature_file(code, 'close').is_file()]
    for field in fields:
        name = field.lstrip('$').lower()
        absent = [code for code in instruments if not feature_file(code, name).is_file()]
        if absent:
            missing[field] = absent
    return missing

def canonical(field: str, asset_type: str = 'stock') -> str:
    raw = unicodedata.normalize('NFKC', field).strip()
    value = raw.lower()
    bare = value.lstrip('$')
    base_no_paren = re.sub(r'\([^()]*\)', '', value).strip().lstrip('$')
    catalog = load_catalog(asset_type)
    supported_names = {item['name'] for item in catalog}
    # Direct match on name or alias (with or without leading $ / parenthesized unit)
    for item in catalog:
        aliases = {alias.lower() for alias in item.get('aliases', [])}
        if bare == item['name'] or value in aliases or base_no_paren == item['name'] or base_no_paren in aliases:
            return '$' + item['name']
    # Match single explicit $field token embedded in a descriptive label like "日换手率 ($turnover_rate)"
    embedded = {m.lower().lstrip('$') for m in re.findall(r'\$[A-Za-z_][A-Za-z0-9_]*', raw)}
    if len(embedded) == 1:
        token = next(iter(embedded))
        if token in supported_names:
            return '$' + token
    return ALIASES.get(value, ALIASES.get(base_no_paren, value))

def requested_market(value: str) -> str | None:
    value = re.sub(r'\s+', '', value.lower())
    match = re.fullmatch(r'(test250|测试250|csi300|csi500|沪深300|中证500)(?:指数)?(?:成分股(?:列表|名单)?|股票池|标的列表)', value)
    if not match: return None
    return 'test250' if match.group(1) in ('test250', '测试250') else 'csi300' if match.group(1) in ('csi300', '沪深300') else 'csi500'

def requested_benchmark(value: str) -> str | None:
    cleaned = re.sub(r'\([^()]*\)', '', unicodedata.normalize('NFKC', value)).strip().lower()
    cleaned = re.sub(r'\s+', '', cleaned)
    specific = re.fullmatch(
        r'(sh000300|000300\.sh|csi300|沪深300|sh000905|000905\.sh|csi500|中证500)'
        r'(?:指数)?(?:同期)?(?:[一单五15](?:个?交易)?日)?(?:基准)?(?:日线|行情|价格|收盘价|收益(?:率)?|超额收益基准)',
        cleaned,
    )
    if specific:
        token = specific.group(1)
        return 'SH000905' if token in ('sh000905', '000905.sh', 'csi500', '中证500') else 'SH000300'
    if re.fullmatch(r'(?:市场|回测|评估)?基准(?:指数)?(?:同期)?(?:[一单五15](?:个?交易)?日)?(?:行情|价格|收盘价|收益(?:率)?)?', cleaned):
        return 'ANY'
    return None

def metadata_kind(value: str) -> str | None:
    if requested_market(value): return 'instruments'
    if requested_benchmark(value): return 'benchmark'
    if value in INSTRUMENT_CALENDAR_ALIASES: return 'instruments_and_calendar'
    if value in INSTRUMENT_ALIASES: return 'instruments'
    if value in CALENDAR_ALIASES: return 'calendar'
    parts = [part.strip() for part in re.split(r'\s+and\s+|与|和|及|、|/', value) if part.strip()]
    if len(parts) > 1 and all(part in INSTRUMENT_ALIASES | CALENDAR_ALIASES for part in parts):
        if any(part in INSTRUMENT_ALIASES for part in parts) and any(part in CALENDAR_ALIASES for part in parts): return 'instruments_and_calendar'
    return None

def named_return_days(value: str) -> str | None:
    match = re.fullmatch(r'future_(?:return_([0-9]+)d|([0-9]+)d_return)', value)
    return (match[1] or match[2]) if match else None


def label_base(name: str) -> str | None:
    """Recognize an exact label name, optionally followed by a parenthesized qualifier."""
    value = unicodedata.normalize('NFKC', name).strip().lower()
    if value in ('forward_return_t1_t2', 'forward_return_t1_t6'): return 'forward return label'
    if named_return_days(value) is not None: return 'future return label'
    if value in LABEL_ALIASES: return value
    match = re.fullmatch(r'([^()]+)\(([^()]+)\)', value)
    if not match or match.group(1).strip() not in LABEL_ALIASES: return None
    qualifier = re.sub(r'\s+', '', match.group(2))
    if not re.fullmatch(r'(?:默认|默认标签|默认收益|(?:默认)?(?:单日|一日|1日|1个交易日|五日|5日|[五5]个交易日)(?:收益(?:率)?(?:标签)?)?|t\+\d+(?:日)?收盘(?:价)?(?:至|到|[-~—])t\+\d+(?:日)?收盘(?:价)?(?:(?:的)?(?:单日|一日|1日|1个交易日|五日|5日|[五5]个交易日)收益(?:率)?(?:标签)?)?)', qualifier):
        return None
    return match.group(1).strip()


def label_matches_horizon(name: str, description: str, horizon_days: int) -> bool:
    base = label_base(name)
    if not base or horizon_days not in (1, 5):
        return False
    name = unicodedata.normalize('NFKC', name).strip().lower()
    named_days = named_return_days(name)
    if named_days is not None:
        if named_days.lstrip('0') != str(horizon_days):
            return False
        name = base
    if name.startswith('forward_return_t1_t'):
        if name != f'forward_return_t1_t{horizon_days + 1}':
            return False
        name = base
    qualifier = name[len(base):].strip(' ()')
    text = re.sub(r'\s+', '', unicodedata.normalize('NFKC', qualifier + ' ' + description).lower())
    text = re.sub(r'(?:不支持|不使用|不采用|不要求)(?:五|5)日(?:收益(?:率)?(?:标签)?|标签)', '', text)
    unspecified = any(term in text for term in ('持有期未指定', '持有期待确认', '周期未指定', '周期待确认', '期限未指定', '期限待确认'))
    if unspecified:
        text = re.sub(r'(?:例如|比如|举例).*?(?=但|却|仍|要求|必须|[;；。.!！？?]|$)', '', text)
    end = 1 + horizon_days
    text = text.replace(label_expression(horizon_days).lower().replace(' ', ''), '')
    text = re.sub(rf't\+1(?:日)?(?:的)?(?:收盘(?:价)?|close)(?:至|到|[-~—→]|to)t\+{end}(?:日)?(?:的)?(?:收盘(?:价)?|close)', '', text)
    text = re.sub(rf'\$?close_\{{?t\+{end}\}}?/\$?close_\{{?t\+1\}}?-1(?![\d.])', '', text)
    number = '(?:1|一|单)' if horizon_days == 1 else '(?:5|五)'
    word = 'one' if horizon_days == 1 else 'five'
    if horizon_days == 5:
        text = re.sub(r'(?:未来|接下来|随后)(?:的)?(?:一|1)周|下(?:一)?个?交易周|next(?:trading)?week', '', text)
    text = re.sub(rf'(?<![\d一二三四五六七八九十百]){number}(?:个?交易日|日|天)', '', text)
    text = re.sub(rf'(?<!\d)(?:{word}|{horizon_days})[- ]?(?:trading)?days?', '', text)
    # Anything still specifying a horizon or execution time conflicts with this target.
    return not re.search(r't[+-]\d+|(?:\d+|[一二三四五六七八九十百]+)(?:个?交易日|日|天|个?周|个?月|(?:trading)?days?)'
                         r'|次日|翌日|隔日|当日|下周|下月|明日|明天|当天|开盘|收盘后|open|week|month', text)


def label_uses_default(name: str, description: str) -> bool:
    return label_matches_horizon(name, description, 1)


class QlibPreparationBackend:
    def __init__(self, events=None, data_dir=DATA_DIR):
        self.events, self.data_dir, self.lock = events, Path(data_dir), asyncio.Lock()

    async def prepare(self, inp: PreparationInput, context: ExecutionContext) -> PreparationOutput:
        async with self.lock:
            return await asyncio.to_thread(self._prepare, inp, context)

    def _prepare(self, inp: PreparationInput, context: ExecutionContext) -> PreparationOutput:
        settings = inp.settings
        asset_type = settings.asset_type
        data_end = settings.valid_end if inp.research_validation_only else settings.test_end
        data_dir = FUTURE_DATA_ROOT / 'qlib_cn' if asset_type == 'future' else self.data_dir
        feature_root = FUTURE_FEATURE_ROOT if asset_type == 'future' else FEATURE_ROOT
        model_status, model_detail = "READY", f"{settings.model} 模型库已安装；模型尚未训练，也没有预训练权重。"
        names = ["KMID", "KLEN", "KMID2", "KUP", "KUP2", "KLOW", "KLOW2", "KSFT", "KSFT2", "OPEN0", "HIGH0", "LOW0"] + [f"{operator}{window}" for operator in ("ROC", "MA") for window in (5, 10, 20, 60)]
        expressions = ["($close-$open)/$open", "($high-$low)/$open", "($close-$open)/($high-$low+1e-12)", "($high-Greater($open, $close))/$open", "($high-Greater($open, $close))/($high-$low+1e-12)", "(Less($open, $close)-$low)/$open", "(Less($open, $close)-$low)/($high-$low+1e-12)", "(2*$close-$high-$low)/$open", "(2*$close-$high-$low)/($high-$low+1e-12)", "$open/$close", "$high/$close", "$low/$close"]
        for operator in ("ROC", "MA"):
            for window in (5, 10, 20, 60):
                expressions.append({"ROC": f"Ref($close, {window})/$close", "MA": f"Mean($close, {window})/$close", "STD": f"Std($close, {window})/$close", "MAX": f"Max($high, {window})/$close"}[operator])
        try:
            if settings.model == "LightGBM":
                from qlib.contrib.model.gbdt import LGBModel
                model = LGBModel(max_depth=settings.max_depth, num_leaves=settings.num_leaves, learning_rate=settings.learning_rate, num_boost_round=settings.num_boost_round, early_stopping_rounds=settings.early_stopping_rounds)
            elif settings.model == "XGBoost":
                from qlib.contrib.model.xgboost import XGBModel
                model = XGBModel(max_depth=settings.max_depth, learning_rate=settings.learning_rate)
            elif settings.model == "LinearModel":
                from app.integrations.qlib.models import create_tabular_model
                model = create_tabular_model(settings, 20)
            elif settings.model == "MLP":
                from app.integrations.qlib.models import create_tabular_model
                model = create_tabular_model(settings, 20)
            else:
                raise RuntimeError(f"模型 {settings.model} 尚未接入")
            del model
            from qlib.contrib.data.loader import Alpha158DL
            expressions, names = Alpha158DL.get_feature_config({"kbar":{}, "price":{"windows":[0],"feature":["OPEN","HIGH","LOW"]}, "rolling":{"windows":[5,10,20,60],"include":["ROC","MA"]}})
        except Exception:
            model_status, model_detail = "FAILED", "模型库或 Qlib 不可用，请检查后端依赖。"

        baseline = settings.baseline_factors if settings.baseline_factors is not None else builtins()
        if not baseline: raise ValueError('对照组至少需要一个因子')
        for factor in baseline:
            validate_factor(factor['name'], factor['expression'], factor['required_fields'], asset_type)
        names = [f['name'] for f in baseline]
        expressions = [f['expression'] for f in baseline]
        fieldsets = []
        for name, expr in zip(names, expressions):
            fieldsets.append((name, "对照因子", sorted(set(re.findall(r"\$[A-Za-z_][A-Za-z0-9_]*", expr))), expr))
        for factor in inp.hypothesis.factor_specifications:
            # Only factor-specific declarations and fields in its expression belong to this factor.
            fields = sorted({canonical(f, asset_type) for f in factor.required_fields} | {f.lower() for f in re.findall(r"\$[A-Za-z_][A-Za-z0-9_]*", factor.qlib_expression or "")})
            if not fields: fields = ["未明确所需数据"]
            fieldsets.append((factor.factor_name, "新因子", fields, factor.qlib_expression))
        requirements = [(item.name, label_base(item.name) or canonical(item.name, asset_type), item.description) for item in inp.hypothesis.data_requirements]
        global_fields = {field for name, field, _ in requirements if not metadata_kind(field) and field not in LABEL_ALIASES}
        global_fields.add('$close')
        # Qlib Exchange uses $change to apply its price-limit approximation.
        needs_trading_rules = any(metadata_kind(field) and any(term in desc for term in ('涨跌停', '停牌', '可交易')) for _, field, desc in requirements)
        if needs_trading_rules: global_fields.update({'$close', '$change', '$volume', '$factor'})
        all_fields = {f for _, _, fields, _ in fieldsets for f in fields} | global_fields
        supported = available_fields(asset_type)
        supported_fields = sorted(all_fields & supported)
        field_ok = {field: False for field in all_fields}
        missing_files = {}
        instruments_ok = False
        calendar_ok = False
        label_ok = False
        benchmark_code = 'SH000905' if settings.market == 'csi500' else 'SH000300'
        benchmark_ok = False
        data_detail = ""
        expression_errors = {}
        try:
            if model_status != "READY": raise RuntimeError("Qlib 不可用")
            import qlib
            from qlib.data import D
            from qlib.tests.data import GetData
            from qlib.utils import exists_qlib_data
            if asset_type == 'future':
                if not (data_dir / 'calendars' / 'day.txt').is_file() or not (data_dir / 'instruments' / 'main_dev.txt').is_file():
                    raise RuntimeError('期货日历或开发池文件缺失，请生成期货开发池')
            else:
                data_dir.mkdir(parents=True, exist_ok=True)
            if inp.research_validation_only or asset_type == 'future' or (data_dir == DATA_DIR and feature_root.is_dir()):
                if not (data_dir / 'calendars' / 'day.txt').is_file() or not (data_dir / 'instruments' / 'all.txt').is_file():
                    raise RuntimeError('交易日历或股票池文件缺失')
                if not all((feature_root / 'sh000300' / (field + '.day.bin')).is_file()
                           or any((feature_root / (field + '.day')).glob('*.bin'))
                           for field in ('open', 'high', 'low', 'close', 'volume', 'change', 'factor')):
                    raise RuntimeError('字段数据目录不完整')
            elif not exists_qlib_data(data_dir):
                GetData(delete_zip_file=True).qlib_data(target_dir=str(data_dir), region="cn", interval="1d", delete_old=False, exists_skip=True)
            options = (feature_provider_options(data_dir, feature_root)
                       if (asset_type == 'future' or data_dir == DATA_DIR) and feature_root.is_dir()
                       else {'custom_ops': list(GUARDED_OPERATORS)})
            qlib.init(provider_uri=str(data_dir), region="cn", kernels=1, **options)
            calendar = D.calendar(freq="day")
            if not len(calendar): raise RuntimeError("交易日历为空")
            from datetime import timedelta
            if calendar[0].date() > settings.train_start + timedelta(days=7) or calendar[-1].date() < data_end - timedelta(days=7):
                raise RuntimeError("数据日期未覆盖所设区间")
            instruments = D.list_instruments(D.instruments(settings.market), start_time=str(settings.train_start), end_time=str(data_end), freq="day", as_list=True)
            if settings.instrument_limit:
                instruments = instruments[:settings.instrument_limit]
            sample = instruments[:min(5, settings.instrument_limit or 5)]
            if not sample: raise RuntimeError("未找到所选股票池的标的")
            if asset_type == 'stock' and data_dir == DATA_DIR and feature_root.is_dir():
                missing_files = missing_stock_feature_files(feature_root, instruments, supported_fields)
            segments = [(settings.train_start, settings.train_end), (settings.valid_start, settings.valid_end)]
            if not inp.research_validation_only:
                segments.append((settings.test_start, settings.test_end))
            calendar_ok = all(any(start <= day.date() <= end for day in calendar) for start, end in segments)
            instruments_ok = all(bool(D.list_instruments(D.instruments(settings.market), start_time=str(start), end_time=str(end), freq="day", as_list=True)) for start, end in segments)
            checked = {f: True for f in supported_fields}
            label_ok = True
            probe = None
            for start, end in segments:
                if asset_type == 'future':
                    sample = D.list_instruments(D.instruments(settings.market), start_time=str(start), end_time=str(end), freq='day', as_list=True)[:5]
                    if not sample: raise RuntimeError('期货池在某个数据区间没有合约')
                data = D.features(sample, supported_fields, start_time=str(start), end_time=str(end), freq="day") if supported_fields else None
                if probe is None:
                    sample_dates = D.calendar(start_time=str(start), end_time=str(end), freq='day')
                    if len(sample_dates):
                        probe = (sample, str(sample_dates[-min(10, len(sample_dates))].date()), str(end))
                for field in supported_fields:
                    checked[field] = checked[field] and data is not None and field in data and bool(data[field].notna().any())
                dates = D.calendar(start_time=str(start), end_time=str(end), freq='day')
                if len(dates) < settings.label_horizon_days + 2:
                    label_ok = False
                else:
                    label = D.features(sample, [label_expression(settings.label_horizon_days)], start_time=str(start),
                                       end_time=str(last_signal_day(dates, settings.label_horizon_days).date()), freq='day')
                    label_ok = label_ok and not label.empty and bool(label.iloc[:, 0].notna().any())
            field_ok.update(checked)
            if asset_type == 'stock' and any(metadata_kind(field) == 'benchmark' for _, field, _ in requirements):
                bench_file_ok = (not (data_dir == DATA_DIR and feature_root.is_dir())
                                 or (feature_root / 'close.day' / f'{benchmark_code.lower()}.bin').is_file()
                                 or (feature_root / benchmark_code.lower() / 'close.day.bin').is_file())
                if bench_file_ok:
                    try:
                        benchmark_ok = all(
                            bool((bdf := D.features([benchmark_code], ['$close'], start_time=str(s_start), end_time=str(s_end), freq='day')) is not None and not bdf.empty and bdf['$close'].notna().any())
                            for s_start, s_end in segments
                        )
                    except Exception:
                        benchmark_ok = False
            for field in missing_files:
                field_ok[field] = False
            if probe:
                symbols, probe_start, probe_end = probe
                for index, (_, _, fields, expression) in enumerate(fieldsets):
                    if not expression or not all(field_ok.get(field, False) for field in fields):
                        continue
                    try:
                        compiled = compile_expression(expression, asset_type)
                        D.features(symbols, [compiled], start_time=probe_start, end_time=probe_end, freq='day')
                    except (TypeError, ValueError, AttributeError, KeyError, IndexError, RuntimeError) as exc:
                        expression_errors[index] = f'Qlib 表达式无法计算：{str(exc)[:200]}'
            source_name = "Qlib 官方 A 股日频示例数据"
            manifest_file = data_dir / 'instruments' / 'test250_manifest.json'
            if manifest_file.is_file():
                try:
                    import json as _json
                    source_name = _json.loads(manifest_file.read_text(encoding='utf-8')).get('source_label') or source_name
                except Exception:
                    pass
            data_detail = (f"期货普通合约开发池；各区间分别抽样，按上一交易日持仓量选择主力。缺失行情不代表可交易，非全量质量保证。" if asset_type == 'future' else f"{source_name}；日历覆盖设置区间，并对 {len(sample)} 个 {settings.market} 标的在各区间抽样检查。非全量数据质量保证。")
            if missing_files:
                descriptions = [f"{field} 缺少 {len(codes)} 个标的的文件（例如 {', '.join(codes[:3])}）" for field, codes in sorted(missing_files.items())]
                data_detail += ' 所选股票池中有本地收盘价的标的存在缺失字段文件：' + '；'.join(descriptions) + '。请补充数据或调整股票池及因子；不会自动填零或改变股票池。'
        except Exception as exc:
            detail = str(exc) if isinstance(exc, RuntimeError) else "下载或读取失败，请检查网络、数据源及本地依赖。"
            data_detail = f"数据未准备完成：{detail}"
        factors = []
        for index, (name, category, fields, expr) in enumerate(fieldsets):
            missing = [f for f in fields if not field_ok.get(f, False)]
            file_details = [f"{f} 缺少 {len(missing_files[f])} 个标的文件（例如 {', '.join(missing_files[f][:3])}）" for f in missing if f in missing_files]
            detail = ("缺少或无法确认：" + ", ".join(missing) + ("；" + "；".join(file_details) if file_details else '')) if missing else "所需字段已通过抽样检查"
            factors.append(PreparedFactor(name=name, category=category, required_fields=fields,
                status="MISSING" if missing or index in expression_errors else "READY",
                detail=expression_errors.get(index, detail), expression=expr))
        checked_requirements = []
        for name, field, description in requirements:
            kind = metadata_kind(field)
            if kind == 'instruments':
                market = requested_market(field)
                require_rules = any(term in description for term in ('涨跌停', '停牌', '可交易'))
                rules_ready = not require_rules or all(field_ok.get(key, False) for key in ('$close', '$change', '$volume', '$factor'))
                is_ready = instruments_ok and rules_ready and (market is None or market == settings.market)
                pool_name = '期货池' if asset_type == 'future' else '股票池'
                detail = f'已检查所选{pool_name}在各区间的标的列表' if is_ready else f'{pool_name}标的或交易所需行情未就绪'
                if market and market != settings.market: detail = '所需股票池与实验设置不一致'
                if require_rules and is_ready: detail += '；已抽查交易所需行情，停牌与涨跌停由 Qlib 规则近似处理，未核验独立标记'
                checked_requirements.append(PreparedRequirement(name=name, kind="instruments", status="READY" if is_ready else "MISSING", detail=detail))
            elif kind in ('calendar', 'instruments_and_calendar'):
                both = kind == 'instruments_and_calendar'
                require_rules = any(term in description for term in ('涨跌停', '停牌', '可交易'))
                rules_ready = not require_rules or all(field_ok.get(key, False) for key in ('$close', '$change', '$volume', '$factor'))
                is_ready = calendar_ok and (instruments_ok if both else True) and rules_ready
                detail = '已检查各区间交易日历及股票池标的' if both else '已检查各区间交易日历'
                if require_rules and is_ready: detail += '；已抽查交易所需行情，停牌与涨跌停由 Qlib 规则近似处理，未核验独立标记'
                if not is_ready: detail = '交易日历、股票池或交易所需行情未就绪'
                checked_requirements.append(PreparedRequirement(name=name, kind='instruments_and_calendar' if both else 'calendar', status='READY' if is_ready else 'MISSING', detail=detail))
            elif kind == 'benchmark':
                req_bench = requested_benchmark(field)
                bench_match = asset_type == 'stock' and req_bench in ('ANY', benchmark_code)
                is_ready = bench_match and benchmark_ok
                if asset_type != 'stock':
                    detail = '期货研究模拟不使用股票指数基准'
                elif not bench_match:
                    detail = f'当前股票池（{settings.market}）的回测评估基准固定为 {benchmark_code}，与所需基准不一致'
                elif is_ready:
                    detail = f'已核验评估基准指数 {benchmark_code} 各区间日线行情可用（用于模型回测超额收益比较，不进入单股票因子输入）'
                else:
                    detail = f'评估基准指数 {benchmark_code} 的本地行情缺失或未覆盖所设区间'
                checked_requirements.append(PreparedRequirement(name=name, kind='benchmark', status='READY' if is_ready else 'MISSING', detail=detail))
            elif field in LABEL_ALIASES:
                compatible = label_matches_horizon(name, description, settings.label_horizon_days)
                is_ready = compatible and label_ok and field_ok.get('$close', False)
                target = '默认单日标签' if settings.label_horizon_days == 1 else '五日标签'
                detail = '已抽样检查' + target + '：' + label_description(settings.label_horizon_days) + '。'
                if not compatible: detail = '此标签需求与已选口径不一致：' + label_description(settings.label_horizon_days) + '。'
                elif not is_ready: detail = '无法在所有区间生成选定的收益标签，请检查收盘价和交易日范围。'
                checked_requirements.append(PreparedRequirement(name=name, kind='label', status='READY' if is_ready else 'MISSING', detail=detail))
            else:
                is_ready = field_ok.get(field, False)
                checked_requirements.append(PreparedRequirement(name=name, kind="field" if field in supported else "unknown", status="READY" if is_ready else "MISSING", detail="字段已通过抽样检查" if is_ready else "该数据未提供或无法确认"))
        if not any(item.kind == 'label' for item in checked_requirements) and not label_ok:
            checked_requirements.append(PreparedRequirement(name='未来收益标签', kind='label', status='MISSING',
                detail='该区间无法生成完整标签：' + label_description(settings.label_horizon_days) + '。'))
        missing_global = [item.name for item in checked_requirements if item.status != "READY"]
        if missing_global: data_detail += " 未就绪的共同数据需求：" + "、".join(missing_global) + "。"
        ready = model_status == "READY" and bool(names) and bool(factors) and all(f.status == "READY" for f in factors) and bool(field_ok) and all(field_ok.values()) and not missing_global
        return PreparationOutput(factor_names=[f.name for f in factors], required_data=sorted(all_fields), notes=["对可用字段和因子表达式进行小样本检查，未执行模型训练或回测。"], status="READY" if ready else "FAILED", model_status=model_status, model_detail=model_detail, data_status="READY" if all(field_ok.values()) and bool(field_ok) and not missing_global else "MISSING", data_detail=data_detail, factors=factors, requirements=checked_requirements, settings=settings)
