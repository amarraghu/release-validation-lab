import pytest

from minisnow.errors import ParseError
from minisnow.sql import ast, parse, parse_script

pytestmark = pytest.mark.unit


def where(sql):
    return parse(sql).where


def test_select_star():
    stmt = parse("SELECT * FROM t")
    assert isinstance(stmt.items[0].expr, ast.Star)
    assert stmt.table == "t"


def test_and_binds_tighter_than_or():
    expr = where("SELECT * FROM t WHERE a = 1 OR b = 2 AND c = 3")
    assert expr.op == "OR"
    assert expr.right.op == "AND"


def test_not_applies_to_comparison():
    expr = where("SELECT * FROM t WHERE NOT a > 1")
    assert isinstance(expr, ast.UnaryOp) and expr.op == "NOT"
    assert expr.operand.op == ">"


def test_multiplication_binds_tighter_than_addition():
    expr = parse("SELECT 1 + 2 * 3 FROM t").items[0].expr
    assert expr.op == "+"
    assert expr.right.op == "*"


def test_negative_number_literal():
    expr = where("SELECT * FROM t WHERE a > -5")
    assert expr.right == ast.Literal(-5)


def test_is_not_null():
    expr = where("SELECT * FROM t WHERE a IS NOT NULL")
    assert expr == ast.IsNull(ast.Column("a"), negated=True)


def test_aliases_with_and_without_as():
    items = parse("SELECT a AS x, b y FROM t").items
    assert [i.alias for i in items] == ["x", "y"]


def test_group_order_limit():
    stmt = parse("SELECT a, COUNT(*) FROM t GROUP BY a ORDER BY a DESC, 2 LIMIT 5")
    assert stmt.group_by == [ast.Column("a")]
    assert [o.desc for o in stmt.order_by] == [True, False]
    assert stmt.limit == 5


def test_count_star():
    expr = parse("SELECT COUNT(*) FROM t").items[0].expr
    assert expr == ast.FuncCall("COUNT", (), star=True)


def test_create_table_types():
    stmt = parse("CREATE TABLE t (a INT, b VARCHAR, c BOOLEAN)")
    assert stmt.columns == [("a", "INT"), ("b", "VARCHAR"), ("c", "BOOLEAN")]


def test_insert_multiple_rows():
    stmt = parse("INSERT INTO t (a, b) VALUES (1, 'x'), (2, NULL)")
    assert stmt.columns == ["a", "b"]
    assert len(stmt.rows) == 2


def test_script_splits_statements():
    assert len(parse_script("SELECT 1 FROM t; SELECT 2 FROM t;")) == 2


def test_missing_from_is_an_error():
    with pytest.raises(ParseError):
        parse("SELECT 1")


def test_star_only_allowed_in_count():
    with pytest.raises(ParseError):
        parse("SELECT SUM(*) FROM t")


def test_parse_returns_something():
    # A weak test: passes as long as parsing does not crash.
    assert parse("SELECT a FROM t WHERE a = 1 OR b = 2") is not None
