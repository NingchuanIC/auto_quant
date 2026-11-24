"""Compile a limited, explicit conditional into verbatim atoms and three-valued logic."""
import operator
import re
from decimal import Decimal
from math import isfinite
from typing import Literal

from pydantic import Field

from app.contracts.base import Contract


class AtomReading(Contract):
    atom_id: str
    status: Literal['met', 'not_met', 'undetermined']
    observation_paths: list[str] = Field(max_length=30, description=(
        'Observed paths for this exact atom. For a scalar threshold identify its measured quantity.'))


_RELATIONS = {
    'lt': ('小于', '少于', '低于', '不足', '<', 'less than', 'below'),
    'le': ('不超过', '小于等于', '少于等于', '至多', '<=', '≤', 'at most', 'less than or equal to'),
    'gt': ('超过', '大于', '多于', '高于', '>', 'greater than', 'above', 'exceeds'),
    'ge': ('不少于', '不低于', '大于等于', '至少', '>=', '≥', 'at least', 'greater than or equal to'),
    'eq': ('等于', '==', '=', 'equals'),
}
_OP = {token: op for op, tokens in _RELATIONS.items() for token in tokens}
_NUMBER = re.compile(r'^(.+?)\s*(' + '|'.join(map(re.escape, sorted(_OP, key=len, reverse=True))) +
                     r')\s*(-?(?:\d+(?:\.\d+)?|\.\d+))\s*([a-zA-Z%µμ\u4e00-\u9fff]*)$', re.I)
_COMPARE = {'lt': operator.lt, 'le': operator.le, 'gt': operator.gt, 'ge': operator.ge, 'eq': operator.eq}
_UNITS = {'ms': ('ms', '毫秒', 'millisecond', 'milliseconds'), 's': ('s', '秒', 'second', 'seconds'),
          'min': ('min', '分钟', 'minute', 'minutes'), 'h': ('h', '小时', 'hour', 'hours'),
          '%': ('%', 'pct', 'percent', '百分比'), 'kg': ('kg', '千克'), 'g': ('g', '克'),
          'm': ('m', '米'), 'cm': ('cm', '厘米'), 'mm': ('mm', '毫米')}
_COUNT = re.compile(r'(?:数|次数|个数|点数|数量)$|\b(?:count|number of|counts)\b', re.I)
_CONNECTOR = re.compile(r'(?:或者|或是|或|并且|而且|且|\band\b|\bor\b)', re.I)
_PREDICATE = re.compile(
    r'.+(?:[<>≤≥=]|少于|低于|高于|超过|多于|不足|大于|小于|等于|含|非|不|未|为|已|发生|断开|失败|'
    r'缺少|就绪|有效|失效|通过|结束|完成|中断|启用|停用|异常|正常|\b(?:is|are|was|were|has|have|'
    r'exceeds?|above|below|less than|greater than|at least|at most|equals?|fails?|stops?)\b)', re.I)


def scalar_comparison(atom):
    match = _NUMBER.fullmatch(atom.strip())
    if not match:
        return None
    metric, comparator, threshold, declared_unit = match.groups()
    # Bounds with modifiers, chained comparisons or implicit unit conversions need interpretation.
    if re.search(r'[%％<>≤≥=（）()]|不$|未$|not\s*$', metric, re.I) or _NUMBER.fullmatch(metric):
        return None
    declared_unit = declared_unit.lower()
    unit = next((name for name, aliases in _UNITS.items() if declared_unit in aliases), None)
    if not declared_unit and _COUNT.search(metric.strip()):
        unit = 'count'
    if unit is None:
        return None
    decimal = Decimal(threshold)
    number = int(decimal) if decimal == decimal.to_integral_value() else float(decimal)
    if not isinstance(number, int) and (not isfinite(number) or Decimal(str(number)) != decimal):
        return None
    return {'op': _OP[comparator.lower()], 'threshold': number, 'unit': unit}


