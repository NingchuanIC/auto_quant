"""Verify the frozen formal registry and the evidence for its admission."""

from itertools import product

from .common import CORE_METHODS, OUTPUT, ROOT, read, sha
from .data_view import SOURCE_SHA256, sha256_file
from .model import read_model_receipt


SUCCESS = {'COMPLETED', 'BUDGET_EXHAUSTED'}
BUDGET_TERMINALS = {'INSUFFICIENT_REMAINING_BUDGET', 'CORRECT_REJECTION', 'UNRECOVERABLE_FAILURE', 'CANCELLED'}


def verify_admission(manifest):
    """Apply the original Pilot acceptance criteria to its verified recovery."""
    admission = manifest.get('formal_admission', {})
    if manifest.get('development_pilot', {}).get('passed') and not admission:
        return
    if admission.get('status') != 'passed_with_supplement':
        raise ValueError('Formal execution requires a passed development pilot or verified supplemental evidence.')
    original = manifest['development_pilot']
    expected = set(product(('D001', 'D002', 'D003'), CORE_METHODS))
    accepted = set()
    protocols = []
    registered = {}
    for evidence in admission['evidence']:
        root = OUTPUT / evidence['batch']
        for name, digest in evidence['sha256'].items():
            if sha256_file(root / name) != digest:
                raise ValueError(f'Changed Pilot evidence: {root.name}/{name}.')
        if set(evidence['sha256']) != {'task_manifest.json', 'pilot_status.json',
                                      'evaluation_summary.json', 'rd_agent_checkout.json'}:
            raise ValueError('Incomplete Pilot evidence fingerprints.')
        launch = read(root / 'task_manifest.json')
        results = read(root / 'evaluation_summary.json')
        statuses = read(root / 'pilot_status.json')
        if read(root / 'rd_agent_checkout.json') != manifest['rd_agent_checkout']:
            raise ValueError(f'Changed Pilot RD-Agent checkout: {root.name}.')
        if launch.get('mock_llm') is not False or sha(launch['tasks']) != launch['tasks_sha256']:
            raise ValueError(f'Invalid Pilot task provenance: {root.name}.')
        protocols.append((read_model_receipt(launch), *(
            launch[key] for key in ('methods', 'seed', 'budget_hours_per_method', 'dataset_sha256',
                                    'rd_agent_commit', 'threads', 'workers')), results['holdout_window']))
        for task in launch['tasks']:
            previous = registered.setdefault(task['task_id'], task)
            if previous != task:
                raise ValueError(f'Supplemental Pilot task differs: {task["task_id"]}.')
        for result in results['results']:
            task, method = result['task_id'], result['method']
            common, holdout = result['common'], result['holdout']
            if (task, method) not in expected or task not in {t['task_id'] for t in launch['tasks']}:
                raise ValueError(f'Unexpected Pilot result: {task}/{method}.')
            if (statuses.get(f'{task}/{method}') in SUCCESS
                    and common['execution_success'] and holdout['execution_success']
                    and common['seed'] is not None and holdout['seed'] is not None
                    and (task == 'D003' or common['seed_accuracy'] is not None)):
                accepted.add((task, method))
        if root.name == original['batch']:
            if (evidence['sha256']['evaluation_summary.json'] != original['evaluation_summary_sha256']
                    or results['pilot_passed'] != original['passed']
                    or sum(s in SUCCESS for s in statuses.values()) != original['execution_successes']):
                raise ValueError('Historical development Pilot receipt differs from the registry.')
    if len(protocols) < 2 or any(p != protocols[0] for p in protocols[1:]) or accepted != expected:
        raise ValueError('Pilot evidence does not cover all six executions under one research protocol.')
    if original['batch'] not in {entry['batch'] for entry in admission['evidence']}:
        raise ValueError('The original Pilot evidence is missing.')


