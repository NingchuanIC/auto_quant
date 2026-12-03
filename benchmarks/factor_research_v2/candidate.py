"""Run numeric-only RD-Agent candidate code on its supplied daily panel."""

import argparse
import ast
from contextlib import contextmanager
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic

SANITIZE = r"""
import os, stat, sys
import numpy as np
import pandas as pd

file, quotes_file, output_file = sys.argv[1:]
info = os.stat(file, follow_symlinks=False)
if not stat.S_ISREG(info.st_mode) or info.st_size > 512 * 1024**2:
    raise ValueError('Expected one regular, bounded factor output')
frame = pd.read_hdf(file)
quotes = pd.read_hdf(quotes_file)
if isinstance(frame, pd.Series):
    frame = frame.to_frame()
if not isinstance(frame, pd.DataFrame) or frame.shape[1] != 1:
    raise ValueError('A factor must return one numeric feature')
if list(frame.index.names) != list(quotes.index.names) or not frame.index.is_unique:
    raise ValueError('Factor must have unique datetime and instrument keys')
if not frame.index.isin(quotes.index).all() or frame.iloc[:, 0].dtype.kind not in 'iuf':
    raise ValueError('Factor contains keys outside its mounted data or nonnumeric values')
values = frame.iloc[:, 0].astype(float)
if np.isinf(values.to_numpy()).any():
    raise ValueError('Factor output contains an infinity')
frame = pd.DataFrame({'factor': values}, index=frame.index).sort_index()
with open(output_file, 'x', encoding='utf-8') as output:
    frame.to_csv(output, lineterminator='\n')
"""


@contextmanager
def open_regular(path, limit):
    """Validate the same non-followed file handle from which bytes are read."""
    if os.name == 'nt':
        import _winapi
        import msvcrt

        # GENERIC_READ, FILE_SHARE_READ, OPEN_EXISTING, FILE_FLAG_OPEN_REPARSE_POINT.
        handle = _winapi.CreateFile(str(path), 0x80000000, 1, 0, 3, 0x00200000, 0)
        try:
            if _winapi.GetFileType(handle) != 1:  # FILE_TYPE_DISK
                raise ValueError('Expected an ordinary disk file')
            fd = msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
        except BaseException:
            _winapi.CloseHandle(handle)
            raise
    else:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_size > limit or info.st_nlink != 1
                or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise ValueError('Expected a bounded, single-link regular file')
        yield stream

NUMERIC_ATTRIBUTES = frozenset("""
    read_hdf to_hdf groupby rolling transform apply mean std var sum max min median
    corr cov prod count shift diff pct_change abs rank clip replace fillna dropna copy
    sort_index sort_values reset_index droplevel to_frame astype rename reindex index
    names columns loc iloc values name shape empty DataFrame Series MultiIndex IndexSlice
    concat sqrt log log1p exp sign where nan inf isfinite isnan isin add sub mul div pow
    align expand_dims stack unstack quantile ewm cumprod cummax cummin cumsum group_keys
    levels get_level_values isna notna full_like float64
""".split())
BUILTINS = {'print', 'abs', 'len', 'min', 'max', 'float', 'int', 'sum', 'range', 'list', 'dict'}
SYSTEM_ENV = {'SYSTEMROOT', 'WINDIR', 'SYSTEMDRIVE', 'COMSPEC', 'PATH', 'TEMP', 'TMP',
              'USERPROFILE', 'LOCALAPPDATA', 'APPDATA', 'NUMBER_OF_PROCESSORS'}


