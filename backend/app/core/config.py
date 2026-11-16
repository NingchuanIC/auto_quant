"""Filesystem configuration shared by HTTP, workers and maintenance commands.

Environment variables override the project .env. Relative paths are always
resolved against the repository root, independently of the working directory.
Importing this module does not create directories or touch user databases.
"""
import os
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[3]
load_dotenv(PROJECT_ROOT / '.env', override=False)


def configured_path(name: str, default: Path) -> Path:
    value = os.environ.get(name, '').strip()
    path = Path(value).expanduser() if value else default
    return (path if path.is_absolute() else PROJECT_ROOT / path).resolve()


DATASETS_ROOT = configured_path('QUANT_DATASETS_ROOT', PROJECT_ROOT / 'datasets')
STOCK_DATA_ROOT = configured_path('QUANT_STOCK_DATA_ROOT', DATASETS_ROOT / 'stock')
FUTURE_DATA_ROOT = configured_path('QUANT_FUTURE_DATA_ROOT', DATASETS_ROOT / 'futures')
STATE_ROOT = configured_path('QUANT_STATE_ROOT', PROJECT_ROOT / '.runtime')
ARTIFACT_ROOT = configured_path('QUANT_ARTIFACT_ROOT', STATE_ROOT / 'outputs')
FACTOR_DB = configured_path('QUANT_FACTOR_DB', STATE_ROOT / 'factor_sandbox.sqlite3')
MLRUNS_ROOT = ARTIFACT_ROOT / 'mlruns'
if 'artifacts' in MLRUNS_ROOT.parts:
    raise ValueError('QUANT_ARTIFACT_ROOT 的路径不能包含名为 artifacts 的目录；'
                     'MLflow 文件存储会拒绝该位置，请改用 outputs。')
CHARTS_ROOT = ARTIFACT_ROOT / 'charts'
FRONTEND_DIST = configured_path('QUANT_FRONTEND_DIST', PROJECT_ROOT / 'frontend' / 'dist')