def compile_condition(source, criterion_id):
    # Only named condition/consequence boundaries are supported. A comma in prose is not a boundary.
    text = source.strip()
    conditional = re.fullmatch(r'(?:如果|若|如若|当)?(.+?)(?:[，,]\s*则|时[，,]\s*)(.+)', text)
    if not conditional:
        conditional = re.fullmatch(r'(?:如果|若|如若|当)(.+?)[，,]\s*(.+)', text)
    if not conditional:
        conditional = re.fullmatch(r'if\s+(.+?)(?:,\s*(?:then\s+)?|\s+then\s+)(.+)', text, re.I)
    if not conditional:
        return None
    premise, consequence = (part.strip() for part in conditional.groups())
    if re.search(r'若|如果|否则|除非|\b(?:if|else|unless)\b', consequence, re.I):
        return None
    if re.search(r'[()（）;；，,]|除非|不同时|并非|并不|不是|不满足|任一不|或许|或将|或多或少|尚且|况且|暂且|'
                 r'(?:\bunless|\bnot both|\bneither)\b', premise, re.I):
        return None
    links = list(_CONNECTOR.finditer(premise))
    if not links:
        return None
    operators = {'or' if m.group().lower() in ('或', '或者', '或是', 'or') else 'and' for m in links}
    if len(operators) != 1:
        return None
    boundaries = [0, *(m.end() for m in links)]
    ends = [*(m.start() for m in links), len(premise)]
    parts = [premise[a:b].strip() for a, b in zip(boundaries, ends, strict=True)]
    # An omitted subject or an enumerated alternative need not be an independently testable predicate.
    if any(not _PREDICATE.search(part) or re.search(
        r'(^[<>≤≥=]|^(?:不|未)?(?:含|为|是|属于)|^(?:above|below|less than|greater than)\b|\d\s*、)', part, re.I
    ) for part in parts):
        return None
    atoms = []
    for n, part in enumerate(parts, 1):
        atom = {'atom_id': f'{criterion_id}.{n}', 'text': part}
        predicate = scalar_comparison(part)
        if predicate:
            atom['comparison'] = predicate
        atoms.append(atom)
    return {'operator': operators.pop(), 'premise': premise, 'consequence': consequence, 'atoms': atoms}


def combine(operator_name, statuses):
    if operator_name == 'and':
        decisive, unanimous = 'not_met', 'met'
    else:
        decisive, unanimous = 'met', 'not_met'
    if decisive in statuses:
        return decisive
    return unanimous if all(x == unanimous for x in statuses) else 'undetermined'


def unit_matches(path, unit):
    leaf = re.sub(r'([a-z])([A-Z])', r'\1_\2', path.rsplit('/', 1)[-1]).lower()
    ending = re.split(r'[^\w%]+|_', leaf)[-1]
    matched_units = [(len(alias), name) for name, aliases in _UNITS.items() for alias in aliases
                     if ending == alias or (not alias.isascii() and leaf.endswith(alias))]
    if unit == 'count':
        count_units = {'n', 'count', 'counts', 'total', 'items', 'points', 'samples', 'rows', 'days',
                       'observations', 'events', 'records', 'batches', 'trials'}
        return not matched_units and (ending in count_units or bool(_COUNT.search(leaf)))
    return bool(matched_units) and max(matched_units)[1] == unit


def bind_logic(logic, first, second):
    atoms = []
    for atom in logic['atoms']:
        a, b = first[atom['atom_id']], second[atom['atom_id']]
        same = a['status'] == b['status']
        result = a['status'] if same else 'undetermined'
        method = 'paired_reading' if same and result != 'undetermined' else 'unresolved'
        left, right = a['observations'], b['observations']
        comparison = atom.get('comparison')
        if comparison:
            result, method = 'undetermined', 'unresolved'
        if comparison and len(left) == len(right) == 1 and left[0] == right[0]:
            value = left[0]['value']
            if (isinstance(value, (int, float)) and not isinstance(value, bool) and isfinite(value)
                    and unit_matches(left[0]['path'], comparison['unit'])):
                test = _COMPARE[comparison['op']]
                result = 'met' if test(Decimal(str(value)), Decimal(str(comparison['threshold']))) else 'not_met'
                method = 'numeric_threshold'
        atoms.append({**atom, 'status': result, 'assessor_status': a['status'], 'verifier_status': b['status'],
                      'method': method, 'observations': left, 'independent_observations': right})
    return {**logic, 'atoms': atoms}, combine(logic['operator'], [a['status'] for a in atoms])
