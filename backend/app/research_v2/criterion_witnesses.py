"""Let a reader select exact observed fields after an invalid free-form evidence reference."""
from typing import Literal

from pydantic import Field, StrictInt, ValidationError

from app.contracts.base import Contract
from .contracts import ResearchError
from .criterion_logic import AtomReading
from .criterion_review import ClauseReading, ClauseReadings
from .criterion_validation import bind_assessments


class AtomSelection(Contract):
    atom_id: str
    status: Literal['met', 'not_met', 'undetermined']
    witness_ids: list[StrictInt] = Field(max_length=30)


class ClauseSelection(Contract):
    criterion_id: str
    status: Literal['met', 'not_met', 'undetermined']
    stop_scope: Literal['none', 'line', 'study']
    witness_ids: list[StrictInt] = Field(max_length=30)
    atoms: list[AtomSelection] = Field(default_factory=list)


class WitnessSelections(Contract):
    readings: list[ClauseSelection]


class IndexedAtomSelection(AtomSelection):
    witness_ids: list[StrictInt]


class IndexedClauseSelection(ClauseSelection):
    witness_ids: list[StrictInt]
    atoms: list[IndexedAtomSelection] = Field(default_factory=list)


class IndexedWitnessSelections(WitnessSelections):
    """The provider may repeat or select any ID in its actual observation index."""
    readings: list[IndexedClauseSelection]


class PacketWitnessSelections(IndexedWitnessSelections):
    """Every distinct, existing index entry can be bound to the approved clause."""


class BoundAtom(AtomReading):
    observation_paths: list[str]


class BoundClause(ClauseReading):
    evidence_refs: list[str]
    observation_paths: list[str]
    atoms: list[BoundAtom] = Field(default_factory=list)


class BoundBatch(ClauseReadings):
    readings: list[BoundClause]


def indexed_wire_schema(schema_sha256):
    from .conclusion_review import digest

    for schema in (PacketWitnessSelections, IndexedWitnessSelections, WitnessSelections):
        if digest(schema.model_json_schema()) == schema_sha256:
            return schema
    return None


def indexed_witnesses(evidence):
    rows = []

    def visit(ref, path, value):
        if path:
            # Container contents are already in the frozen observations supplied to the reader.
            rows.append({'id': len(rows) + 1, 'evidence_id': ref, 'path': path,
                         'value': {'entries': len(value)} if isinstance(value, (dict, list)) else value})
        if isinstance(value, dict):
            children = sorted(value.items())
        elif isinstance(value, list) and len(value) <= 32:
            children = enumerate(value)
        else:
            return
        for name, child in children:
            token = str(name).replace('~', '~0').replace('/', '~1')
            visit(ref, path + '/' + token, child)

    for ref, record in sorted(evidence.items()):
        visit(ref, '', record.get('observations') or {})
    return rows


def cited_readings(selected, index, owner):
    # Only references resolved from this finite, frozen packet use the expanded domain.
    expanded = isinstance(selected, PacketWitnessSelections)
    atom_model, clause_model = (BoundAtom, BoundClause) if expanded else (AtomReading, ClauseReading)
    reads = []
    for selection in selected.readings:
        refs = []

        def pointers(ids):
            result = []
            for number in dict.fromkeys(ids):
                if not 1 <= number <= len(index):
                    raise ResearchError('CRITERION_EVIDENCE', f'观测编号 {number} 不在本次清单中')
                row = index[number - 1]
                ref, path = row['evidence_id'], row['path']
                if ref not in refs:
                    refs.append(ref)
                result.append(path if ref == owner else f'{ref}#{path}')
            return result

        paths = pointers(selection.witness_ids)
        try:
            atoms = [atom_model(atom_id=a.atom_id, status=a.status, observation_paths=pointers(a.witness_ids))
                     for a in selection.atoms]
            reads.append(clause_model(criterion_id=selection.criterion_id, status=selection.status,
                                      stop_scope=selection.stop_scope, evidence_refs=refs, atoms=atoms,
                                      observation_paths=paths))
        except ValidationError as exc:
            field = exc.errors(include_input=False)[0]
            raise ResearchError('CRITERION_EVIDENCE',
                                f"{selection.criterion_id} 的 {'/'.join(map(str, field['loc']))} "
                                f"不满足见证约束：{field['msg']}") from exc
    return (BoundBatch if expanded else ClauseReadings)(readings=reads)


def verified_subset(submitted, index, rows, evidence):
    """After exhausted reference repairs, retain proved clauses and explicitly abstain on the others."""
    expanded = isinstance(submitted, PacketWitnessSelections)
    atom_model, clause_model = (BoundAtom, BoundClause) if expanded else (AtomReading, ClauseReading)
    verified = []
    issues = {}
    for row in rows:
        key, owner = row['criterion_id'], row['evidence_id']
        matching = [r for r in submitted.readings if r.criterion_id == key]
        try:
            if len(matching) != 1:
                raise ResearchError('CRITERION_COVERAGE', '缺少唯一的逐条判断')
            item = (cited_readings(type(submitted)(readings=matching), index, owner).readings[0]
                    if isinstance(submitted, WitnessSelections) else matching[0])
            bind_assessments([row], evidence, [item])
        except ResearchError as err:
            issues[key] = {'code': err.code, 'message': str(err)}
            atoms = [atom_model(atom_id=a['atom_id'], status='undetermined', observation_paths=[])
                     for a in row.get('logic', {}).get('atoms', [])]
            item = clause_model(criterion_id=key, status='undetermined', stop_scope='none', atoms=atoms,
                                evidence_refs=[], observation_paths=[])
            item._verification_issue = issues[key]
        verified.append(item)
    return (BoundBatch if expanded else ClauseReadings)(readings=verified), issues
