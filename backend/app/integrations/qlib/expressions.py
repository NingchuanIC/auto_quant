"""Validate the supported Qlib 0.9.7 expression grammar before execution."""
import ast
import math
import operator
import re

from app.integrations.qlib.feature_catalog import available_fields


class UnsafeExpression(ValueError):
    pass


class InvalidNumericExpression(UnsafeExpression):
    pass


def scalar_power(base, exponent):
    if type(base) is int and type(exponent) is int and exponent >= 0:
        if abs(base) > 1 and (abs(base).bit_length() - 1) * exponent > 1024:
            raise OverflowError('constant power exceeds a finite float')
        return base ** exponent
    return math.pow(base, exponent)


_ARITHMETIC = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
    ast.Div: operator.truediv, ast.Pow: scalar_power,
    'Add': operator.add, 'Sub': operator.sub, 'Mul': operator.mul,
    'Div': operator.truediv, 'Power': scalar_power, 'Log': math.log, 'Abs': abs,
}


def validate_arithmetic(node):
    """Check scalar arithmetic without evaluating Qlib expressions or market data."""
    values = {}

    def scalar(part):
        if isinstance(part, ast.Constant) and type(part.value) in (int, float):
            return part.value
        if isinstance(part, ast.UnaryOp) and isinstance(part.op, (ast.USub, ast.UAdd)):
            value = values.get(part.operand)
            return -value if value is not None and isinstance(part.op, ast.USub) else value
        if isinstance(part, ast.BinOp):
            op, args = type(part.op), (part.left, part.right)
        elif isinstance(part, ast.Call):
            op, args = part.func.id, part.args
        else:
            return None
        operands = [values.get(arg) for arg in args]
        if op in (ast.Div, 'Div', 'PositiveDiv') and operands[1] == 0:
            raise InvalidNumericExpression('因子表达式的常量分母为零')
        if op not in _ARITHMETIC or any(value is None for value in operands):
            return None
        try:
            result = _ARITHMETIC[op](*operands)
        except (ValueError, ArithmeticError):
            raise InvalidNumericExpression('因子表达式包含无效的常量运算') from None
        try:
            if not math.isfinite(result):
                raise InvalidNumericExpression('因子表达式包含非有限常量结果')
        except OverflowError:
            raise InvalidNumericExpression('因子表达式包含非有限常量结果') from None
        return result

    for part in reversed(list(ast.walk(node))):
        values[part] = scalar(part)


UNARY = frozenset({'Abs', 'Sign', 'Log', 'Not', 'IsFinite', 'FiniteOrZero', 'Float64'})
PAIR = frozenset({'Power', 'Add', 'Sub', 'Mul', 'Div', 'Greater', 'Less',
                  'Gt', 'Ge', 'Lt', 'Le', 'Eq', 'Ne', 'And', 'Or', 'PositiveDiv'})
ROLLING = frozenset({'Ref', 'Mean', 'Sum', 'Std', 'Var', 'Skew', 'Kurt',
                     'Max', 'IdxMax', 'Min', 'IdxMin', 'Med', 'Mad', 'Rank',
                     'Count', 'Delta', 'Slope', 'Rsquare', 'Resi', 'WMA', 'EMA', 'FullMean', 'FullStd', 'FullSum'})
PAIR_ROLLING = frozenset({'Corr', 'Cov'})
SPECIAL = frozenset({'If', 'Quantile', 'Rolling', 'ChangeInstrument', 'Mask'})
SUPPORTED_OPERATORS = UNARY | PAIR | ROLLING | PAIR_ROLLING | SPECIAL
GUARDED_OPERATORS = frozenset({'IsFinite', 'FiniteOrZero', 'Float64', 'PositiveDiv', 'FullMean', 'FullStd', 'FullSum'})
WINDOW_SIGNATURES = (
    'Rank(X,N) 表示单标的滚动排名。Resi(X,N) 表示该序列对窗口时间索引的线性趋势残差，不接受额外解释变量。'
    'Slope(X,N) 计算时间趋势斜率，Corr(X,Y,N) 和 Cov(X,Y,N) 分别计算两条序列的滚动相关和协方差。'
    '跨标的中性化、正交化及以其他因子解释收益使用相应专业诊断契约。'
)
_ROLLING_METHODS = frozenset({'mean', 'sum', 'std', 'var', 'skew', 'kurt', 'max', 'min', 'median', 'count'})
_FIELD_PATTERN = re.compile(r'\$[A-Za-z_][A-Za-z0-9_]*')
_INSTRUMENT_PATTERN = re.compile(r'[A-Za-z0-9_^.\-]{1,32}\Z')


