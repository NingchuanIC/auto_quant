"""Conservative allowlist for simple Qlib expressions from untrusted hypotheses."""
import ast
import re
from app.integrations.qlib.preparation import SUPPORTED
from app.integrations.qlib.feature_catalog import available_fields

class UnsafeExpression(ValueError): pass

def validate_expression(expression: str) -> str:
    supported = available_fields() or SUPPORTED
    if not expression or len(expression) > 1000: raise UnsafeExpression("因子表达式为空或过长")
    fields = re.findall(r"\$[A-Za-z_][A-Za-z0-9_]*", expression)
    if not fields or any(field.lower() not in supported for field in fields): raise UnsafeExpression("因子表达式含未支持的数据字段")
    replaced = re.sub(r"\$([A-Za-z_][A-Za-z0-9_]*)", lambda m: "FIELD_" + m.group(1).lower(), expression)
    try: tree = ast.parse(replaced, mode="eval")
    except SyntaxError: raise UnsafeExpression("因子表达式语法无效") from None
    ops = {"Ref", "Mean", "Std", "Sum", "Max", "Min", "Greater", "Less", "Abs", "Log", "Rank"}
    allowed = (ast.Expression, ast.BinOp, ast.UnaryOp, ast.Add, ast.Sub, ast.Mult, ast.Div, ast.USub, ast.UAdd, ast.Call, ast.Name, ast.Load, ast.Constant)
    for node in ast.walk(tree):
        if not isinstance(node, allowed): raise UnsafeExpression("因子表达式包含不允许的语法")
        if isinstance(node, ast.Constant) and (type(node.value) not in (int, float) or abs(node.value) > 10000): raise UnsafeExpression("因子表达式包含不支持的常数")
        if isinstance(node, ast.Name) and node.id not in ops and not (node.id.startswith("FIELD_") and "$" + node.id[6:] in supported): raise UnsafeExpression("因子表达式包含不支持的名称")
        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.func.id not in ops or node.keywords: raise UnsafeExpression("因子表达式包含不支持的函数")
            name = node.func.id
            count = 1 if name in ("Abs", "Log") else 2
            if len(node.args) != count: raise UnsafeExpression("因子表达式函数参数不正确")
            if name in ("Ref", "Mean", "Std", "Sum", "Max", "Min", "Rank"):
                window = node.args[1]
                if not isinstance(window, ast.Constant) or type(window.value) is not int or not 1 <= window.value <= 1000:
                    raise UnsafeExpression("时间窗口必须为 1 到 1000 的正整数，不允许引用未来数据")
    return expression
