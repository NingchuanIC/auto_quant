"""Pin the narrowly audited exceptions for the canonical community snapshot."""

import hashlib
import json

RELEASE = 'chenditc-2026-12-01'
ARCHIVE_SHA256 = 'f75568b476c2d9e12d6d2326ac38c9894cd6d90944a12b2373a771ffa6c686a4'
DATA_SHA256 = '8a56dc5f1c1543ac782ee9d777439f78b895416eee1d28567d49918d252697b1'
ANOMALIES_SHA256 = 'a750db9db815bca3d07f97ab860c38678f4a1359d2c0b569f8360a8e8e66ccc0'
HOLDOUT_DATA_SHA256 = 'bda94d4e759f8c318567424aa7dcec5070adbff922429467e36442e95d7b583b'
HOLDOUT_ANOMALIES_SHA256 = '67c5716e97573648d480063fe2a9aebae54a973ab9b1ebb882cf3891db6bf75e'
HOLDOUT_AUDITS = {
    ('csi300', 'SH000300', '2023-01-01', '2024-12-31'): (HOLDOUT_DATA_SHA256, HOLDOUT_ANOMALIES_SHA256, 412),
    ('csi300', 'SH000300', '2025-09-30', '2026-09-14'): (
        'a8d9420f66852ae2c1ed12dc86e9694291b60f0c8e2fa30e77c9ef36fe5ca37f',
        'cedff5081001fcd6c9c299d00be8dac99b13976c13bbd9d6de77691ee2582cc5',
        395,
    ),
}


def accepted_exception(provider, source, version, data_digest, anomalies, *, window=None):
    audit = HOLDOUT_AUDITS.get(window)
    holdout = audit is not None and data_digest == audit[0]
    if (source, version) != ('community', RELEASE) or not (data_digest == DATA_SHA256 or holdout):
        return None
    scope = provider / 'dataset_manifest.json'
    if not scope.is_file():
        return None
    try:
        manifest = json.loads(scope.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        return None
    if not isinstance(manifest, dict):
        return None
    digest = hashlib.sha256(json.dumps(anomalies, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    if (manifest.get('archive_sha256'), manifest.get('readiness_sha256')) != (ARCHIVE_SHA256, DATA_SHA256):
        return None
    if digest != (audit[1] if holdout else ANOMALIES_SHA256):
        return None
    if holdout:
        first_member = {}
        for line in (provider / 'instruments/csi300.txt').read_text(encoding='utf-8').splitlines():
            symbol, start, _ = line.split('\t')
            first_member[symbol] = min(start, first_member.get(symbol, start))
        first_listing = {}
        for line in (provider / 'instruments/all.txt').read_text(encoding='utf-8').splitlines():
            symbol, start, _ = line.split('\t')
            first_listing[symbol] = min(start, first_listing.get(symbol, start))
        rows = anomalies['missing_change_with_close']
        if len(rows) != audit[2] or anomalies['membership_outside_exchange'] or any(
            first_listing.get(symbol) != day or first_member.get(symbol, '9999') <= day for symbol, day in rows
        ):
            return None
        return {'release': RELEASE, 'archive_sha256': ARCHIVE_SHA256, 'readiness_sha256': data_digest,
                'anomalies_sha256': digest, 'policy': 'Holdout listing-day exception with no current or prior CSI300 membership.',
                'verification': 'Audit actual Qlib holdings and fills before marking the evaluation complete.'}
    # DATA_SHA256 already binds the exact calendar, constituent intervals and trading binaries.
    return {'release': RELEASE, 'archive_sha256': ARCHIVE_SHA256, 'readiness_sha256': DATA_SHA256,
            'anomalies_sha256': digest, 'policy': 'Retain the source rows and Qlib Exchange handling.'}
