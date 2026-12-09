"""Abstract syntax tree for minisnow SQL."""

from dataclasses import dataclass, field

AGGREGATES = {"COUNT", "SUM", "AVG", "MIN", "MAX"}


@dataclass(frozen=True)
class Literal:
    value: object


@dataclass(frozen=True)
class Column:
    name: str


@dataclass(frozen=True)
class Star:
    pass


@dataclass(frozen=True)
class BinaryOp:
    op: str  # AND, OR, =, !=, <, <=, >, >=, +, -, *, /
    left: object
    right: object


@dataclass(frozen=True)
class UnaryOp:
    op: str  # NOT, -
    operand: object


@dataclass(frozen=True)
class IsNull:
    operand: object
    negated: bool = False


@dataclass(frozen=True)
class FuncCall:
    name: str
    args: tuple = ()
    star: bool = False  # COUNT(*)

    @property
    def is_aggregate(self) -> bool:
        return self.name in AGGREGATES


@dataclass(frozen=True)
class SelectItem:
    expr: object
    alias: str = None


@dataclass(frozen=True)
class OrderItem:
    expr: object
    desc: bool = False


@dataclass
class Select:
    items: list
    table: str
    where: object = None
    group_by: list = field(default_factory=list)
    order_by: list = field(default_factory=list)
    limit: int = None


@dataclass
class CreateTable:
    name: str
    columns: list  # [(name, type_name)]


@dataclass
class Insert:
    table: str
    columns: list  # may be empty: means all columns in table order
    rows: list  # list of lists of expressions


def to_sql(expr) -> str:
    """Render an expression back to SQL text; used for default column names."""
    if isinstance(expr, Literal):
        if expr.value is None:
            return "NULL"
        if isinstance(expr.value, bool):
            return "TRUE" if expr.value else "FALSE"
        if isinstance(expr.value, str):
            return "'" + expr.value.replace("'", "''") + "'"
        return str(expr.value)
    if isinstance(expr, Column):
        return expr.name
    if isinstance(expr, Star):
        return "*"
    if isinstance(expr, BinaryOp):
        return f"{to_sql(expr.left)} {expr.op} {to_sql(expr.right)}"
    if isinstance(expr, UnaryOp):
        sep = " " if expr.op == "NOT" else ""
        return f"{expr.op}{sep}{to_sql(expr.operand)}"
    if isinstance(expr, IsNull):
        return f"{to_sql(expr.operand)} IS {'NOT ' if expr.negated else ''}NULL"
    if isinstance(expr, FuncCall):
        inner = "*" if expr.star else ", ".join(to_sql(a) for a in expr.args)
        return f"{expr.name}({inner})"
    raise TypeError(f"cannot render {expr!r}")
