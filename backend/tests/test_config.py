"""Configuration must survive a different cwd and a worker process boundary."""
import json
import os
import subprocess
import sys
from pathlib import Path


def test_external_market_roots_and_independent_artifacts(tmp_path):
    backend = Path(__file__).resolve().parents[1]
    env = {**os.environ, 'PYTHONPATH': str(backend),
           'QUANT_STOCK_DATA_ROOT': str(tmp_path / 'external-stock'),
           'QUANT_FUTURE_DATA_ROOT': str(tmp_path / 'external-futures'),
           'QUANT_ARTIFACT_ROOT': str(tmp_path / 'models'),
           'QUANT_STATE_ROOT': str(tmp_path / 'user-state')}
    result = subprocess.run([sys.executable, '-c',
        'import json; from app.core.config import *; '
        'from app.integrations.qlib.feature_catalog import FEATURE_ROOT,FUTURE_FEATURE_ROOT; '
        'print(json.dumps([str(p) for p in (FEATURE_ROOT,FUTURE_FEATURE_ROOT,MLRUNS_ROOT,CHARTS_ROOT,STATE_ROOT)]))'],
        cwd=tmp_path, env=env, check=True, capture_output=True, text=True)
    assert json.loads(result.stdout) == [str(tmp_path / part) for part in
        ('external-stock/features', 'external-futures/features', 'models/mlruns', 'models/charts', 'user-state')]
    assert not (tmp_path / 'user-state').exists()


def test_relative_paths_are_repository_relative(tmp_path):
    backend = Path(__file__).resolve().parents[1]
    env = {**os.environ, 'PYTHONPATH': str(backend), 'QUANT_STOCK_DATA_ROOT': 'external-data/stock'}
    result = subprocess.run([sys.executable, '-c', 'from app.core.config import STOCK_DATA_ROOT; print(STOCK_DATA_ROOT)'],
                            cwd=tmp_path, env=env, check=True, capture_output=True, text=True)
    assert Path(result.stdout.strip()) == backend.parent / 'external-data' / 'stock'


def test_mlflow_reserved_ancestor_has_actionable_error(tmp_path):
    backend = Path(__file__).resolve().parents[1]
    env = {**os.environ, 'PYTHONPATH': str(backend),
           'QUANT_ARTIFACT_ROOT': str(tmp_path / 'artifacts' / 'outputs'), 'PYTHONUTF8': '1'}
    result = subprocess.run([sys.executable, '-c', 'import app.core.config'],
                            cwd=tmp_path, env=env, capture_output=True, text=True, encoding='utf-8')
    assert result.returncode != 0
    assert 'QUANT_ARTIFACT_ROOT' in result.stderr and 'outputs' in result.stderr
