"""Derive an immutable Qlib research window from the pinned community snapshot."""

import argparse
from bisect import bisect_left, bisect_right
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import struct
import tarfile


FIELDS = ('open', 'close', 'high', 'low', 'volume', 'factor')
EXECUTION_FIELDS = ('change',)
SOURCE_SHA256 = 'b90bb52b2c5d9ab2eec1d47b21f91096c52f3968ead2e02baf5f6de6275468cb'
READINESS_SHA256 = '8a56dc5f1c1543ac782ee9d777439f78b895416eee1d28567d49918d252697b1'
FIRST = '2007-10-08'
LAST = '2020-08-04'
HOLDOUT_FIRST, HOLDOUT_LAST = '2023-01-01', '2024-12-31'


def inventory(provider):
    pending = [provider / name for name in ('calendars', 'instruments', 'features')]
    files = []
    while pending:
        directory = pending.pop()
        if directory.is_symlink() or (hasattr(directory, 'is_junction') and directory.is_junction()):
            raise ValueError(f'Stock folder is a symbolic link or junction: {directory}')
        with os.scandir(directory) as entries:
            for entry in entries:
                if entry.is_symlink():
                    raise ValueError(f'Stock inventory contains a symbolic link: {entry.name}')
                if entry.is_dir(follow_symlinks=False):
                    pending.append(Path(entry.path))
                elif entry.is_file(follow_symlinks=False) and entry.name != 'catalog.json':
                    files.append(Path(entry.path))
    return sorted(files, key=lambda file: file.relative_to(provider).as_posix().casefold())


def fingerprint(provider, files):
    digest = hashlib.sha256()
    previous = None
    with ThreadPoolExecutor(max_workers=8) as workers:
        for file, value in zip(files, workers.map(sha256_file, files), strict=True):
            name = file.relative_to(provider).as_posix().casefold()
            if previous == name:
                raise ValueError(f'Invalid inventory entry {name}')
            previous = name
            digest.update(f'{name}\0{value}\n'.encode())
    return digest.hexdigest()


def sha256_file(path):
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def records(provider, archive):
    if archive is None:
        for file in inventory(provider):
            if not file.is_symlink():
                yield file.relative_to(provider), file.read_bytes()
        return
    with tarfile.open(archive, mode='r|gz') as contents:
        for info in contents:
            if not info.isfile():
                continue
            name = Path(info.name)
            if name.parts and name.parts[0] == 'qlib_bin':
                name = Path(*name.parts[1:])
            if (name.is_absolute() or '..' in name.parts or name.parts[0] not in ('calendars', 'instruments', 'features')
                    or name.name == 'catalog.json'):
                raise ValueError(f'Unexpected canonical archive entry {info.name}')
            yield name, contents.extractfile(info).read()


def digest_entries(entries):
    digest = hashlib.sha256()
    for name, value in sorted(entries.items()):
        digest.update(f'{name}\0{value}\n'.encode())
    return digest.hexdigest()


def binary_slice(raw, left, right, source_days):
    if len(raw) < 8 or len(raw) % 4:
        raise ValueError('Invalid Qlib binary length')
    original, = struct.unpack_from('<f', raw)
    if not original.is_integer() or not 0 <= original < source_days:
        raise ValueError('Invalid Qlib calendar offset')
    offset = int(original)
    stop = offset + len(raw) // 4 - 1
    if stop > source_days:
        raise ValueError('Binary references data after the canonical calendar')
    start, end = max(offset, left), min(stop, right)
    if start >= end:
        return None
    return struct.pack('<f', start - left) + raw[4 * (1 + start - offset):4 * (1 + end - offset)]


