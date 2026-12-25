"""Bounded decimal arithmetic for the local calculator processor."""

import ast
import operator
import re
from decimal import Context as DecimalContext
from decimal import Decimal, DecimalException, Underflow, localcontext

from .contracts import Context, RunError, Values

BINARY = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
}
INVALID = "Use decimal numbers, parentheses, +, -, *, / and integer powers ** from -12 to 12."


def evaluate(expression: str) -> str:
    expression = expression.strip()
    if len(expression) > 256 or not re.fullmatch(r"[0-9.()+*/ \t-]+", expression):
        raise RunError(INVALID)

    def visit(node: ast.expr) -> Decimal:
        if isinstance(node, ast.Constant) and type(node.value) in (float, int):
            # Parse the source digits directly to avoid binary float rounding.
            return Decimal(ast.get_source_segment(expression, node))
        if isinstance(node, ast.UnaryOp):
            value = visit(node.operand)
            if isinstance(node.op, ast.UAdd):
                return +value
            if isinstance(node.op, ast.USub):
                return -value
        if isinstance(node, ast.BinOp):
            left, right = visit(node.left), visit(node.right)
            operation = BINARY.get(type(node.op))
            if operation:
                return operation(left, right)
            if isinstance(node.op, ast.Pow) and right == int(right) and abs(right) <= 12:
                return left ** int(right)
        raise RunError(INVALID)

    try:
        tree = ast.parse(expression, mode="eval")
        if sum(1 for _ in ast.walk(tree)) > 96:
            raise RunError("Expression is too complex")
        with localcontext(DecimalContext(prec=28, Emax=256, Emin=-256)) as context:
            context.traps[Underflow] = True
            result = visit(tree.body)
            if not result.is_finite():
                raise RunError("Expected a finite result")
            return format(result.normalize(), "f") if result else "0"
    except (DecimalException, SyntaxError, ValueError, RecursionError) as exc:
        raise RunError("Invalid or out-of-range calculation. " + INVALID) from exc


async def calculate(ctx: Context, data: Values, settings: Values) -> Values:
    return {"text": evaluate(data["text"])}
