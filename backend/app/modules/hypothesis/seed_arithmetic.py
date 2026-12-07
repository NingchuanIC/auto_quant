"""Check explicitly frozen numeric requirements on an original implementation."""

import ast
import re

from app.integrations.qlib.expressions import UnsafeExpression

FIELD = re.compile(r'\$([A-Za-z_][A-Za-z0-9_]*)')
FIELD_NAME = re.compile(r'\bFIELD_([A-Za-z_][A-Za-z0-9_]*)\b')


def constraints(original):
    return (
        bool(re.search(r'滚动窗口[^。；;\n]{0,24}(?:要求|必须)完整', original)),
        '分母须为正' in original,
        bool(re.search(r'结果非有限[^。；;\n]{0,15}(?:输出|返回)\s*0', original)),
    )


def parts(node):
    if isinstance(node, ast.Call):
        return node.func.id, node.args
    if isinstance(node, ast.BinOp):
        return type(node.op).__name__, (node.left, node.right)
    if isinstance(node, ast.Compare):
        return type(node.ops[0]).__name__, (node.left, *node.comparators)
    return '', ()


def equal(left, right):
    return ast.dump(left) == ast.dump(right)


def number(node):
    if isinstance(node, ast.Constant) and type(node.value) in (int, float):
        return node.value
    if isinstance(node, ast.UnaryOp) and isinstance(node.operand, ast.Constant):
        value = number(node.operand)
        if value is not None:
            return -value if isinstance(node.op, ast.USub) else value


def conjuncts(node):
    operator, args = parts(node)
    if operator in ('And', 'BitAnd'):
        for arg in args:
            yield from conjuncts(arg)
    else:
        yield operator, args


def compile_seed_arithmetic(expression, original):
    """Apply the request's explicit execution semantics to a validated formula."""
    full_windows, positive_division, final_zero = constraints(original)
    if not (full_windows or positive_division or final_zero):
        return expression

    def guarded_call(name, args):
        return ast.Call(func=ast.Name(id=name, ctx=ast.Load()), args=list(args), keywords=[])

    class ApplyConstraints(ast.NodeTransformer):
        def visit_Name(self, node):
            if (full_windows or positive_division) and node.id.startswith('FIELD_'):
                return guarded_call('Float64', (node,))
            return node

        def visit_Call(self, node):
            name = node.func.id
            if name == 'Float64' and isinstance(node.args[0], ast.Name):
                return node
            self.generic_visit(node)
            if full_windows and name in ('Mean', 'Std', 'Sum'):
                if name != 'Sum' or parts(node.args[0])[0] != 'IsFinite':
                    return guarded_call('Full' + name, node.args)
            if positive_division and name == 'Div' and depends_on_field(node.args[1]):
                return guarded_call('PositiveDiv', node.args)
            return node

        def visit_BinOp(self, node):
            self.generic_visit(node)
            if positive_division and isinstance(node.op, ast.Div) and depends_on_field(node.right):
                return guarded_call('PositiveDiv', (node.left, node.right))
            return node

    tree = ast.parse(FIELD.sub(r'FIELD_\1', expression), mode='eval')
    output = ApplyConstraints().visit(tree.body)
    if final_zero and parts(output)[0] != 'FiniteOrZero':
        output = guarded_call('FiniteOrZero', (output,))
    return FIELD_NAME.sub(r'$\1', ast.unparse(output))


def depends_on_field(node):
    return any(isinstance(part, ast.Name) and part.id.startswith('FIELD_') for part in ast.walk(node))


def check_seed_arithmetic(expression, original):
    offsets_forbidden = bool(re.search(r'(?:无|不使用|不添加|不引入|禁止)[^。；;\n]{0,60}(?:平滑|常数)', original))
    full_windows, positive_division, final_zero = constraints(original)
    source = FIELD.sub(r'FIELD_\1', expression)
    tree = ast.parse(source, mode='eval')
    permitted_offsets = {float(item) for item in re.findall(r'(?<!\w)\d+(?:\.\d+)?[eE][+-]?\d+', original)}
    if final_zero:
        operator, args = parts(tree.body)
        explicit_guard = False
        if operator == 'If':
            condition, candidate, fallback = args
            explicit_guard = number(fallback) == 0 and any(
                guard == 'IsFinite' and equal(values[0], candidate) for guard, values in conjuncts(condition)
            )
        if operator != 'FiniteOrZero' and not explicit_guard:
            raise UnsafeExpression('原任务要求无效最终结果输出0。请使用 FiniteOrZero 包裹整个结果，保留中间缺失。')

    def check(node, conditions=()):
        operator, args = parts(node)
        if offsets_forbidden and operator in ('Add', 'Sub'):
            for arg in args:
                value = number(arg)
                if value is not None and 0 < abs(value) <= 1e-6 and abs(value) not in permitted_offsets:
                    raise UnsafeExpression('原任务禁止额外常数。使用 PositiveDiv 处理动态分母和缺失，请移除平滑常数。')
        if positive_division and operator == 'Div':
            denominator = args[1]
            if (value := number(denominator)) is not None and value <= 0:
                raise UnsafeExpression('原任务不允许非正分母。')
            if depends_on_field(denominator) and not any(
                op == 'Gt' and len(pair) == 2 and equal(pair[0], denominator)
                and isinstance(pair[1], ast.Constant) and pair[1].value == 0 for op, pair in conditions
            ):
                raise UnsafeExpression('原任务要求每个动态分母严格为正。请使用 PositiveDiv(X,Y) 或显式验证同一分母。')
        coverage_count = operator == 'Sum' and parts(args[0])[0] == 'IsFinite'
        if full_windows and operator in ('Mean', 'Std', 'Sum') and not coverage_count:
            series, window = args
            guarded = False
            for op, operands in conditions:
                if op != 'Eq' or len(operands) != 2:
                    continue
                count, threshold = operands
                if equal(count, window):
                    count, threshold = threshold, count
                name, counted = parts(count)
                if name == 'Sum' and counted:
                    indicator, lookback = counted
                    flag, underlying = parts(indicator)
                    if flag == 'IsFinite':
                        name, counted = 'Count', (underlying[0], lookback)
                if (name == 'Count' and equal(threshold, window)
                        and equal(counted[0], series) and equal(counted[1], window)):
                    guarded = True
                    break
            if not guarded:
                raise UnsafeExpression(f'原任务要求完整滚动窗口。请使用 Full{operator}(X,N) 或显式检查同一序列和窗口的样本数。')
        if operator == 'If':
            condition, yes, no = args
            check(condition, conditions)
            check(yes, (*conditions, *conjuncts(condition)))
            check(no, conditions)
        else:
            for child in ast.iter_child_nodes(node):
                check(child, conditions)

    check(tree.body)
