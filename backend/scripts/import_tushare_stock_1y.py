"""Pull ~1 year (+ warm-up) of real A-share daily data from Tushare Pro into Qlib format.

Reads TUSHARE_TOKEN from environment or .env. Never hardcodes credentials.
Caches raw daily responses per trade_date so interrupted runs resume instantly.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import os
from pathlib import Path
import sys
import threading
import time
import requests

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.core.config import PROJECT_ROOT  # noqa: E402

TUSHARE_URL = 'https://api.tushare.pro'

CATALOG_FIELDS = [
    ('open', ['开盘价', '复权开盘价'], '前/后复权开盘价（按 Qlib 复权口径对齐）', 'Tushare Pro daily'),
    ('high', ['最高价', '复权最高价'], '前/后复权最高价（按 Qlib 复权口径对齐）', 'Tushare Pro daily'),
    ('low', ['最低价', '复权最低价'], '前/后复权最低价（按 Qlib 复权口径对齐）', 'Tushare Pro daily'),
    ('close', ['收盘价', '复权收盘价'], '前/后复权收盘价（按 Qlib 复权口径对齐）', 'Tushare Pro daily'),
    ('volume', ['成交量', '复权成交量'], '复权成交量（股），与复权价乘积等于真实成交额', 'Tushare Pro daily'),
    ('amount', ['成交额', '日成交额', '成交金额'], '当日真实成交金额（元）', 'Tushare Pro daily'),
    ('vwap', ['成交均价', '日均价', '均价', 'VWAP'], '复权日成交均价（成交额/成交量并按复权因子对齐）', 'Tushare Pro daily'),
    ('factor', ['复权因子'], '归一化复权因子（相对于样本首日基准）', 'Tushare Pro adj_factor'),
    ('change', ['日涨跌幅', '涨跌幅'], '当日涨跌幅（小数口径，如 0.02 表示 +2%）', 'Tushare Pro daily'),
    ('turnover_rate', ['换手率', '日换手率'], '日换手率（%），成交量占流通股本比例', 'Tushare Pro daily_basic'),
    ('turnover_rate_f', ['自由流通换手率'], '日自由流通股换手率（%）', 'Tushare Pro daily_basic'),
    ('volume_ratio', ['量比', '日量比'], '当日成交量与过去5日平均成交量比值', 'Tushare Pro daily_basic'),
    ('pe', ['市盈率', '静态市盈率', 'PE'], '静态市盈率（总市值/上一年度净利润，亏损为空）', 'Tushare Pro daily_basic'),
    ('pe_ttm', ['滚动市盈率', '动态市盈率', 'PE_TTM', '市盈率TTM'], '滚动市盈率 PE-TTM（亏损为空）', 'Tushare Pro daily_basic'),
    ('pb', ['市净率', 'PB', '市净率PB'], '市净率 PB（总市值/净资产）', 'Tushare Pro daily_basic'),
    ('ps_ttm', ['滚动市销率', '市销率', 'PS_TTM', 'PS'], '滚动市销率 PS-TTM（总市值/过去12个月营收）', 'Tushare Pro daily_basic'),
    ('dv_ttm', ['股息率', '滚动股息率', '股息率TTM'], '滚动股息率 DV-TTM（%）', 'Tushare Pro daily_basic'),
    ('total_mv', ['总市值', '股票总市值', '市值'], '当日总市值（万元）', 'Tushare Pro daily_basic'),
    ('circ_mv', ['流通市值', 'A股流通市值'], '当日流通市值（万元）', 'Tushare Pro daily_basic'),
    ('float_share', ['流通股本'], '流通股本（万股）', 'Tushare Pro daily_basic'),
    ('industry_code', ['行业编码', '所属行业编码'], 'A 股大类行业正整数编码（用于行业与市值中性化诊断）', 'Tushare Pro stock_basic'),
]


def map_major_sector(industry_name: str) -> int:
    s = str(industry_name or '').strip()
    if any(k in s for k in ('银行', '证券', '保险', '多元金融')):
        return 1  # 金融
    if any(k in s for k in ('半导体', '元器件', '光学', '电子', '通信', 'IT设备')):
        return 2  # 电子通信与硬件
    if any(k in s for k in ('软件', '互联网', '计算机', '传媒', '影视', '出版', '广告')):
        return 3  # 计算机与传媒
    if any(k in s for k in ('医药', '生物', '医疗', '化学制药', '中药')):
        return 4  # 医药生物
    if any(k in s for k in ('电气设备', '电力', '新能源', '电池', '光伏', '风电', '水力', '供气', '环保', '水务')):
        return 5  # 电力新能源与公用
    if any(k in s for k in ('机械', '专用设备', '通用机械', '工程机械', '军工', '航空', '船舶', '仪器仪表')):
        return 6  # 机械军工与高端制造
    if any(k in s for k in ('汽车', '汽配', '摩托车', '运输', '港口', '航运', '物流', '公路', '铁路', '机场')):
        return 7  # 汽车与交运
    if any(k in s for k in ('化工', '化学', '塑料', '橡胶', '化纤', '农药', '矿物制品', '玻璃', '水泥', '建材')):
        return 8  # 化工与建材
    if any(k in s for k in ('有色', '小金属', '黄金', '铜', '铝', '铅锌', '钢铁', '煤炭', '石油', '采掘')):
        return 9  # 资源周期（有色煤炭石油钢铁）
    if any(k in s for k in ('白酒', '啤酒', '食品', '乳制品', '饮料', '家电', '家居', '纺织', '服饰', '商贸', '百货', '超市', '旅游', '酒店', '餐饮')):
        return 10  # 大消费
    if any(k in s for k in ('房产', '地产', '建筑', '装修', '园林')):
        return 11  # 地产建筑
    return 12  # 农林轻工与综合


_TLS = threading.local()


def _session() -> requests.Session:
    sess = getattr(_TLS, 'session', None)
    if sess is None:
        sess = requests.Session()
        _TLS.session = sess
    return sess


def ts_request(token: str, api_name: str, params: dict, fields: str = '', retries: int = 8) -> pd.DataFrame:
    payload = {'api_name': api_name, 'token': token, 'params': params, 'fields': fields}
    last_err = None
    for attempt in range(retries):
        try:
            resp = _session().post(TUSHARE_URL, json=payload, timeout=25)
            body = resp.json()
            code = body.get('code', -1)
            if code == 0:
                data = body.get('data') or {}
                cols = data.get('fields') or []
                items = data.get('items') or []
                return pd.DataFrame(items, columns=cols)
            msg = str(body.get('msg') or '')
            # Rate limit or transient busy -> backoff
            time.sleep(4.0 * (attempt + 1))
            last_err = RuntimeError(f'{api_name} error ({code}): {msg[:120]}')
        except Exception as exc:
            last_err = exc
            time.sleep(1.5 * (attempt + 1))
    raise RuntimeError(f'Tushare 请求失败 {api_name}: {type(last_err).__name__}: {last_err}') from None


def to_qlib_code(ts_code: str) -> str | None:
    if not isinstance(ts_code, str) or '.' not in ts_code:
        return None
    num, exch = ts_code.strip().upper().split('.', 1)
    if exch not in ('SH', 'SZ') or len(num) != 6 or not num.isdigit():
        return None
    # Restrict to standard A-share equities (SH 60/68, SZ 00/30)
    if exch == 'SH' and not num.startswith(('60', '68')):
        return None
    if exch == 'SZ' and not num.startswith(('00', '30')):
        return None
    return f'{exch}{num}'


def write_bin(path: Path, values: np.ndarray) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    arr = np.empty(len(values) + 1, dtype='<f4')
    arr[0] = 0.0
    arr[1:] = values.astype('<f4', copy=False)
    arr[np.isinf(arr)] = np.nan
    tmp = path.with_suffix('.tmp')
    arr.tofile(tmp)
    tmp.replace(path)


def fetch_day_bundle(token: str, cache_dir: Path, trade_date: str) -> tuple[str, pd.DataFrame]:
    cached = cache_dir / f'{trade_date}.pkl'
    if cached.is_file():
        return trade_date, pd.read_pickle(cached)
    daily = ts_request(
        token, 'daily', {'trade_date': trade_date},
        'ts_code,trade_date,open,high,low,close,pre_close,change,pct_chg,vol,amount',
    )
    if daily.empty:
        return trade_date, daily
    adj = ts_request(token, 'adj_factor', {'trade_date': trade_date}, 'ts_code,adj_factor')
    basic = ts_request(
        token, 'daily_basic', {'trade_date': trade_date},
        'ts_code,turnover_rate,turnover_rate_f,volume_ratio,pe,pe_ttm,pb,ps_ttm,dv_ttm,total_mv,circ_mv,float_share',
    )
    merged = daily.merge(adj, on='ts_code', how='left').merge(basic, on='ts_code', how='left')
    cache_dir.mkdir(parents=True, exist_ok=True)
    tmp = cached.with_suffix('.tmp.pkl')
    merged.to_pickle(tmp)
    tmp.replace(cached)
    return trade_date, merged


def build_features_md() -> str:
    lines = [
        '# Tushare Pro A 股真实日频数据集（近一年 + 预热窗口）',
        '',
        '本数据集直接拉取自 Tushare Pro（`daily`、`adj_factor`、`daily_basic`、`index_daily`、`index_weight`），按沪深交易所真实交易日历对齐。价格与成交量采用复权口径；未来价格仅用于构建前瞻收益标签。',
        '',
        '## 可用行情与基本面字段',
        '',
    ]
    for name, aliases, desc, source in CATALOG_FIELDS:
        lines.append(f'- `${name}`（{aliases[0]}）：{desc}（来源：{source}）')
    lines.append('')
    return '\n'.join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description='拉取 Tushare Pro 近一年+预热窗口 A 股数据并构建 Qlib 数据目录')
    parser.add_argument('--start-date', default='20250801', help='含 60+ 交易日预热的起始日 YYYYMMDD')
    parser.add_argument('--end-date', default='20261124', help='结束日 YYYYMMDD')
    parser.add_argument('--target', default=str(PROJECT_ROOT / 'datasets' / 'tushare_1y' / 'stock'), help='输出目录')
    parser.add_argument('--workers', type=int, default=4, help='并发拉取线程数')
    args = parser.parse_args()

    token = os.environ.get('TUSHARE_TOKEN', '').strip()
    if not token:
        raise SystemExit('请通过环境变量 TUSHARE_TOKEN 提供 Tushare Pro Token')

    target = Path(args.target).resolve()
    cache_dir = target.parent / '.raw_cache'
    qlib_dir = target / 'qlib_cn'
    feat_dir = target / 'features'

    print(f'[1/5] 查询交易日历 {args.start_date} ~ {args.end_date} ...', flush=True)
    cal_df = ts_request(token, 'trade_cal', {'exchange': 'SSE', 'is_open': '1', 'start_date': args.start_date, 'end_date': args.end_date})
    raw_days = sorted(cal_df['cal_date'].astype(str).unique().tolist())

    # Probe from latest day backwards to ensure latest day actually has published daily bars
    while raw_days:
        probe = ts_request(token, 'daily', {'trade_date': raw_days[-1]}, 'ts_code,trade_date,close')
        if not probe.empty:
            break
        raw_days.pop()
    if len(raw_days) < 180:
        raise SystemExit(f'有效交易日数过少（{len(raw_days)}），请扩大日期范围')

    print(f'      有效交易日共 {len(raw_days)} 天：{raw_days[0]} ~ {raw_days[-1]}', flush=True)

    print('[2/5] 拉取股票基础列表与沪深300 / 中证500 指数行情及成分股 ...', flush=True)
    stock_basic = ts_request(token, 'stock_basic', {'list_status': 'L'}, 'ts_code,name,market,industry,list_date')
    st_codes = set()
    industry_map: dict[str, int] = {}
    for _, row in stock_basic.iterrows():
        qcode = to_qlib_code(row['ts_code'])
        if not qcode:
            continue
        if 'ST' in str(row.get('name', '')).upper():
            st_codes.add(qcode)
        industry_map[qcode] = map_major_sector(row.get('industry', ''))

    idx_300 = ts_request(token, 'index_daily', {'ts_code': '000300.SH', 'start_date': raw_days[0], 'end_date': raw_days[-1]})
    idx_500 = ts_request(token, 'index_daily', {'ts_code': '000905.SH', 'start_date': raw_days[0], 'end_date': raw_days[-1]})
    w_300 = ts_request(token, 'index_weight', {'index_code': '000300.SH', 'start_date': raw_days[-45], 'end_date': raw_days[-1]})
    w_500 = ts_request(token, 'index_weight', {'index_code': '000905.SH', 'start_date': raw_days[-45], 'end_date': raw_days[-1]})
    csi300_set = {c for c in (to_qlib_code(x) for x in w_300['con_code'].unique()) if c} if not w_300.empty else set()
    csi500_set = {c for c in (to_qlib_code(x) for x in w_500['con_code'].unique()) if c} if not w_500.empty else set()

    print(f'[3/5] 按交易日并发拉取全市场 daily + adj_factor + daily_basic（共 {len(raw_days)} 天）...', flush=True)
    day_frames: list[pd.DataFrame] = []
    done_count = 0
    with ThreadPoolExecutor(max_workers=max(1, min(args.workers, 6))) as pool:
        futures = {pool.submit(fetch_day_bundle, token, cache_dir, d): d for d in raw_days}
        for fut in as_completed(futures):
            d, df = fut.result()
            done_count += 1
            if not df.empty:
                day_frames.append(df)
            if done_count % 40 == 0 or done_count == len(raw_days):
                print(f'      进度：{done_count}/{len(raw_days)} 交易日已就绪（最新完成 {d}，{len(df)} 只股票）', flush=True)

    print('[4/5] 合并横截面并转换为 Qlib 列式二进制特征库 ...', flush=True)
    full = pd.concat(day_frames, ignore_index=True)
    full['qlib_code'] = full['ts_code'].map(to_qlib_code)
    full = full.dropna(subset=['qlib_code']).copy()
    full['iso_date'] = pd.to_datetime(full['trade_date'].astype(str), format='%Y%m%d').dt.strftime('%Y-%m-%d')

    iso_calendar = sorted(pd.to_datetime(raw_days, format='%Y%m%d').strftime('%Y-%m-%d').tolist())
    n_days = len(iso_calendar)
    date_to_idx = {d: i for i, d in enumerate(iso_calendar)}
    full['day_idx'] = full['iso_date'].map(date_to_idx)
    full = full.dropna(subset=['day_idx']).sort_values(['qlib_code', 'day_idx']).drop_duplicates(['qlib_code', 'day_idx'])
    full['day_idx'] = full['day_idx'].astype(int)

    cal_path = qlib_dir / 'calendars' / 'day.txt'
    cal_path.parent.mkdir(parents=True, exist_ok=True)
    cal_path.write_text('\n'.join(iso_calendar) + '\n', encoding='utf-8')

    all_records: list[tuple[str, str, str]] = []
    complete_candidates: list[tuple[float, str, str]] = []
    field_names = [item[0] for item in CATALOG_FIELDS]

    # Split boundary calculation: ~74 warmup days, then 54% train / 28% valid (~68 days for 3-fold walk-forward) / 18% test (~44 days)
    warmup_days = min(74, max(60, n_days - 244))
    active_dates = iso_calendar[warmup_days:]
    n_active = len(active_dates)
    train_end_idx = warmup_days + int(round(n_active * 0.54)) - 1
    valid_end_idx = warmup_days + int(round(n_active * 0.82)) - 1

    train_start, train_end = iso_calendar[warmup_days], iso_calendar[train_end_idx]
    valid_start, valid_end = iso_calendar[train_end_idx + 1], iso_calendar[valid_end_idx]
    # Reserve final trading day in calendar for Qlib SimulatorExecutor end_idx + 1 boundary
    test_start, test_end = iso_calendar[valid_end_idx + 1], iso_calendar[-2]
    coverage_start, coverage_end = iso_calendar[0], iso_calendar[-1]

    grouped = full.groupby('qlib_code', sort=True)
    total_stocks = len(grouped)
    written = 0

    for code, grp in grouped:
        idx = grp['day_idx'].to_numpy()
        if len(idx) < 30:
            continue
        code_lower = code.lower()

        raw_open = pd.to_numeric(grp['open'], errors='coerce').to_numpy(dtype=np.float64)
        raw_high = pd.to_numeric(grp['high'], errors='coerce').to_numpy(dtype=np.float64)
        raw_low = pd.to_numeric(grp['low'], errors='coerce').to_numpy(dtype=np.float64)
        raw_close = pd.to_numeric(grp['close'], errors='coerce').to_numpy(dtype=np.float64)
        raw_vol_hands = pd.to_numeric(grp['vol'], errors='coerce').to_numpy(dtype=np.float64)
        raw_amount_k = pd.to_numeric(grp['amount'], errors='coerce').to_numpy(dtype=np.float64)
        raw_pct_chg = pd.to_numeric(grp['pct_chg'], errors='coerce').to_numpy(dtype=np.float64)
        raw_adj = pd.to_numeric(grp['adj_factor'], errors='coerce').to_numpy(dtype=np.float64)

        valid_adj = raw_adj[np.isfinite(raw_adj) & (raw_adj > 0)]
        base_adj = float(valid_adj[0]) if len(valid_adj) else 1.0
        adj_norm = np.where(np.isfinite(raw_adj) & (raw_adj > 0), raw_adj / base_adj, 1.0)

        shares = raw_vol_hands * 100.0
        amount_yuan = raw_amount_k * 1000.0
        with np.errstate(divide='ignore', invalid='ignore'):
            raw_vwap = np.where(shares > 0, amount_yuan / shares, raw_close)

        arrays: dict[str, np.ndarray] = {name: np.full(n_days, np.nan, dtype=np.float32) for name in field_names}
        arrays['open'][idx] = (raw_open * adj_norm).astype(np.float32)
        arrays['high'][idx] = (raw_high * adj_norm).astype(np.float32)
        arrays['low'][idx] = (raw_low * adj_norm).astype(np.float64).astype(np.float32)
        arrays['close'][idx] = (raw_close * adj_norm).astype(np.float32)
        arrays['volume'][idx] = np.where(adj_norm > 0, shares / adj_norm, shares).astype(np.float32)
        arrays['amount'][idx] = amount_yuan.astype(np.float32)
        arrays['vwap'][idx] = (raw_vwap * adj_norm).astype(np.float32)
        arrays['factor'][idx] = adj_norm.astype(np.float32)
        arrays['change'][idx] = (raw_pct_chg / 100.0).astype(np.float32)

        for extra in ('turnover_rate', 'turnover_rate_f', 'volume_ratio', 'pe', 'pe_ttm', 'pb', 'ps_ttm', 'dv_ttm', 'total_mv', 'circ_mv', 'float_share'):
            vals = pd.to_numeric(grp[extra], errors='coerce').to_numpy(dtype=np.float32)
            arrays[extra][idx] = vals
        arrays['industry_code'][idx] = np.float32(industry_map.get(code, 12))

        for fname, arr in arrays.items():
            write_bin(feat_dir / f'{fname}.day' / f'{code_lower}.bin', arr)

        first_day = iso_calendar[int(idx[0])]
        last_day = iso_calendar[int(idx[-1])]
        all_records.append((code, first_day, last_day))
        written += 1

        # Candidate check for clean test250 universe: zero suspension & complete core data across full window
        if (
            code not in st_codes
            and len(idx) == n_days
            and np.isfinite(arrays['close']).all()
            and (arrays['volume'] > 0).all()
            and np.isfinite(arrays['turnover_rate']).all()
            and np.isfinite(arrays['pb']).all()
        ):
            med_mv = float(np.nanmedian(arrays['circ_mv'][:train_end_idx + 1]))
            grp_tag = 'csi300' if code in csi300_set else 'csi500' if code in csi500_set else 'other'
            complete_candidates.append((med_mv, code, grp_tag))

    # Write benchmark index binaries (SH000300 & SH000905)
    for bench_code, idx_df in (('sh000300', idx_300), ('sh000905', idx_500)):
        idx_df = idx_df.copy()
        idx_df['iso_date'] = pd.to_datetime(idx_df['trade_date'].astype(str), format='%Y%m%d').dt.strftime('%Y-%m-%d')
        idx_df['day_idx'] = idx_df['iso_date'].map(date_to_idx)
        idx_df = idx_df.dropna(subset=['day_idx']).sort_values('day_idx').drop_duplicates('day_idx')
        b_idx = idx_df['day_idx'].astype(int).to_numpy()

        b_arrays = {name: np.full(n_days, np.nan, dtype=np.float32) for name in field_names}
        b_open = pd.to_numeric(idx_df['open'], errors='coerce').to_numpy(dtype=np.float32)
        b_high = pd.to_numeric(idx_df['high'], errors='coerce').to_numpy(dtype=np.float32)
        b_low = pd.to_numeric(idx_df['low'], errors='coerce').to_numpy(dtype=np.float32)
        b_close = pd.to_numeric(idx_df['close'], errors='coerce').to_numpy(dtype=np.float32)
        b_vol = (pd.to_numeric(idx_df['vol'], errors='coerce').to_numpy(dtype=np.float64) * 100.0).astype(np.float32)
        b_amt = (pd.to_numeric(idx_df['amount'], errors='coerce').to_numpy(dtype=np.float64) * 1000.0).astype(np.float32)
        b_chg = (pd.to_numeric(idx_df['pct_chg'], errors='coerce').to_numpy(dtype=np.float64) / 100.0).astype(np.float32)

        b_arrays['open'][b_idx] = b_open
        b_arrays['high'][b_idx] = b_high
        b_arrays['low'][b_idx] = b_low
        b_arrays['close'][b_idx] = b_close
        b_arrays['volume'][b_idx] = b_vol
        b_arrays['amount'][b_idx] = b_amt
        b_arrays['vwap'][b_idx] = b_close
        b_arrays['factor'][b_idx] = 1.0
        b_arrays['change'][b_idx] = b_chg
        for fname, arr in b_arrays.items():
            write_bin(feat_dir / f'{fname}.day' / f'{bench_code}.bin', arr)

    print(f'[5/5] 生成股票池文件（all / csi300 / csi500 / test250）与特征目录（共写入 {written}/{total_stocks} 只股票）...', flush=True)
    inst_dir = qlib_dir / 'instruments'
    inst_dir.mkdir(parents=True, exist_ok=True)
    record_map = {code: (first_d, last_d) for code, first_d, last_d in all_records}

    (inst_dir / 'all.txt').write_text(
        ''.join(f'{c}\t{f}\t{l}\n' for c, f, l in sorted(all_records)),
        encoding='utf-8',
    )

    csi300_rows = [(c, *record_map[c]) for c in sorted(csi300_set) if c in record_map and c not in st_codes]
    csi500_rows = [(c, *record_map[c]) for c in sorted(csi500_set) if c in record_map and c not in st_codes]
    (inst_dir / 'csi300.txt').write_text(''.join(f'{c}\t{f}\t{l}\n' for c, f, l in csi300_rows), encoding='utf-8')
    (inst_dir / 'csi500.txt').write_text(''.join(f'{c}\t{f}\t{l}\n' for c, f, l in csi500_rows), encoding='utf-8')

    # Select 250 liquid, zero-gap stocks prioritized from CSI300 & CSI500, balanced across SH & SZ
    priority = {'csi300': 0, 'csi500': 1, 'other': 2}
    sh_cands = sorted([x for x in complete_candidates if x[1].startswith('SH')], key=lambda x: (priority[x[2]], -x[0]))
    sz_cands = sorted([x for x in complete_candidates if x[1].startswith('SZ')], key=lambda x: (priority[x[2]], -x[0]))
    picked = sh_cands[:125] + sz_cands[:125]
    if len(picked) < 250:
        used = {x[1] for x in picked}
        rest = [x for x in sorted(complete_candidates, key=lambda x: (priority[x[2]], -x[0])) if x[1] not in used]
        picked.extend(rest[:250 - len(picked)])
    picked.sort(key=lambda x: x[1])

    (inst_dir / 'test250.txt').write_text(
        ''.join(f'{code}\t{coverage_start}\t{coverage_end}\n' for _, code, _ in picked),
        encoding='utf-8',
    )
    manifest = {
        'name': '测试250（Tushare 近一年实盘池）',
        'source_label': 'Tushare Pro A 股真实日频数据（近一年）',
        'asset_type': 'stock',
        'coverage_start': coverage_start,
        'coverage_end': coverage_end,
        'trading_days': n_days,
        'active_trading_days': n_active,
        'field_names': field_names,
        'instrument_count': len(picked),
        'defaults': {
            'train_start': train_start,
            'train_end': train_end,
            'valid_start': valid_start,
            'valid_end': valid_end,
            'test_start': test_start,
            'test_end': test_end,
        },
        'instruments': [
            {'instrument': code, 'selection_group': grp, 'median_circ_mv_wan': round(mv, 2)}
            for mv, code, grp in picked
        ],
    }
    (inst_dir / 'test250_manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')

    catalog = [
        {
            'name': name,
            'aliases': aliases,
            'description': desc,
            'source': source,
            'point_in_time': True,
            'available_at': 'signal_close',
        }
        for name, aliases, desc, source in CATALOG_FIELDS
    ]
    (feat_dir / 'catalog.json').write_text(json.dumps(catalog, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    (feat_dir / 'FEATURES.md').write_text(build_features_md(), encoding='utf-8')

    print(
        f'构建完成！\n'
        f'  目录: {target}\n'
        f'  日历: {coverage_start} ~ {coverage_end} ({n_days} 交易日，含 {warmup_days} 日指标预热)\n'
        f'  默认一年实验切分:\n'
        f'    训练集: {train_start} ~ {train_end}\n'
        f'    验证集: {valid_start} ~ {valid_end}\n'
        f'    测试集: {test_start} ~ {test_end}\n'
        f'  股票池: all={len(all_records)}, csi300={len(csi300_rows)}, csi500={len(csi500_rows)}, test250={len(picked)}\n'
        f'  已注册字段: {len(field_names)} 个 ({", ".join("$" + f for f in field_names)})',
        flush=True,
    )


if __name__ == '__main__':
    main()
