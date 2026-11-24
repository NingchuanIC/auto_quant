"""Resolve the registered daily file from one committed experiment."""
import hashlib
import json
from pathlib import Path

from app.core.config import ARTIFACT_ROOT
from app.integrations.qlib.daily_rank_ic import FILENAME
from .contracts import ResearchError


def read_daily_rank_ic(artifact):
    if artifact['type'] != 'StageExperiment':
        raise ResearchError('INCOMPATIBLE_ARTIFACT', '逐日 Rank IC 需要实验或评估产物')
    source_id = artifact['id']
    if not artifact['content']['training_metadata'].get('daily_rank_ic'):
        return {'status': 'unavailable', 'reason': 'experiment_has_no_daily_rank_ic',
                'experiment_artifact_id': source_id}
    for stored in artifact['files']:
        if Path(stored['path']).name != FILENAME:
            continue
        try:
            path = (ARTIFACT_ROOT / stored['path']).resolve()
            path.relative_to(ARTIFACT_ROOT.resolve())
            data = path.read_bytes()
            if len(data) == stored['size'] and hashlib.sha256(data).hexdigest() == stored['sha256']:
                return {**json.loads(data), 'status': 'available', 'experiment_artifact_id': source_id,
                        'sha256': stored['sha256']}
        except (OSError, ValueError):
            pass
        break
    raise ResearchError('INCOMPATIBLE_ARTIFACT', '已登记的逐日 Rank IC 文件缺失或已变化', 409)
