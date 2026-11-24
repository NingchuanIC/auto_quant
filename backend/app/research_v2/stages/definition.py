import json
from pathlib import Path

from ..capabilities import Capability, verify_output


def define_stage(source, *, description, parameters, module_input, output, preflight, execute, worker, timeout=600,
                 artifact_type=None, prepare_parameters=None, approval_check=None, iteration_update=None):
    folder = Path(source).parent
    metadata = json.loads((folder / 'stage.json').read_text(encoding='utf-8'))
    return Capability(
        f'stage.{folder.name}', description, parameters, output, artifact_type or f'Stage{folder.name.title()}',
        preflight, execute, verify_output, worker=worker, module_input=module_input,
        requires_model=metadata['requires_model'], timeout_seconds=timeout, stage=metadata,
        prepare_parameters=prepare_parameters, approval_check=approval_check, iteration_update=iteration_update,
    )