def validate_expression(expression: str, asset_type: str = 'stock') -> str:
    """Allow only registered fields, bounded past windows and recognized operators.

    Qlib evaluates expressions internally, so reject Python syntax and strings
    except the literal operator parameters checked below.
    """
    supported = available_fields(asset_type)
    if not expression or len(expression) > 4000:
        raise UnsafeExpression('因子表达式为空或过长')
    fields = _FIELD_PATTERN.findall(expression)
    if not fields:
        raise UnsafeExpression('因子表达式须使用已注册的数据字段')
    if missing := sorted({field.lower() for field in fields} - supported):
        raise UnsafeExpression('当前市场不支持字段 ' + '、'.join(missing))
    replaced = _FIELD_PATTERN.sub(lambda m: 'FIELD_' + m.group(0)[1:].lower(), expression)
    try:
        tree = ast.parse(replaced, mode='eval')
    except (SyntaxError, ValueError, RecursionError):
        raise UnsafeExpression('因子表达式语法无效') from None

    def numeric(node):
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            value = numeric(node.operand)
            return -value if isinstance(node.op, ast.USub) else value
        if not isinstance(node, ast.Constant) or type(node.value) not in (int, float):
            raise UnsafeExpression('参数必须为数值常量')
        if abs(node.value) > 10000 or not math.isfinite(node.value):
            raise UnsafeExpression('因子表达式包含不支持的常数')
        return node.value

    def window(node, name):
        n = numeric(node)
        if name == 'EMA' and isinstance(n, float) and 0 < n < 1:
            return
        if type(n) is not int or not 1 <= n <= 1000:
            raise UnsafeExpression('时间窗口必须为 1 到 1000 的正整数，不允许引用未来数据')

    def literal(node, permitted=None, pattern=None):
        if not isinstance(node, ast.Constant) or not isinstance(node.value, str):
            raise UnsafeExpression('参数必须为受限字符串常量')
        value = node.value
        if (permitted is not None and value not in permitted) or (pattern is not None and not pattern.fullmatch(value)):
            raise UnsafeExpression('字符串参数不受支持')

    def visit(node):
        if isinstance(node, ast.Name):
            if not node.id.startswith('FIELD_') or '$' + node.id[6:] not in supported:
                raise UnsafeExpression('因子表达式包含不支持的名称')
        elif isinstance(node, ast.Constant):
            numeric(node)
        elif isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
            visit(node.operand)
        elif isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Pow, ast.BitAnd, ast.BitOr)):
            # Constant-only exponent trees are evaluated by Python before Qlib;
            # disallow nested computations that could allocate huge integers.
            if isinstance(node.op, ast.Pow) and not any(
                isinstance(child, ast.Name) and child.id.startswith('FIELD_')
                for child in ast.walk(node)
            ):
                numeric(node.left)
                numeric(node.right)
            visit(node.left)
            visit(node.right)
        elif isinstance(node, ast.Compare) and len(node.ops) == 1 and isinstance(node.ops[0], (ast.Gt, ast.GtE, ast.Lt, ast.LtE, ast.Eq, ast.NotEq)):
            visit(node.left)
            visit(node.comparators[0])
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and not node.keywords:
            name, args = node.func.id, node.args
            if name == 'TResample':
                raise UnsafeExpression('TResample 与当前日频数据索引不兼容，暂不可用')
            if name not in SUPPORTED_OPERATORS:
                raise UnsafeExpression(f'当前 Qlib 日频表达式不支持函数 {name}')
            expected = 1 if name in UNARY else 2 if name in PAIR | ROLLING | {'ChangeInstrument', 'Mask'} else 3
            if len(args) != expected:
                hint = {
                    'Rank': '，滚动排名须写 Rank(表达式, 正整数窗口)',
                    'Resi': '，时间趋势残差须写 Resi(表达式, 正整数窗口)，不接受额外解释变量',
                }.get(name, '')
                raise UnsafeExpression(f'函数 {name} 需要 {expected} 个参数{hint}')
            if name in GUARDED_OPERATORS and not any(
                isinstance(part, ast.Name) and part.id.startswith('FIELD_') for part in ast.walk(node)
            ):
                raise UnsafeExpression(f'函数 {name} 需要至少一个使用行情字段的序列')
            if name in ROLLING:
                visit(args[0]); window(args[1], name)
            elif name in PAIR_ROLLING:
                visit(args[0]); visit(args[1]); window(args[2], name)
            elif name == 'Quantile':
                visit(args[0]); window(args[1], name)
                if not 0 <= numeric(args[2]) <= 1:
                    raise UnsafeExpression('分位数必须介于 0 和 1 之间')
            elif name == 'Rolling':
                visit(args[0]); window(args[1], name); literal(args[2], permitted=_ROLLING_METHODS)
            elif name == 'ChangeInstrument':
                literal(args[0], pattern=_INSTRUMENT_PATTERN); visit(args[1])
            elif name == 'Mask':
                visit(args[0]); literal(args[1], pattern=_INSTRUMENT_PATTERN)
            else:
                for arg in args:
                    visit(arg)
        else:
            raise UnsafeExpression('因子表达式包含不允许的语法')

    try:
        visit(tree.body)
        validate_arithmetic(tree.body)
    except RecursionError:
        raise UnsafeExpression('因子表达式嵌套过深') from None
    return expression