def verify_freeze(manifest):
    freeze = manifest.get('formal_freeze', {})
    if not freeze:
        raise ValueError('The formal protocol fingerprint is missing.')
    for name, digest in freeze['files_sha256'].items():
        actual = sha256_file(ROOT / name)
        if actual == digest:
            continue
        recovery = manifest.get('formal_recovery_adapter', {})
        if (name != 'benchmarks/factor_research_v2/evaluation.py'
                or actual not in {recovery.get('recovery_evaluator_sha256'),
                                  manifest.get('runtime_evaluator', {}).get('sha256')}
                or sha256_file(ROOT / recovery['original_evaluator']) != digest):
            raise ValueError(f'Changed formal protocol input: {name}.')
    evaluation = manifest['common_evaluation']
    window = evaluation.get('formal_holdout_window')
    audit = read(ROOT / freeze['holdout_data_audit'])
    calendar = audit.get('calendar', {})
    if (not isinstance(window, list) or len(window) != 2
            or evaluation['formal_holdout_window_status'] != 'frozen'
            or [calendar.get('backtest_first'), calendar.get('backtest_last')] != window
            or audit.get('ready') is not True or audit.get('sha256') != freeze['holdout_dataset_sha256']
            or freeze['canonical_dataset_sha256'] != SOURCE_SHA256):
        raise ValueError('The formal Holdout does not match the verified data audit.')
    return freeze


def terminal_sources(root, launch, recoveries):
    """Bind each scheduled execution to its original immutable batch receipts."""
    if launch.get('split') != 'formal':
        raise ValueError('Recovery receipts apply to a formal batch.')
    protocol = ('split', 'seed', 'budget_hours_per_method', 'dataset_sha256', 'rd_agent_commit',
                'threads', 'workers', 'mock_llm', 'holdout_window', 'formal_freeze')
    registered = {task['task_id']: task for task in launch['tasks']}
    planned = {f'{task}/{method}': (task, method) for task, method in product(registered, launch['methods'])}
    sources, receipts = {}, []
    for batch in (root, *recoveries):
        if batch.parent != root.parent or batch.name in {evidence['batch'] for evidence in receipts}:
            raise ValueError('Each recovery must be a distinct sibling benchmark batch.')
        manifest_path, status_path = (batch / name for name in ('task_manifest.json', 'pilot_status.json'))
        manifest = read(manifest_path)
        if not status_path.is_file():
            raise ValueError(f'{batch.name} has no terminal research receipts. Holdout must wait.')
        if (not manifest or any(manifest.get(key) != launch.get(key) for key in protocol)
                or manifest.get('research_mode', 'adaptive') != launch.get('research_mode', 'adaptive')
                or read_model_receipt(manifest) != read_model_receipt(launch)
                or sha(manifest['tasks']) != manifest['tasks_sha256']
                or not set(manifest['methods']) <= set(launch['methods'])
                or any(registered.get(task['task_id']) != task for task in manifest['tasks'])):
            raise ValueError(f'Recovery protocol differs: {batch.name}.')
        scheduled = {f'{task["task_id"]}/{method}' for task, method in product(manifest['tasks'], manifest['methods'])}
        statuses = read(status_path)
        if not set(statuses) <= scheduled:
            raise ValueError(f'Unexpected recovery status keys in {batch.name}.')
        for key, outcome in statuses.items():
            if key not in planned or planned[key] in sources:
                raise ValueError(f'Duplicate or unexpected terminal receipt: {key}.')
            task, method = planned[key]
            leaf = batch / 'methods' / method / task / f'seed-{launch["seed"]}'
            allowed = SUCCESS | {'ERROR', 'BLOCKED'}
            if method == 'autoquant' and launch.get('research_mode') == 'budget_driven':
                allowed |= BUDGET_TERMINALS
            if (outcome not in allowed
                    or read(leaf / 'launch_result.json').get('status') != outcome):
                raise ValueError(f'Recovery run status differs from its supervisor: {key}.')
            sources[task, method] = batch
        receipts.append({'batch': batch.name, 'task_manifest_sha256': sha256_file(manifest_path),
                         'pilot_status_sha256': sha256_file(status_path), 'terminal_runs': len(statuses)})
    if set(sources) != set(planned.values()):
        raise ValueError(f'Research has {len(sources)}/{len(planned)} terminal receipts. Holdout must wait.')
    return sources, receipts
