"""Import Tushare daily_basic into the project's field-first Qlib feature store.

Run with the project Python. Provide TUSHARE_TOKEN via the process environment,
or enter it at the hidden prompt. No token is saved. Progress is resumable.
"""
from __future__ import annotations

import argparse
import getpass
import hashlib
import json
import os
from pathlib import Path
import time
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED

import numpy as np
import pandas as pd
import tushare as ts

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.core.config import STOCK_DATA_ROOT

DATA = STOCK_DATA_ROOT
FEATURES = DATA / 'features'
STAGING = DATA / '.tushare_daily_basic_import'
CALENDAR = DATA / 'qlib_cn' / 'calendars' / 'day.txt'
UNIVERSE = DATA / 'qlib_cn' / 'instruments' / 'csi500.txt'
FIELDS = {
    'turnover_rate': ('换手率', '日换手率，成交量与无限售流通股数之比，单位为百分数。', '%', '$turnover_rate'),
    'volume_ratio': ('量比', '成交量与平均成交量的比值，用于衡量交易活跃程度。', '倍', '$volume_ratio'),
    'pe': ('市盈率', '总市值与净利润之比；亏损时 Tushare 可能返回空值。', '倍', '$pe'),
    'pb': ('市净率', '总市值与净资产（扣除其他权益工具）之比。', '倍', '$pb'),
    'dv_ratio': ('股息率', '按上一年度除息的现金分红计算的股息率。', '%', '$dv_ratio'),
    'total_share': ('总股本', '公司总股本，可用于研究规模和股本变化。', '万股', '$total_share'),
    'float_share': ('流通股本', '公司流通股本，可用于研究流通规模。', '万股', '$float_share'),
    'free_share': ('自由流通股本', '公司自由流通股本，可用于研究实际可流通规模。', '万股', '$free_share'),
    'ps': ('市销率', '总市值与最新年报营业收入之比。', '倍', '$ps'),
}


def atomic_text(path: Path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + '.tmp')
    tmp.write_text(text, encoding='utf-8')
    tmp.replace(path)


def inputs():
    dates = pd.DatetimeIndex(pd.to_datetime(CALENDAR.read_text(encoding='utf-8').splitlines()))
    if dates.empty or not dates.is_unique or not dates.is_monotonic_increasing:
        raise ValueError('Qlib 日历为空、重复或未排序')
    if len(dates) >= 6000:
        raise ValueError('日历超过接口单次上限，请先为脚本增加分段查询')
    codes = set()
    for line in UNIVERSE.read_text(encoding='utf-8').splitlines():
        parts = line.split()
        if len(parts) != 3: raise ValueError('股票池清单格式有误')
        code, start, end = parts
        if code in ('SH000300', 'SH000903', 'SH000905'):
            continue
        if start <= dates[-1].strftime('%Y-%m-%d') and end >= dates[0].strftime('%Y-%m-%d'):
            if len(code) != 8 or code[:2] not in ('SH', 'SZ') or not code[2:].isdigit():
                raise ValueError(f'不支持的股票代码: {code}')
            codes.add(code.lower())
    if not codes: raise ValueError('股票池与日历没有重叠')
    signature = hashlib.sha256(CALENDAR.read_bytes() + b'\0' + UNIVERSE.read_bytes()).hexdigest()
    return dates, sorted(codes), signature