class QlibUnaryOperators(ast.NodeTransformer):
    def visit_UnaryOp(self, node):
        self.generic_visit(node)
        if isinstance(node.operand, ast.Constant):
            return node
        if isinstance(node.op, ast.USub):
            return ast.Call(func=ast.Name(id='Mul', ctx=ast.Load()), args=[ast.Constant(-1), node.operand], keywords=[])
        return node.operand


def compile_expression(expression: str, asset_type: str = 'stock') -> str:
    """Lower unary signs on Qlib expression objects to supported operations."""
    expression = validate_expression(expression, asset_type)
    fields = _FIELD_PATTERN.sub(lambda m: 'FIELD_' + m.group()[1:].lower(), expression)
    tree = ast.parse(fields, mode='eval')
    if not any(isinstance(node, ast.UnaryOp) and not isinstance(node.operand, ast.Constant) for node in ast.walk(tree)):
        return expression
    lowered = ast.unparse(QlibUnaryOperators().visit(tree))
    return re.sub(r'\bFIELD_([A-Za-z_][A-Za-z0-9_]*)\b', r'$\1', lowered)


def expression_key(expression: str):
    """Compare registered expression syntax, including Qlib arithmetic aliases."""
    aliases = {ast.Add: 'Add', ast.Sub: 'Sub', ast.Mult: 'Mul', ast.Div: 'Div', ast.Pow: 'Power'}

    class ArithmeticAliases(ast.NodeTransformer):
        def visit_BinOp(self, node):
            self.generic_visit(node)
            if name := aliases.get(type(node.op)):
                return ast.Call(func=ast.Name(id=name, ctx=ast.Load()), args=[node.left, node.right], keywords=[])
            return node

    fields = _FIELD_PATTERN.sub(lambda m: 'FIELD_' + m.group()[1:].lower(), expression.strip())
    return ast.dump(ArithmeticAliases().visit(ast.parse(fields, mode='eval')), include_attributes=False)
