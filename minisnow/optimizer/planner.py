"""Query planning: predicate pushdown for partition pruning, and limit pushdown.

The planner never changes what a query means. It only decides how much data
the executor has to touch:

* Pushdown: simple conjuncts like `amount > 100` or `region IS NULL` are handed
  to storage so it can skip whole micro-partitions using zone maps. The full
  WHERE clause is still evaluated on every row that is read, so pushdown must
  only ever include predicates that are implied by the WHERE clause.
* Early limit: with no ORDER BY, GROUP BY or aggregate, the executor may stop
  reading after LIMIT rows have passed the filter.
"""

from dataclasses import dataclass, field

from minisnow.errors import CatalogError
from minisnow.sql import ast

_FLIPPED = {"=": "=", "!=": "!=", "<": ">", "<=": ">=", ">": "<", ">=": "<="}


@dataclass
class Plan:
    table: str
    items: list
    pushdown: list = field(default_factory=list)  # [(column, op, literal)]
    filter: object = None
    group_by: list = field(default_factory=list)
    is_aggregate: bool = False
    order_by: list = field(default_factory=list)
    limit: int = None
    early_limit: bool = False

    def explain(self) -> str:
        lines = [f"Scan {self.table}"]
        if self.pushdown:
            preds = ", ".join(f"{c} {op} {v!r}" for c, op, v in self.pushdown)
            lines.append(f"  prune: {preds}")
        if self.filter is not None:
            lines.append(f"Filter {ast.to_sql(self.filter)}")
        if self.is_aggregate:
            keys = ", ".join(ast.to_sql(g) for g in self.group_by) or "<all rows>"
            lines.append(f"Aggregate by {keys}")
        lines.append("Project " + ", ".join(
            "*" if isinstance(i.expr, ast.Star) else ast.to_sql(i.expr) for i in self.items))
        if self.order_by:
            lines.append("Sort " + ", ".join(
                ast.to_sql(o.expr) + (" DESC" if o.desc else "") for o in self.order_by))
        if self.limit is not None:
            lines.append(f"Limit {self.limit}" + (" (early)" if self.early_limit else ""))
        return "\n".join(lines)


def contains_aggregate(expr) -> bool:
    if isinstance(expr, ast.FuncCall):
        if expr.is_aggregate:
            return True
        return any(contains_aggregate(a) for a in expr.args)
    if isinstance(expr, ast.BinaryOp):
        return contains_aggregate(expr.left) or contains_aggregate(expr.right)
    if isinstance(expr, (ast.UnaryOp,)):
        return contains_aggregate(expr.operand)
    if isinstance(expr, ast.IsNull):
        return contains_aggregate(expr.operand)
    return False


def _conjuncts(expr) -> list:
    if isinstance(expr, ast.BinaryOp) and expr.op == "AND":
        return _conjuncts(expr.left) + _conjuncts(expr.right)
    return [expr]


def _simple_predicate(expr):
    """Return (column, op, literal) if expr is `column <op> literal`, else None."""
    if isinstance(expr, ast.IsNull) and isinstance(expr.operand, ast.Column):
        return (expr.operand.name, "IS NOT NULL" if expr.negated else "IS NULL", None)
    if not isinstance(expr, ast.BinaryOp) or expr.op not in _FLIPPED:
        return None
    left, right = expr.left, expr.right
    if isinstance(left, ast.Column) and isinstance(right, ast.Literal):
        return (left.name, expr.op, right.value)
    if isinstance(left, ast.Literal) and isinstance(right, ast.Column):
        return (right.name, _FLIPPED[expr.op], left.value)
    return None


def extract_pushdown(where) -> list:
    """Pick the WHERE conjuncts that storage can use to prune partitions.

    Only top-level AND conjuncts qualify. A disjunction (OR) cannot be pushed
    as a single predicate: pruning on one side of an OR would drop rows that
    match the other side.
    """
    if where is None:
        return []
    pushed = []
    for conjunct in _conjuncts(where):
        pred = _simple_predicate(conjunct)
        if pred is None:
            continue
        pushed.append(pred)
    return pushed


def plan_select(select: ast.Select, catalog) -> Plan:
    table = catalog.get(select.table)
    _check_columns(select, table)

    is_aggregate = bool(select.group_by) or any(
        contains_aggregate(item.expr) for item in select.items
    )
    if is_aggregate and any(isinstance(i.expr, ast.Star) for i in select.items):
        raise CatalogError("SELECT * cannot be combined with aggregates or GROUP BY")

    pushdown = extract_pushdown(select.where)
    early_limit = (
        select.limit is not None
        and not select.order_by
        and not is_aggregate
    )
    return Plan(
        table=select.table,
        items=select.items,
        pushdown=pushdown,
        filter=select.where,
        group_by=select.group_by,
        is_aggregate=is_aggregate,
        order_by=select.order_by,
        limit=select.limit,
        early_limit=early_limit,
    )


def _columns_in(expr, out: set) -> set:
    if isinstance(expr, ast.Column):
        out.add(expr.name)
    elif isinstance(expr, ast.BinaryOp):
        _columns_in(expr.left, out)
        _columns_in(expr.right, out)
    elif isinstance(expr, (ast.UnaryOp, ast.IsNull)):
        _columns_in(expr.operand, out)
    elif isinstance(expr, ast.FuncCall):
        for a in expr.args:
            _columns_in(a, out)
    return out


def _check_columns(select: ast.Select, table) -> None:
    referenced = set()
    for item in select.items:
        _columns_in(item.expr, referenced)
    if select.where is not None:
        _columns_in(select.where, referenced)
    for g in select.group_by:
        _columns_in(g, referenced)
    for name in referenced:
        table.column_type(name)  # raises CatalogError for unknown columns