def write_stock(frame, code, dates, target):
    required = ['ts_code', 'trade_date', *FIELDS]
    if any(field not in frame.columns for field in required): raise ValueError(f'{code}: 返回字段不完整')
    if len(frame) >= 6000: raise ValueError(f'{code}: 返回行数可能被截断')
    if not frame.empty:
        expected = f'{code[2:].upper()}.{code[:2].upper()}'
        if not frame['ts_code'].astype(str).str.upper().eq(expected).all(): raise ValueError(f'{code}: 返回股票代码不匹配')
        parsed = pd.to_datetime(frame['trade_date'], format='%Y%m%d', errors='raise')
        if parsed.duplicated().any(): raise ValueError(f'{code}: 返回了重复交易日')
        outside = int((~parsed.isin(dates)).sum())
        frame = frame.set_index(pd.DatetimeIndex(parsed)).reindex(dates)
    else:
        outside = 0
        frame = pd.DataFrame(index=dates, columns=list(FIELDS), dtype=float)
    for field in FIELDS:
        values = pd.to_numeric(frame[field], errors='raise').to_numpy(dtype='<f4', na_value=np.nan)
        if np.isinf(values).any(): raise ValueError(f'{code}/{field}: 数据含无穷值')
        path = target / (field + '.day') / (code + '.bin')
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix('.tmp')
        with tmp.open('wb') as stream:
            np.concatenate((np.array([0], dtype='<f4'), values)).astype('<f4').tofile(stream)
        tmp.replace(path)
    return outside


def publish(codes, calendar_length):
    catalog_path = FEATURES / 'catalog.json'
    items = json.loads(catalog_path.read_text(encoding='utf-8'))
    existing = {entry['name']: entry for entry in items}
    coverage = {}
    for field, (label, description, _, _) in FIELDS.items():
        if field in existing and existing[field].get('source') != 'Tushare':
            raise ValueError(f'字段 {field} 已存在且来源不同，拒绝覆盖')
        source = STAGING / (field + '.day')
        dest = FEATURES / (field + '.day')
        if source.exists() and dest.exists(): raise ValueError(f'目标目录已存在：{dest}')
        location = source if source.exists() else dest
        valid_values = 0
        stocks_with_values = 0
        for code in codes:
            path = location / (code + '.bin')
            if not path.is_file(): raise ValueError(f'字段 {field} 的数据不完整，尚未发布')
            data = np.fromfile(path, dtype='<f4')
            if len(data) != calendar_length + 1 or data[0] != 0 or np.isinf(data[1:]).any():
                raise ValueError(f'字段 {field}/{code} 的日历索引或数据格式无效')
            count = int(np.isfinite(data[1:]).sum())
            valid_values += count
            stocks_with_values += int(count > 0)
        if valid_values == 0: raise ValueError(f'字段 {field} 全为空，尚未发布')
        coverage[field] = {'valid_values': valid_values, 'stocks_with_values': stocks_with_values}
    for field in FIELDS:
        source, dest = STAGING / (field + '.day'), FEATURES / (field + '.day')
        if source.exists(): source.rename(dest)
    for field, (label, description, _, _) in FIELDS.items():
        entry = {'name':field, 'aliases':[label], 'description':description, 'source':'Tushare'}
        if field in existing: existing[field].update(entry)
        else: items.append(entry)
    guide = FEATURES / 'FEATURES.md'
    text = guide.read_text(encoding='utf-8-sig')
    marker = '## Tushare 每日指标\n'
    if marker not in text:
        section = '\n' + marker + '\n数据来自 Tushare daily_basic，使用本地 Qlib 交易日历对齐；缺失值为 NaN，不向前填充。覆盖本地日历范围内出现过的中证 500 成分股，包含其完整历史，实际成分以 Qlib 股票池日期为准。数据通常于交易日 15–17 时更新，信号使用时间须晚于实际发布时间；财务数据历史修订与可得时间需另行核验。估值与股本数据不代表已经过因果或预测能力验证。\n\n'
        for field, (label, description, unit, formula) in FIELDS.items():
            section += f'### ${field} — {label}\n- 来源：Tushare daily_basic；单位：{unit}。{description}\n- 示例：`{formula}`；用于横截面比较或时间序列研究时应检验缺失和异常值。\n\n'
        text += section
    atomic_text(guide, text)
    atomic_text(catalog_path, json.dumps(items, ensure_ascii=False, indent=2) + '\n')
    atomic_text(STAGING / 'coverage.json', json.dumps(coverage, ensure_ascii=False, indent=2) + '\n')


