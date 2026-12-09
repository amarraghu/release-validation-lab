import pytest

from minisnow.optimizer import extract_pushdown
from minisnow.sql import parse

pytestmark = pytest.mark.unit


def pushdown(where_sql):
    return extract_pushdown(parse(f"SELECT * FROM t WHERE {where_sql}").where)


def test_simple_comparison_is_pushed():
    assert pushdown("a > 5") == [("a", ">", 5)]


def test_literal_on_left_is_flipped():
    assert pushdown("5 < a") == [("a", ">", 5)]


def test_all_and_conjuncts_are_pushed():
    assert pushdown("a >= 1 AND b = 'x' AND c IS NULL") == [
        ("a", ">=", 1), ("b", "=", "x"), ("c", "IS NULL", None)]


def test_or_is_not_pushed():
    assert pushdown("a = 1 OR b = 2") == []


def test_or_inside_and_keeps_only_safe_conjuncts():
    assert pushdown("a = 1 AND (b = 2 OR c = 3)") == [("a", "=", 1)]


def test_not_is_not_pushed():
    assert pushdown("NOT a = 1") == []


def test_column_to_column_is_not_pushed():
    assert pushdown("a = b") == []


def test_string_predicates_are_pushed():
    assert pushdown("region = 'eu'") == [("region", "=", "eu")]


def test_no_where_means_no_pushdown():
    assert extract_pushdown(None) == []
