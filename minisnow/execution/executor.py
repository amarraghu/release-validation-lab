"""Physical execution of a Plan: scan -> filter -> aggregate -> project -> sort -> limit."""

from minisnow.errors import ExecutionError
from minisnow.execution.aggregates import Accumulator
from minisnow.execution.expressions import evaluate, is_true
from minisnow.sql import ast
from minisnow.storage import ScanStats


def _collect_aggregates(expr, out: list) -> list:
    if isinstance(expr, ast.FuncCall):
        if expr.is_aggregate:
            if expr not in out:
                out.append(expr)
            return out
        for a in expr.args:
            _collect_aggregates(a, out)
    elif isinstance(expr, ast.BinaryOp):
        _collect_aggregates(expr.left, out)
        _collect_aggregates(expr.right, out)
    elif isinstance(expr, (ast.UnaryOp, ast.IsNull)):
        _collect_aggregates(expr.operand, out)
    return out


def output_columns(plan, table) -> list:
    names = []
    for item in plan.items:
        if isinstance(item.expr, ast.Star):
            names.extend(table.column_names)
        elif item.alias:
            names.append(item.alias)
        elif isinstance(item.expr, ast.Column):
            names.append(item.expr.name)
        else:
            names.append(ast.to_sql(item.expr))
    return names


def _project(plan, row: dict, aggregates: dict = None) -> tuple:
    values = []
    for item in plan.items:
        if isinstance(item.expr, ast.Star):
            values.extend(row.values())
        else:
            values.append(evaluate(item.expr, row, aggregates))
    return tuple(values)


def _filtered_rows(plan, table, stats: ScanStats):
    for row in table.scan(plan.pushdown, stats):
        if plan.filter is None or is_true(evaluate(plan.filter, row)):
            yield row


def _aggregate(plan, rows) -> list:
    aggregate_calls = []
    for item in plan.items:
        _collect_aggregates(item.expr, aggregate_calls)
    group_keys = plan.group_by
    groups = {}
    order = []
    for row in rows:
        key = tuple(evaluate(g, row) for g in group_keys)
        if key not in groups:
            groups[key] = (row, [Accumulator(c.name, c.star) for c in aggregate_calls])
            order.append(key)
        _, accs = groups[key]
        for call, acc in zip(aggregate_calls, accs):
            acc.add(None if call.star else evaluate(call.args[0], row))
    if not group_keys and not groups:
        # An aggregate over zero rows still returns one row: COUNT(*) = 0, SUM = NULL.
        groups[()] = ({}, [Accumulator(c.name, c.star) for c in aggregate_calls])
        order.append(())
    group_exprs = set(group_keys)
    out = []
    for key in order:
        sample_row, accs = groups[key]
        values = {call: acc.result() for call, acc in zip(aggregate_calls, accs)}
        for item in plan.items:
            _check_grouped(item.expr, group_exprs)
        out.append(_project(plan, sample_row, values))
    return out


def _check_grouped(expr, group_exprs: set) -> None:
    """A bare column in an aggregate query must appear in GROUP BY."""
    if expr in group_exprs:
        return
    if isinstance(expr, ast.Column):
        raise ExecutionError(f"column {expr.name} must appear in GROUP BY or inside an aggregate")
    if isinstance(expr, ast.FuncCall):
        if expr.is_aggregate:
            return
        for a in expr.args:
            _check_grouped(a, group_exprs)
    elif isinstance(expr, ast.BinaryOp):
        _check_grouped(expr.left, group_exprs)
        _check_grouped(expr.right, group_exprs)
    elif isinstance(expr, (ast.UnaryOp, ast.IsNull)):
        _check_grouped(expr.operand, group_exprs)


def _sort_key_index(order_item, columns: list, items: list) -> int:
    expr = order_item.expr
    if isinstance(expr, ast.Literal) and isinstance(expr.value, int) and not isinstance(expr.value, bool):
        position = expr.value
        if not 1 <= position <= len(columns):
            raise ExecutionError(f"ORDER BY position {position} is out of range")
        return position - 1
    if isinstance(expr, ast.Column) and expr.name in columns:
        return columns.index(expr.name)
    for idx, item in enumerate(items):
        if item.expr == expr:
            return idx
    raise ExecutionError(f"ORDER BY {ast.to_sql(expr)} must refer to a selected column")


def _sort(rows: list, plan, columns: list) -> list:
    """Stable multi-key sort. NULLs sort last ascending and first descending."""
    keys = [(_sort_key_index(o, columns, plan.items), o.desc) for o in plan.order_by]
    for index, desc in reversed(keys):
        non_null = [r for r in rows if r[index] is not None]
        nulls = [r for r in rows if r[index] is None]
        try:
            non_null.sort(key=lambda r: r[index], reverse=desc)
        except TypeError:
            raise ExecutionError("ORDER BY column mixes incomparable types") from None
        rows = (nulls + non_null) if desc else (non_null + nulls)
    return rows


def execute_plan(plan, catalog):
    """Run a plan and return (columns, rows, stats)."""
    table = catalog.get(plan.table)
    stats = ScanStats()
    columns = output_columns(plan, table)
    rows = _filtered_rows(plan, table, stats)

    if plan.is_aggregate:
        result = _aggregate(plan, rows)
    elif plan.early_limit:
        result = []
        for row in rows:
            if len(result) >= plan.limit:
                break
            result.append(_project(plan, row))
    else:
        result = [_project(plan, row) for row in rows]

    if plan.order_by:
        result = _sort(result, plan, columns)
    if plan.limit is not None:
        result = result[: plan.limit]
    return columns, result, stats