def main():
    parser = argparse.ArgumentParser(description='导入与本地 Qlib 日历对齐的中证 500 历史成分每日指标')
    parser.add_argument('--interval', type=float, default=1.5, help='请求间隔秒数，默认 1.5')
    parser.add_argument('--workers', type=int, default=4, help='并发请求数，默认 4')
    args = parser.parse_args()
    if args.interval < 0: parser.error('请求间隔不能为负数')
    if not 1 <= args.workers <= 8: parser.error('并发数须为 1 到 8')
    dates, codes, signature = inputs()
    STAGING.mkdir(parents=True, exist_ok=True)
    progress_path = STAGING / 'progress.json'
    if progress_path.exists():
        progress = json.loads(progress_path.read_text(encoding='utf-8'))
        if progress.get('signature') != signature or progress.get('codes') != codes:
            raise ValueError('本地日历或股票池已变化，不能复用旧进度')
    else:
        progress = {'signature': signature, 'codes': codes, 'completed': [], 'empty': [], 'outside_calendar_rows': 0}
        atomic_text(progress_path, json.dumps(progress, ensure_ascii=False))
    completed = set(progress['completed'])
    for code in completed:
        if any(not ((STAGING / (f + '.day') / (code + '.bin')).is_file() or (FEATURES / (f + '.day') / (code + '.bin')).is_file()) for f in FIELDS):
            raise ValueError(f'断点数据不完整: {code}')
    if len(completed) < len(codes):
        token = os.environ.get('TUSHARE_TOKEN') or getpass.getpass('Tushare token（输入不显示）: ')
        if not token.strip(): raise ValueError('缺少 Tushare token')
        print(f'导入范围：{dates[0].date()} 至 {dates[-1].date()}；股票 {len(codes)} 只，已完成 {len(completed)} 只。', flush=True)
        def fetch(code):
            ts_code = f'{code[2:].upper()}.{code[:2].upper()}'
            client = ts.pro_api(token.strip(), timeout=30)
            frame = client.daily_basic(ts_code=ts_code, start_date=dates[0].strftime('%Y%m%d'), end_date=dates[-1].strftime('%Y%m%d'), fields=','.join(['ts_code','trade_date',*FIELDS]))
            outside = write_stock(frame, code, dates, STAGING)
            return code, ts_code, len(frame), outside
        pending_codes = iter(code for code in codes if code not in completed)
        in_flight = {}
        next_request = 0.0
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            exhausted = False
            while in_flight or not exhausted:
                while len(in_flight) < args.workers and not exhausted:
                    try: code = next(pending_codes)
                    except StopIteration:
                        exhausted = True
                        break
                    time.sleep(max(0, next_request - time.monotonic()))
                    in_flight[pool.submit(fetch, code)] = code
                    next_request = time.monotonic() + args.interval
                if not in_flight: continue
                done, _ = wait(in_flight, return_when=FIRST_COMPLETED)
                for future in done:
                    requested = in_flight.pop(future)
                    try: code, ts_code, rows, outside = future.result()
                    except Exception as exc:
                        # Provider responses can echo credentials; never print exception text.
                        print(f'导入中断：{requested}（{type(exc).__name__}）。已保存进度，可重新运行。', flush=True)
                        for pending in in_flight: pending.cancel()
                        raise SystemExit(1) from None
                    completed.add(code)
                    progress['completed'].append(code)
                    if not rows: progress['empty'].append(code)
                    progress['outside_calendar_rows'] = progress.get('outside_calendar_rows', 0) + outside
                    atomic_text(progress_path, json.dumps(progress, ensure_ascii=False))
                    print(f'已完成 {len(completed)}/{len(codes)}：{ts_code}，返回 {rows} 行', flush=True)
    publish(codes, len(dates))
    print(f'完成：{len(codes)} 只股票；无返回记录 {len(progress["empty"])} 只；日历外记录 {progress.get("outside_calendar_rows", 0)} 行。已注册 {len(FIELDS)} 个字段。', flush=True)


if __name__ == '__main__':
    main()