def validate_numeric(source):
    tree = ast.parse(source)
    nodes = list(ast.walk(tree))
    functions = {node.name for node in nodes if isinstance(node, ast.FunctionDef)}
    direct_calls = {node.func for node in nodes if isinstance(node, ast.Call)}
    for node in nodes:
        if isinstance(node, (ast.ImportFrom, ast.ClassDef, ast.With, ast.AsyncWith,
                             ast.Global, ast.Nonlocal, ast.Delete)):
            raise ValueError('Only day-level pandas/NumPy computations are supported.')
        if isinstance(node, ast.Import) and any(
            (item.name, item.asname) not in {('numpy', 'np'), ('pandas', 'pd')} for item in node.names
        ):
            raise ValueError('Only pandas (pd) and NumPy (np) imports are supported.')
        if isinstance(node, ast.FunctionDef) and (node.decorator_list or node.name.startswith('_')):
            raise ValueError('Unsupported numeric helper.')
        if isinstance(node, ast.Name) and node.id.startswith('__') and node.id != '__name__':
            raise ValueError('Unsupported private name.')
        if isinstance(node, ast.Attribute):
            if node.attr not in NUMERIC_ATTRIBUTES:
                raise ValueError(f'Unsupported numeric attribute: {node.attr}')
            if node.attr in ('read_hdf', 'to_hdf', 'apply', 'transform') and node not in direct_calls:
                raise ValueError('Candidate methods that consume data or callbacks must be invoked directly.')
        if not isinstance(node, ast.Call):
            continue
        if isinstance(node.func, ast.Name):
            if node.func.id not in functions | BUILTINS:
                raise ValueError(f'Unsupported call: {node.func.id}')
        elif not isinstance(node.func, ast.Attribute):
            raise ValueError('Indirect calls are outside the numeric candidate contract.')
        elif node.func.attr in ('apply', 'transform'):
            callback = node.args[0] if node.args else next((k.value for k in node.keywords if k.arg == 'func'), None)
            if not (isinstance(callback, ast.Lambda)
                    or isinstance(callback, ast.Name) and callback.id in functions):
                raise ValueError('Only candidate-defined apply and transform callbacks are supported.')
        elif node.func.attr in ('shift', 'diff', 'pct_change', 'rolling'):
            if node.func.attr == 'rolling':
                if any(k.arg == 'center' and not (isinstance(k.value, ast.Constant) and k.value.value is False)
                       for k in node.keywords):
                    raise ValueError('Centered rolling windows may use future data.')
            else:
                periods = node.args[0] if node.args else next(
                    (k.value for k in node.keywords if k.arg == 'periods'), None)
                if isinstance(periods, ast.UnaryOp) and isinstance(periods.op, ast.USub):
                    raise ValueError('Negative lags may use future data.')
        elif node.func.attr in ('read_hdf', 'to_hdf'):
            expected = 'daily_pv.h5' if node.func.attr == 'read_hdf' else 'result.h5'
            if (len(node.args) != 1 or not isinstance(node.args[0], ast.Constant)
                    or node.args[0].value != expected
                    or any(k.arg not in ('key', 'mode', 'format', 'index', 'complevel') for k in node.keywords)):
                raise ValueError(f'HDF accesses must use only {expected}.')


def execute(code, quotes, result, timeout, factor_name):
    import pandas as pd

    root = Path(os.environ['RD_BENCH_RUN_ROOT']).resolve(strict=True)
    workspace = code.parent.resolve(strict=True)
    if not workspace.is_relative_to(root) or result.parent.resolve(strict=True) != workspace:
        raise ValueError('Unexpected factor workspace.')
    approved = {Path(os.environ[k]).resolve() for k in
                ('FACTOR_CoSTEER_DATA_FOLDER', 'FACTOR_CoSTEER_DATA_FOLDER_DEBUG')}
    if quotes.resolve(strict=True) not in approved:
        raise ValueError('Unexpected factor data path.')
    with open_regular(code, 512 * 1024) as stream:
        source = stream.read()
    validate_numeric(source)
    env = {k: v for k, v in os.environ.items() if k.upper() in SYSTEM_ENV}
    env.update(OPENBLAS_NUM_THREADS='1', PYTHONHASHSEED=os.environ.get('PYTHONHASHSEED', '42'))
    deadline = monotonic() + timeout
    with TemporaryDirectory(dir=workspace) as scratch:
        work = Path(scratch)
        inputs = work / 'daily_pv.h5'
        shutil.copyfile(quotes / inputs.name, inputs)
        (work / 'factor.py').write_bytes(source)
        command = [sys.executable, '-I', '-B', '-X', 'utf8']
        subprocess.run([*command, 'factor.py'], cwd=work, env=env, check=True,
                       timeout=max(0.1, deadline - monotonic()))
        raw = work / 'result.h5'
        with open_regular(raw, 512 * 1024**2):
            pass
        sanitized = work / 'factor.csv'
        subprocess.run([*command, '-c', SANITIZE, str(raw), str(inputs), str(sanitized)],
                       cwd=work, env=env, check=True, timeout=max(0.1, deadline - monotonic()))
        frame = pd.read_csv(sanitized, parse_dates=['datetime'], dtype={'instrument': str},
                            float_precision='round_trip').set_index(['datetime', 'instrument'])
        safe = work / 'safe.h5'
        frame.rename(columns={'factor': factor_name}).to_hdf(safe, key='data')
        safe.replace(result)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('code', 'quotes', 'result'):
        parser.add_argument(name, type=Path)
    parser.add_argument('timeout', type=float)
    parser.add_argument('--factor-name', required=True)
    args = parser.parse_args()
    execute(args.code, args.quotes, args.result, args.timeout, args.factor_name)
