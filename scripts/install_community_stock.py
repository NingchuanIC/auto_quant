"""Install the verified community archive as the canonical native Qlib stock store."""

import argparse
import hashlib
import json
import re
import tarfile
import time
from datetime import datetime
from pathlib import Path, PurePosixPath


def install(source, target):
    manifest = json.loads((source / 'qlib_bin.manifest.json').read_bytes())
    release = json.loads((source / 'github_release.json').read_text(encoding='utf-8-sig'))
    assets = {asset['name']: asset for asset in release['assets']}
    archive = source / 'qlib_bin.tar.gz'
    with archive.open('rb') as stream:
        archive_sha = hashlib.file_digest(stream, 'sha256').hexdigest()
    manifest_sha = hashlib.sha256((source / 'qlib_bin.manifest.json').read_bytes()).hexdigest()
    if (release['tag_name'] != manifest['release_tag']
            or f'sha256:{archive_sha}' != manifest['archive_sha256']
            or f'sha256:{archive_sha}' != assets[archive.name]['digest']
            or f'sha256:{manifest_sha}' != assets['qlib_bin.manifest.json']['digest']
            or archive.stat().st_size != manifest['archive_size_bytes']):
        raise ValueError('Release metadata, manifest and downloaded archive disagree')
    staging = target.with_name(f'{target.name}.staging')
    if target.exists() or staging.exists():
        raise FileExistsError('The native store or extraction staging path already exists')
    staging.mkdir(parents=True)
    records = {}
    field_symbols = {}
    with tarfile.open(archive, 'r|gz') as bundle:
        for member in bundle:
            key = PurePosixPath(member.name)
            if (not key.parts or key.parts[0] != 'qlib_bin'
                    or any(not re.fullmatch(r'[A-Za-z0-9_.-]+', part) or part in ('.', '..') for part in key.parts)
                    or not (member.isdir() or member.isfile())):
                raise ValueError(f'Unexpected archive member {member.name}')
            if member.isdir():
                continue
            relative = PurePosixPath(*key.parts[1:]).as_posix()
            if relative.casefold() in records:
                raise ValueError(f'Duplicate path in the archive {member.name}')
            buffer = bundle.extractfile(member).read()
            path = staging.joinpath(*key.parts[1:])
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(buffer)
            path.chmod(0o444)
            records[relative.casefold()] = hashlib.sha256(buffer).hexdigest()
            if len(key.parts) == 4 and key.parts[1] == 'features' and path.name.endswith('.day.bin'):
                field_symbols.setdefault(path.name.removesuffix('.day.bin'), set()).add(key.parts[2])
    calendar = (staging / 'calendars/day.txt').read_text(encoding='utf-8').splitlines()
    if calendar != sorted(set(calendar)) or not calendar or calendar[-1] != manifest['target_trade_date']:
        raise ValueError('Calendar does not match the release')
    for name in ('csi300', 'csi500', 'all'):
        if not (staging / 'instruments' / f'{name}.txt').stat().st_size:
            raise ValueError(f'Empty instrument set {name}')
    for code in ('sh000300', 'sh000905'):
        if not (staging / 'features' / code / 'close.day.bin').is_file():
            raise ValueError(f'Missing index close {code}')
    if not {'open', 'high', 'low', 'close', 'volume', 'vwap', 'change', 'factor'} <= field_symbols.keys():
        raise ValueError('The stock store is missing required fields')
    whole = hashlib.sha256()
    for name, digest in sorted(records.items()):
        whole.update(f'{name}\0{digest}\n'.encode())
    expected = '8a56dc5f1c1543ac782ee9d777439f78b895416eee1d28567d49918d252697b1'
    dataset = {
        **manifest, 'archive_sha256': archive_sha, 'manifest_sha256': manifest_sha,
        'readiness_sha256': expected if manifest['release_tag'] == '2026-12-01' else None,
        'source': 'community', 'dataset_version': f'chenditc-{release["tag_name"]}',
        'download_url': assets[archive.name]['browser_download_url'], 'release_url': release['html_url'],
        'installed_at': datetime.now().astimezone().isoformat(), 'calendar_first': calendar[0],
        'calendar_last': calendar[-1], 'calendar_sessions': len(calendar), 'file_count': len(records),
        'full_sha256': whole.hexdigest(), 'field_instruments': {name: len(symbols) for name, symbols in field_symbols.items()},
    }
    catalog = [{'name': name, 'description': f'Community Qlib daily field {name}',
                'source': dataset['dataset_version']} for name in sorted(field_symbols)]
    (staging / 'features/catalog.json').write_text(json.dumps(catalog, indent=2) + '\n', encoding='utf-8')
    (staging / 'dataset_manifest.json').write_text(json.dumps(dataset, indent=2) + '\n', encoding='utf-8')
    for attempt in range(6):
        try:
            staging.rename(target)
            break
        except PermissionError:
            if attempt == 5:
                raise
            time.sleep(attempt + 1)
    print(json.dumps(dataset, indent=2))


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('source', type=Path)
    cli.add_argument('target', type=Path)
    args = cli.parse_args()
    install(args.source.resolve(), args.target.resolve())
