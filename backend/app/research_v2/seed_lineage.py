"""Bind explicit Seed submissions to immutable stage artifacts."""
from hashlib import sha256

from .store import encode


def record_hypothesis_lineage(records, artifact):
    specifications = records.items('seed_specification')
    if not specifications:
        return
    spec = specifications[0]
    history = records.items('factor_implementation')
    first = next((entry for entry in history if entry['role'] == 'original_seed'), None)
    revisions = sum(entry['role'] == 'seed_revision' for entry in history)
    factors = artifact['content']['factor_specifications']
    has_multiple_originals = sum(f.get('submission_role') == 'original_seed' for f in factors) > 1
    previous_reflection = artifact['metadata'].get('stage_lineage', {}).get('previous_reflection')
    parent = (records.get('artifact', previous_reflection)['metadata']['stage_lineage'].get('hypothesis')
              if previous_reflection else None)
    entries = {}
    for factor in factors:
        declared = factor.get('submission_role')
        role, version = declared or 'unclassified', None
        source = factor['qlib_expression']
        digest = sha256(encode(factor).encode()).hexdigest()
        if role == 'original_seed':
            if first or artifact['metadata']['iteration'] != 1 or has_multiple_originals:
                role = 'identity_conflict'
            else:
                version = 1
        elif role == 'seed_revision':
            if first:
                revisions += 1
                version = revisions + 1
            else:
                role = 'identity_conflict'
        entry = {'id': f'{artifact["id"]}:{factor["factor_id"]}', 'role': role, 'declared_role': declared,
                 'seed_specification_id': spec['id'], 'task_id': spec['task_id'], 'seed_version': version,
                 'hypothesis_artifact_id': artifact['id'], 'iteration': artifact['metadata']['iteration'],
                 'original_implementation_id': first['id'] if first and role == 'seed_revision' else None,
                 'derived_from_implementation_id': f'{parent}:{factor["factor_id"]}' if parent and role == 'derived_candidate' else None,
                 'implementation_sha256': digest, 'factor_id': factor['factor_id'], 'expression': source,
                 'specification': factor}
        if version == 1:
            first = entry
        records.put('factor_implementation', entry)
        entries[factor['factor_id']] = {key: value for key, value in entry.items() if key != 'specification'}
    artifact['metadata']['factor_lineage'] = entries
    records.event('research.factor_lineage_recorded', {'hypothesis_artifact_id': artifact['id'], 'factors': list(entries.values())})


def seed_study(records):
    specs = records.items('seed_specification')
    if not specs:
        return None
    entries = records.items('factor_implementation')
    proposals = [{'reflection_artifact_id': a['id'],
                  'source_hypothesis_artifact_id': a['metadata']['stage_lineage'].get('hypothesis'),
                  'factors': a['content']['next_factor_specifications']}
                 for a in records.items('artifact') if a['type'] == 'StageReflection'
                 and a['quality'] == 'verified' and a['content'].get('next_factor_specifications')]
    return {'session_id': records.session_id, 'original_seed_specification': specs[0],
            'first_seed_implementation': next((e for e in entries if e['role'] == 'original_seed'), None),
            'seed_revisions': [e for e in entries if e['role'] == 'seed_revision'], 'derived_proposals': proposals,
            'derived_candidates': [e for e in entries if e['role'] == 'derived_candidate'],
            'unclassified_candidates': [e for e in entries if e['role'] in ('unclassified', 'identity_conflict')]}


def export_lineage(store, sessions, best, library):
    studies = []
    for session in sessions:
        with store.transaction(session['id'], write=False) as records:
            if study := seed_study(records):
                studies.append(study)
    if not studies:
        return None
    best = best or {}
    final = {'id': 'final', 'experiment_id': best.get('experiment_id'), 'evaluation_id': best.get('evaluation_id'),
             'factors': library, 'candidate_lineage': best.get('factor_lineage', {})}
    session_id = best.get('session_id') or studies[-1]['session_id']
    with store.transaction(session_id) as records:
        existing = records.items('final_factor_library')
        if not existing or existing[0] != final:
            records.put('final_factor_library', final, update=bool(existing))
            records.event('research.final_library_frozen', final)
    return {'schema_version': 1, 'studies': studies, 'final_selected_library': final}
