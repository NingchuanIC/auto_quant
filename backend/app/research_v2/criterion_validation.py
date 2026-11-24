"""Scope closing decisions to the approved clauses and observations of this study."""
import json
from hashlib import sha256
from typing import Literal

from pydantic import Field

from app.contracts.base import Contract
from .criterion_logic import AtomReading, bind_logic, compile_condition


class CriterionAssessment(Contract):
    criterion_id: str
    status: Literal['met', 'not_met', 'undetermined']
    evidence_refs: list[str] = Field(max_length=20, description='IDs of the observed evidence used for this clause.')
    observation_paths: list[str] = Field(max_length=30, description=(
        'JSON pointers relative to the owning evidence observations, for example /statistics/signal_days. '
        'For a different cited record use evidence_id#/path. An unresolved clause may have no observations.'))
    atoms: list[AtomReading] = Field(default_factory=list, description=(
        'One reading per source atom_id for clauses with a compiled premise; otherwise leave empty.'))


def invalid(code, message):
    # Contracts may import the assessment schema for a decision; resolve the error class at call time.
    from .contracts import ResearchError
    return ResearchError(code, message)


def criterion_catalog(facts):
    """Rebuild immutable references to verbatim clauses from the frozen, approved contracts."""
    evidence = {e['id']: e for e in facts['evidence'] if e.get('quality') == 'verified'}
    hypotheses = {h['id']: h.get('iteration') for h in facts.get('hypotheses', [])}
    catalog = []
    seen = set()
    for contract in facts.get('measurement_criteria', []):
        owner = contract['evidence_id']
        if owner not in evidence or owner in seen:
            raise invalid('CRITERION_SOURCE_INVALID', '登记判据的来源不唯一或缺少已核实的执行证据')
        seen.add(owner)
        observed = evidence[owner].get('observations') or {}
        inferred = hypotheses.get(observed.get('hypothesis_id'))
        iteration = contract.get('iteration', inferred)
        if inferred is not None and iteration != inferred:
            raise invalid('CRITERION_SOURCE_INVALID', '登记判据的轮次与执行所用假设不一致')
        for kind in ('success', 'failure'):
            for index, source in enumerate(contract.get(kind + '_criteria') or [], 1):
                if not isinstance(source, str) or not source.strip():
                    raise invalid('CRITERION_SOURCE_INVALID', '登记判据缺少原文')
                original_hash = sha256(source.encode()).hexdigest()
                identity = json.dumps([owner, iteration, kind, index, original_hash], separators=(',', ':'))
                fingerprint = sha256(identity.encode()).hexdigest()[:12]
                criterion_id = f"r{iteration if iteration is not None else 'x'}-{kind[0]}{index}-{fingerprint}"
                row = {'criterion_id': criterion_id, 'evidence_id': owner, 'iteration': iteration,
                       'kind': kind, 'index': index, 'text': source, 'source_sha256': original_hash}
                logic = compile_condition(source, criterion_id)
                if logic:
                    row['logic'] = logic
                catalog.append(row)
    return catalog


def resolve_observation(observed, pointer):
    """Resolve a concrete RFC 6901 path; a missing value is distinct from a recorded null."""
    if not pointer.startswith('/') or pointer == '/':
        raise ValueError('须填写观测对象内具体字段的 JSON 指针')
    value = observed
    for encoded in pointer[1:].split('/'):
        if '~' in encoded.replace('~1', '').replace('~0', ''):
            raise ValueError('JSON 指针转义无效')
        part = encoded.replace('~1', '/').replace('~0', '~')
        if isinstance(value, dict) and part in value:
            value = value[part]
        elif isinstance(value, list) and part.isascii() and part.isdecimal() and str(int(part)) == part and int(part) < len(value):
            value = value[int(part)]
        else:
            raise ValueError('记录中不存在这个观测字段')
    return value


def bind_paths(key, owner, refs, paths, evidence):
    values = []
    for reference in dict.fromkeys(paths):
        ref, split, pointer = reference.partition('#')
        if not split:
            ref, pointer = owner, reference
        ref = ref or owner
        if split and ref not in evidence and ref.startswith('/') and ref[1:] in evidence:
            ref = ref[1:]
        if ref not in refs:
            raise invalid('CRITERION_EVIDENCE', f'{key} 的观测指针未绑定已引用证据 {ref}')
        if pointer.startswith('/observations/'):
            pointer = pointer[len('/observations'):]
        try:
            value = resolve_observation(evidence[ref].get('observations') or {}, pointer)
        except ValueError as err:
            raise invalid('CRITERION_EVIDENCE', f'{key} 的 {reference} 无法定位：{err}') from err
        values.append({'evidence_id': ref, 'path': pointer, 'value': value})
    return values


