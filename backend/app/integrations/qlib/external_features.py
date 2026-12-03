"""Read precomputed features for independent evaluation without executing factor code."""

import csv
import hashlib
import json
from pathlib import Path


def load_matrix(path, metadata_path, expected=None):
    import numpy as np
    import pandas as pd

    path, metadata_path = Path(path), Path(metadata_path)
    suffix = path.suffix.lower()
    if suffix not in ('.parquet', '.csv'):
        raise ValueError('计算后的因子输入必须为 Parquet 或 UTF-8 CSV。')
    digests = []
    for item in (path, metadata_path):
        with item.open('rb') as stream:
            digests.append(hashlib.file_digest(stream, 'sha256').hexdigest())
    if expected and digests != expected:
        raise ValueError('外部因子矩阵或元数据在评估期间发生变化。')
    meta = json.loads(metadata_path.read_text(encoding='utf-8-sig'))
    if suffix == '.parquet':
        try:
            frame = pd.read_parquet(path)
        except ImportError as exc:
            raise ValueError('当前环境缺少可用的 Parquet 引擎，可改用带 datetime、instrument 两列的 UTF-8 CSV。') from exc
    else:
        with path.open(encoding='utf-8-sig', newline='') as stream:
            columns = next(csv.reader(stream), [])
        if not columns or len(columns) != len(set(columns)):
            raise ValueError('CSV 的列名必须唯一。')
        frame = pd.read_csv(path, encoding='utf-8-sig', dtype={'instrument': str})
        if not {'datetime', 'instrument'} <= set(frame.columns):
            raise ValueError('CSV 缺少 datetime 或 instrument 列。')
        frame['datetime'] = pd.to_datetime(frame['datetime'], errors='raise', format='%Y-%m-%d')
        frame = frame.set_index(['datetime', 'instrument'])
    if (not isinstance(frame.index, pd.MultiIndex) or list(frame.index.names) != ['datetime', 'instrument']
            or not frame.index.is_unique or not frame.columns.is_unique or frame.empty):
        raise ValueError('外部因子需要唯一 datetime/instrument MultiIndex 以及唯一列。')
    dates, instruments = frame.index.get_level_values(0), frame.index.get_level_values(1)
    if (not isinstance(dates, pd.DatetimeIndex) or dates.tz is not None or dates.hasnans
            or not (dates == dates.normalize()).all() or any(not isinstance(code, str) or not code for code in instruments)):
        raise ValueError('因子索引需要无时区的完整交易日和非空字符串标的。')
    column_info = meta.get('factors') if isinstance(meta, dict) else None
    if (not isinstance(column_info, dict) or set(column_info) != set(frame.columns)
            or any(not isinstance(value, dict) for value in column_info.values()) or not meta.get('source')):
        raise ValueError('元数据需要 source 和与矩阵列一一对应的 factors 对象。')
    if (any(not isinstance(col, str) or not col for col in frame.columns)
            or any(dtype.kind not in 'iuf' for dtype in frame.dtypes) or np.isinf(frame.to_numpy(dtype=float)).any()):
        raise ValueError('外部因子列必须为可含 NaN 的实数。')
    if frame.isna().all().any():
        raise ValueError('外部因子不能整列缺失。')
    return frame.sort_index().astype(float), meta, digests


def joined_loader(loader, frame, names):
    from qlib.data.dataset.loader import DataLoader
    import pandas as pd

    class JoinedFeatureLoader(DataLoader):
        def load(self, instruments=None, start_time=None, end_time=None):
            panel = loader.load(instruments, start_time, end_time)
            added = frame.reindex(panel.index).set_axis(pd.MultiIndex.from_product([['feature'], names]), axis=1)
            if added.isna().all().any():
                raise ValueError('至少一个外部因子与冻结实验样本完全不匹配。')
            return pd.concat([panel, added], axis=1)

    return JoinedFeatureLoader()


def align_official_matrix(panel, frame, *, append, segments):
    """Align features by key, retaining the pinned handler's rows and labels."""
    import pandas as pd

    if not panel.index.is_unique or not frame.index.is_unique or not frame.columns.is_unique:
        raise ValueError('Feature alignment requires unique sample keys and factor names.')
    if append and set(frame.columns) & set(panel['feature'].columns):
        raise ValueError('Appended matrix names collide with existing Qlib factors.')
    aligned = frame.reindex(panel.index)
    present = panel.index.isin(frame.index)
    if not present.any() or aligned.isna().all().any():
        raise ValueError('At least one factor has no usable values on the official samples.')
    dates = panel.index.get_level_values('datetime')
    coverage = {}
    for name, (start, end) in segments.items():
        mask = (dates >= pd.Timestamp(start)) & (dates <= pd.Timestamp(end))
        within = aligned.loc[mask]
        coverage[name] = {
            'rows': len(within), 'matched_rows': int(present[mask].sum()),
            'factors': {col: float(value) for col, value in within.notna().mean().dropna().items()},
        }
    feature = pd.concat([panel['feature'], aligned], axis=1) if append else aligned
    return pd.concat({'feature': feature, 'label': panel['label']}, axis=1), {
        'input_rows': len(frame), 'handler_rows': len(panel), 'matched_rows': int(present.sum()),
        'missing_matrix_rows': int((~present).sum()), 'outside_handler_rows': int((~frame.index.isin(panel.index)).sum()),
        'segments': coverage,
    }
