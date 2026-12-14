"""Build and verify separate source/data ZIPs using only Python's stdlib."""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = 'MANIFEST.json'
IGNORED = {'__pycache__', '.pytest_cache', 'node_modules', 'dist', '.git', '.vite'}

# Git also lists previously tracked runtime output. Keep the portable source
# separate from raw experiment records and the report's optional trace ZIPs.
LOCAL_PREFIXES = (
    'backend/app/research_v2/skills/large_tool_results/',
    'docs/final_experiment/archive/',
    'docs/final_experiment/traces/',
    'docs/trace_report/',
)


def digest_file(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def source_files():
    # Git respects ignore rules; a second explicit allowlist prevents accidental
    # inclusion of local state even if somebody changes those rules later.
    result = subprocess.run(['git', 'ls-files', '-z', '--cached', '--others', '--exclude-standard'],
                            cwd=ROOT, check=True, capture_output=True)
    top_files = {'README.md', 'README.en.md', '.env.example', '.gitignore', '.gitattributes',
                 'CONTRIBUTING.md', 'SECURITY.md', 'LICENSE', 'LICENSE.md',
                 'NOTICE', 'CITATION.cff', 'CITATION.bib'}
    allowed = {'backend', 'benchmarks', 'frontend', 'docs', 'models', 'scripts', '.github'}
    for name in sorted(set(result.stdout.decode('utf-8').split('\0')) - {''}):
        relative = PurePosixPath(name)
        path = ROOT / name
        if relative.parts[0] not in allowed and name not in top_files:
            continue
        if name.startswith(LOCAL_PREFIXES):
            continue
        if relative.parent == PurePosixPath('docs/final_report/supplementary') and relative.suffix == '.zip':
            continue
        if any(part in IGNORED for part in relative.parts) or name.endswith('.tsbuildinfo'):
            continue
        if path.is_file():
            if path.is_symlink() or not path.resolve().is_relative_to(ROOT):
                raise ValueError(f'Unsupported link: {name}')
            if path.stat().st_size > 10 * 1024 * 1024:
                raise ValueError(f'Unexpected large source file: {name}')
            yield path, name


def data_files(root):
    root = root.resolve()
    for market in ('stock', 'futures'):
        directory = root / market
        for required in ('features/catalog.json', 'features/FEATURES.md', 'qlib_cn/calendars/day.txt'):
            if not (directory / required).is_file():
                raise ValueError(f'Missing data: {directory / required}')
        # Enumerate explicit dataset components, never user databases/models.
        components = ('features', 'qlib_cn', 'extra_features') if market == 'stock' else (
            'features', 'qlib_cn', 'raw', 'conversion', 'development_pool',
            'contracts.csv', 'contracts.parquet', 'data_quality.json',
            'instrument_mapping.parquet', 'manifest.json', 'README.md')
        for component in components:
            target = directory / component
            paths = target.rglob('*') if target.is_dir() else [target]
            for path in sorted(paths):
                if path.is_symlink() or not path.resolve().is_relative_to(root):
                    raise ValueError(f'Unsupported link: {path}')
                if path.is_file() and not any(p in IGNORED for p in path.parts):
                    if path.suffix not in {'.bin', '.txt', '.json', '.md', '.csv', '.parquet'}:
                        raise ValueError(f'Unexpected dataset file: {path}')
                    yield path, path.relative_to(root).as_posix()


def pack(files, output, kind):
    output = output.resolve()
    if output.exists():
        raise FileExistsError(f'Refusing to overwrite {output}')
    output.parent.mkdir(parents=True, exist_ok=True)
    partial = output.with_name(output.name + '.partial')
    entries = []
    with zipfile.ZipFile(partial, 'x', compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for index, (path, name) in enumerate(files, 1):
            before = path.stat()
            sha = hashlib.sha256()
            size = 0
            with path.open('rb') as src, archive.open(name, 'w', force_zip64=True) as dst:
                while chunk := src.read(1024 * 1024):
                    sha.update(chunk)
                    size += len(chunk)
                    dst.write(chunk)
            after = path.stat()
            if before.st_size != size or before.st_mtime_ns != after.st_mtime_ns:
                raise RuntimeError(f'File changed while packaging: {path}')
            entries.append({'path': name, 'bytes': size, 'sha256': sha.hexdigest()})
            if index % 10000 == 0:
                print(f'Packed {index} files', flush=True)
        manifest = {'schema_version': 1, 'kind': kind,
                    'created_at': datetime.now(timezone.utc).isoformat(),
                    'files': entries, 'total_bytes': sum(e['bytes'] for e in entries)}
        archive.writestr(MANIFEST, json.dumps(manifest, ensure_ascii=False, indent=2))
    verify(partial)
    partial.rename(output)
    sha = digest_file(output)
    output.with_name(output.name + '.sha256').write_text(f'{sha}  {output.name}\n', encoding='utf-8')
    print(json.dumps({'archive': str(output), 'files': len(entries), 'bytes': output.stat().st_size,
                      'uncompressed_bytes': manifest['total_bytes'], 'sha256': sha}, indent=2))


def verify(path):
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        if len(names) != len(set(names)):
            raise ValueError('Duplicate archive members')
        manifest = json.loads(archive.read(MANIFEST))
        if manifest.get('schema_version') != 1:
            raise ValueError('Unsupported manifest schema')
        expected = [e['path'] for e in manifest['files']]
        if len(expected) != len(set(expected)) or set(names) != set(expected) | {MANIFEST}:
            raise ValueError('Archive entries differ from manifest')
        for entry in manifest['files']:
            name = entry['path']
            relative = PurePosixPath(name)
            if relative.is_absolute() or '..' in relative.parts or ':' in name or '\\' in name:
                raise ValueError(f'Unsafe archive path: {name}')
            if archive.getinfo(name).file_size != entry['bytes']:
                raise ValueError(f'Size mismatch: {name}')
            with archive.open(name) as stream:
                if hashlib.file_digest(stream, 'sha256').hexdigest() != entry['sha256']:
                    raise ValueError(f'Checksum mismatch: {name}')
        if sum(e['bytes'] for e in manifest['files']) != manifest['total_bytes']:
            raise ValueError('Invalid total size')
    print(f'Verified {len(expected)} files: {path}', flush=True)
    return manifest


def unpack(path, target):
    manifest = verify(path)
    if manifest['kind'] != 'datasets':
        raise ValueError('Expected a dataset bundle')
    target = target.resolve()
    if target.exists() and any(target.iterdir()):
        raise ValueError('Choose an empty destination; existing data is never overwritten')
    target.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path) as archive:
        archive.extractall(target)  # All paths and hashes were checked above.
    print(f'Datasets extracted to {target}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    source = sub.add_parser('source')
    source.add_argument('--output', type=Path, default=ROOT / '.dist' / 'auto-agent-source.zip')
    data = sub.add_parser('data')
    data.add_argument('--root', type=Path, default=ROOT / 'datasets')
    data.add_argument('--output', type=Path, default=ROOT / '.dist' / 'auto-agent-datasets.zip')
    check = sub.add_parser('verify')
    check.add_argument('archive', type=Path)
    extract = sub.add_parser('unpack')
    extract.add_argument('archive', type=Path)
    extract.add_argument('--target', required=True, type=Path)
    args = parser.parse_args()
    if args.command == 'source':
        pack(source_files(), args.output, 'source')
    elif args.command == 'data':
        pack(data_files(args.root), args.output, 'datasets')
    elif args.command == 'verify':
        verify(args.archive)
    else:
        unpack(args.archive, args.target)


if __name__ == '__main__':
    main()
