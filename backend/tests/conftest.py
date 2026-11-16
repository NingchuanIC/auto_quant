"""Keep regression tests independent of market downloads and personal state."""
import os
import tempfile
from pathlib import Path

_state = tempfile.TemporaryDirectory(prefix='quant-regression-')
os.environ['QUANT_STATE_ROOT'] = _state.name
os.environ['QUANT_ARTIFACT_ROOT'] = str(Path(_state.name) / 'outputs')
os.environ['QUANT_FACTOR_DB'] = str(Path(_state.name) / 'factors.sqlite3')
os.environ['QUANT_STOCK_DATA_ROOT'] = str(Path(__file__).parent / 'fixtures' / 'stock')
os.environ['QUANT_FUTURE_DATA_ROOT'] = str(Path(__file__).parent / 'fixtures' / 'futures')


def pytest_sessionfinish(session, exitstatus):
    _state.cleanup()