def build(provider, output, archive=None):
    manifest = json.loads((provider / 'dataset_manifest.json').read_text(encoding='utf-8-sig'))
    if manifest['release_tag'] != '2026-12-01' or (archive and sha256_file(archive) != manifest['archive_sha256']):
        raise ValueError('Canonical release or archive hash differs from the preregistered source')
    days = (provider / 'calendars/day.txt').read_text(encoding='utf-8').splitlines()
    left, right = bisect_left(days, FIRST), bisect_right(days, LAST)
    if not days[left:right] or (days[left], days[right - 1]) != (FIRST, LAST):
        raise ValueError('Unexpected research calendar')
    holdout_start, holdout_end = bisect_left(days, HOLDOUT_FIRST), bisect_right(days, HOLDOUT_LAST)
    if holdout_start >= holdout_end or len(days) - holdout_end < 2:
        raise ValueError('The canonical calendar lacks holdout or the label tail')

    provider_out = output / 'qlib_cn'
    for folder in ('calendars', 'instruments', 'features'):
        (provider_out / folder).mkdir(parents=True, exist_ok=False)
    written = {}

    def save(name, raw):
        target = provider_out / name
        target.parent.mkdir(exist_ok=True)
        target.write_bytes(raw)
        written[name.as_posix().casefold()] = hashlib.sha256(raw).hexdigest()

    save(Path('calendars/day.txt'), ('\n'.join(days[left:right]) + '\n').encode())
    for market in ('all', 'csi300'):
        lines = (provider / 'instruments' / f'{market}.txt').read_text(encoding='utf-8').splitlines()
        kept = []
        for line in lines:
            symbol, start, end = line.split('\t')
            if start <= LAST and end >= FIRST:
                kept.append(f'{symbol}\t{max(FIRST, start)}\t{min(LAST, end)}')
        save(Path('instruments') / f'{market}.txt', ('\n'.join(kept) + '\n').encode())
    original = {}
    allowed = {f'{field}.day.bin' for field in FIELDS + EXECUTION_FIELDS}
    for name, raw in records(provider, archive):
        key = name.as_posix().casefold()
        if key in original:
            raise ValueError(f'Duplicate archive entry {name}')
        original[key] = hashlib.sha256(raw).hexdigest()
        if name.parts[0] in ('calendars', 'instruments') and (provider / name).read_bytes() != raw:
            raise ValueError('Installed calendar or membership differs from the canonical archive')
        if name.name not in allowed:
            continue
        clipped = binary_slice(raw, left, right, len(days))
        if clipped is not None:
            save(name, clipped)
    if digest_entries(original) != SOURCE_SHA256:
        raise ValueError('Canonical file fingerprint differs from the preregistered source')

    catalog = [{'name': field, 'description': f'Frozen research data field {field}', 'source': 'chenditc-2026-12-01'}
               for field in FIELDS]
    (provider_out / 'features/catalog.json').write_text(json.dumps(catalog, indent=2) + '\n', encoding='utf-8')
    result = {
        'release_tag': manifest['release_tag'], 'source': 'chenditc/investment_data',
        'dataset_version': 'chenditc-2026-12-01-research-2020-08-04',
        'archive_sha256': manifest['archive_sha256'], 'canonical_full_sha256': SOURCE_SHA256,
        'canonical_csi300_sha256': READINESS_SHA256, 'full_sha256': digest_entries(written),
        'calendar_first': FIRST, 'calendar_last': LAST, 'calendar_sessions': right - left,
        'files_hashed': len(written), 'fields': FIELDS, 'execution_only_fields': EXECUTION_FIELDS,
        'holdout_calendar': {'first': days[holdout_start], 'last': days[holdout_end - 1],
                             'sessions': holdout_end - holdout_start, 'label_tail': days[holdout_end:holdout_end + 2]},
    }
    (provider_out / 'dataset_manifest.json').write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('canonical', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--archive', type=Path, help='Stream the existing pinned archive instead of walking every installed file.')
    args = parser.parse_args()
    canonical, output = args.canonical.resolve(), args.output.resolve()
    if output.exists() or output.is_relative_to(canonical) or canonical.is_relative_to(output):
        parser.error('Output must be a new directory separate from the canonical data.')
    print(json.dumps(build(canonical, output, args.archive), indent=2))
