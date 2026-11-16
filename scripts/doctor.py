"""Read-only checks for configuration, installed dependencies and market files."""
import importlib.metadata
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
from app.core import config


def main():
    errors = []
    print(f'Python: {sys.version.split()[0]} ({sys.executable})')
    for name in ('fastapi', 'uvicorn', 'pyqlib', 'lightgbm', 'xgboost', 'torch',
                 'numpy', 'pandas', 'deepagents', 'langchain-anthropic', 'python-dotenv'):
        try:
            print(f'{name}: {importlib.metadata.version(name)}')
        except importlib.metadata.PackageNotFoundError:
            errors.append(f'Missing dependency: {name}')
    for market, root in (('stock', config.STOCK_DATA_ROOT), ('futures', config.FUTURE_DATA_ROOT)):
        print(f'{market}: {root}')
        required = ['features/catalog.json', 'features/FEATURES.md', 'qlib_cn/calendars/day.txt',
                    'qlib_cn/instruments/test250.txt' if market == 'stock' else 'qlib_cn/instruments/main_dev.txt']
        missing = [item for item in required if not (root / item).is_file()]
        errors.extend(f'Missing {market}: {item}' for item in missing)
        if 'features/catalog.json' not in missing:
            entries = json.loads((root / 'features/catalog.json').read_text(encoding='utf-8'))
            for entry in entries:
                if not any((root / 'features' / (entry['name'] + '.day')).glob('*.bin')):
                    errors.append(f'Missing {market} field binaries: {entry["name"]}')
            print(f'  Registered fields: {len(entries)}')
    print(f'State: {config.STATE_ROOT}\nArtifacts: {config.ARTIFACT_ROOT}\nFactor database: {config.FACTOR_DB}')
    print(f'Frontend build: {"ready" if (config.FRONTEND_DIST / "index.html").is_file() else "missing; run npm run build"}')
    result = subprocess.run([sys.executable, '-m', 'pip', 'check'])
    if result.returncode:
        errors.append('pip check failed')
    for error in errors:
        print(f'ERROR: {error}')
    print('Configuration check passed (not a complete market-quality audit).' if not errors else 'Configuration check failed.')
    return int(bool(errors))


if __name__ == '__main__':
    raise SystemExit(main())