def bind_assessments(catalog, evidence, assessments):
    submitted = {s.criterion_id: s for s in assessments}
    if len(submitted) != len(assessments) or set(submitted) != {row['criterion_id'] for row in catalog}:
        raise invalid('CRITERION_COVERAGE', '每条登记判据须按其原始编号单独评估一次')
    results = {}
    for row in catalog:
        key, owner = row['criterion_id'], row['evidence_id']
        claim = submitted[key]
        refs = list(dict.fromkeys(claim.evidence_refs))
        if not set(refs).issubset(evidence):
            raise invalid('CRITERION_EVIDENCE', f'{key} 引用了冻结材料之外的证据')
        atom_ids = {atom['atom_id'] for atom in row.get('logic', {}).get('atoms', [])}
        if len(claim.atoms) != len(atom_ids) or {atom.atom_id for atom in claim.atoms} != atom_ids:
            raise invalid('CRITERION_ATOM_COVERAGE', f'{key} 须逐项填写原文中列出的 atom_id')
        atoms = {}
        paths = list(claim.observation_paths)
        for atom in claim.atoms:
            witnesses = bind_paths(atom.atom_id, owner, refs, atom.observation_paths, evidence)
            if atom.status != 'undetermined' and not any(w['evidence_id'] == owner for w in witnesses):
                raise invalid('CRITERION_EVIDENCE', f'{atom.atom_id} 的确定判断须定位本条款所属执行的观测')
            atoms[atom.atom_id] = {'status': atom.status, 'observations': witnesses}
            paths.extend(atom.observation_paths)
        values = bind_paths(key, owner, refs, paths, evidence)
        witnessed = {entry['evidence_id'] for entry in values}
        if claim.status != 'undetermined' and owner not in witnessed:
            raise invalid('CRITERION_EVIDENCE', f'{key} 的确定判断须定位本条款所属执行的观测')
        if claim.status != 'undetermined' and set(refs) != witnessed:
            raise invalid('CRITERION_EVIDENCE', f'{key} 的证据引用须有对应的观测指针')
        results[key] = {'status': claim.status, 'evidence_refs': refs, 'observations': values}
        if atoms:
            results[key]['atoms'] = atoms
    return results


def audit_criteria(facts, assessments, independent_assessments, stop_refs):
    """Bind two clause-by-clause readings to the source. Unresolved readings cannot authorize a stop."""
    catalog = criterion_catalog(facts)
    evidence = {item['id']: item for item in facts['evidence'] if item.get('quality') == 'verified'}
    author = bind_assessments(catalog, evidence, assessments)
    independent = bind_assessments(catalog, evidence, independent_assessments)
    if len(set(stop_refs)) != len(stop_refs) or not set(stop_refs).issubset(author):
        raise invalid('CRITERION_STOP_INVALID', '停止依据必须逐条引用已登记的判据编号')
    receipt = []
    for row in catalog:
        key = row['criterion_id']
        first, second = author[key], independent[key]
        consensus = first['status'] == second['status']
        status = first['status'] if consensus else 'undetermined'
        if row.get('logic'):
            computed, status = bind_logic(row['logic'], first['atoms'], second['atoms'])
            row = {**row, 'logic': computed}
        if key in stop_refs and not consensus and status == 'undetermined':
            raise invalid('CRITERION_DISAGREEMENT', f'两次独立读取对停止所依赖的 {key} 判断不一致')
        if key in stop_refs and status != 'met':
            raise invalid('CRITERION_STOP_INVALID', f'停止所依赖的 {key} 未经一致核对为已满足')
        receipt.append({**row, 'evidence_refs': first['evidence_refs'], 'observations': first['observations'],
                        'status': status, 'author_status': first['status'],
                        'independent_status': second['status'], 'independent_evidence_refs': second['evidence_refs'],
                        'independent_observations': second['observations']})
    return {'criteria': receipt, 'stop_refs': list(stop_refs)}


def render_criterion_stop(receipt, discretionary_reason=None):
    rows = {r['criterion_id']: r for r in receipt['criteria']}
    parts = []
    if discretionary_reason:
        parts.append(discretionary_reason.strip())
    for key in receipt['stop_refs']:
        row = rows[key]
        scope = f"第 {row['iteration']} 轮" if row['iteration'] is not None else '本次执行'
        kind = '成功' if row['kind'] == 'success' else '失败'
        parts.append(f"{scope}{kind}判据 {row['index']}（已满足）\n「{row['text']}」")
    return '\n\n'.join(parts)
