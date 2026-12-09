"""Expression evaluation with SQL three-valued logic.

In SQL a comparison involving NULL is neither true nor false but UNKNOWN
(represented here as None). WHERE keeps a row only if its condition is TRUE.
"""

from minisnow.errors import ExecutionError
from minisnow.functions import call_function
from minisnow.sql import ast


def is_true(value) -> bool:
    return value is True


def _compare(op, left, right):
    if left is None or right is None:
        return None
    try:
        if op == "=":
            return left == right
        if op == "!=":
            return left != right
        if op == "<":
            return left < right
        if op == "<=":
            return left <= right
        if op == ">":
            return left > right
        if op == ">=":
            return left >= right
    except TypeError:
        raise ExecutionError(f"cannot compare {left!r} and {right!r}") from None
    raise ExecutionError(f"unknown comparison {op}")


def _arith(op, left, right):
    if left is None or right is None:
        return None
    if isinstance(left, bool) or isinstance(right, bool):
        raise ExecutionError("arithmetic on BOOL is not allowed")
    try:
        if op == "+":
            return left + right
        if op == "-":
            return left - right
        if op == "*":
            return left * right
        if op == "/":
            if right == 0:
                raise ExecutionError("division by zero")
            return left / right
    except TypeError:
        raise ExecutionError(f"cannot apply {op} to {left!r} and {right!r}") from None
    raise ExecutionError(f"unknown operator {op}")


def evaluate(expr, row: dict, aggregates: dict = None):
    """Evaluate expr against a row (column name -> value).

    aggregates maps aggregate FuncCall nodes to their already-computed values,
    so a projection like SUM(x) / COUNT(*) can be evaluated per group.
    """
    if isinstance(expr, ast.Literal):
        return expr.value
    if isinstance(expr, ast.Column):
        try:
            return row[expr.name]
        except KeyError:
            raise ExecutionError(f"unknown column {expr.name}") from None
    if isinstance(expr, ast.FuncCall):
        if expr.is_aggregate:
            if aggregates is None or expr not in aggregates:
                raise ExecutionError(f"aggregate {expr.name} used outside an aggregate query")
            return aggregates[expr]
        args = [evaluate(a, row, aggregates) for a in expr.args]
        return call_function(expr.name, args)
    if isinstance(expr, ast.IsNull):
        value = evaluate(expr.operand, row, aggregates)
        return (value is not None) if expr.negated else (value is None)
    if isinstance(expr, ast.UnaryOp):
        value = evaluate(expr.operand, row, aggregates)
        if expr.op == "NOT":
            return None if value is None else (not value)
        if expr.op == "-":
            return None if value is None else -value
        raise ExecutionError(f"unknown unary operator {expr.op}")
    if isinstance(expr, ast.BinaryOp):
        if expr.op == "AND":
            left = evaluate(expr.left, row, aggregates)
            if left is False:
                return False
            right = evaluate(expr.right, row, aggregates)
            if right is False:
                return False
            if left is None or right is None:
                return None
            return True
        if expr.op == "OR":
            left = evaluate(expr.left, row, aggregates)
            if left is True:
                return True
            right = evaluate(expr.right, row, aggregates)
            if right is True:
                return True
            if left is None or right is None:
                return None
            return False
        left = evaluate(expr.left, row, aggregates)
        right = evaluate(expr.right, row, aggregates)
        if expr.op in ("=", "!=", "<", "<=", ">", ">="):
            return _compare(expr.op, left, right)
        return _arith(expr.op, left, right)
    raise ExecutionError(f"cannot evaluate {expr!r}")
