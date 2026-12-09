import pytest

from minisnow.errors import CatalogError
from minisnow.optimizer import Plan, plan_select
from minisnow.sql import parse

pytestmark = pytest.mark.integration


def plan(engine, sql):
    return plan_select(parse(sql), engine.catalog)


def test_pruning_skips_partitions(engine):
    result = engine.execute("SELECT id FROM orders WHERE id >= 9")
    assert [r[0] for r in result.rows] == [9, 10]
    assert result.stats["partitions_scanned"] == 1
    assert result.stats["partitions_total"] == 3


def test_string_pruning_skips_partitions(engine):
    result = engine.execute("SELECT id FROM orders WHERE region = 'zz'")
    assert result.rows == []
    assert result.stats["partitions_scanned"] < result.stats["partitions_total"]


def test_early_limit_without_order_by(engine):
    p = plan(engine, "SELECT id FROM orders LIMIT 2")
    assert p.early_limit is True


def test_no_early_limit_with_order_by(engine):
    p = plan(engine, "SELECT id, amount FROM orders ORDER BY amount DESC LIMIT 2")
    assert p.early_limit is False


def test_limit_after_sort_returns_true_top_n(engine):
    rows = engine.execute("SELECT id, amount FROM orders ORDER BY amount DESC LIMIT 2").rows
    assert [r[0] for r in rows] == [4, 5]  # NULL amount sorts first when descending


def test_no_early_limit_with_aggregate(engine):
    p = plan(engine, "SELECT COUNT(*) FROM orders LIMIT 1")
    assert p.early_limit is False and p.is_aggregate


def test_unknown_column_is_rejected(engine):
    with pytest.raises(CatalogError):
        plan(engine, "SELECT nope FROM orders")


def test_star_with_group_by_is_rejected(engine):
    with pytest.raises(CatalogError):
        plan(engine, "SELECT * FROM orders GROUP BY region")


def test_explain_mentions_pruning(engine):
    text = engine.explain("SELECT id FROM orders WHERE amount > 10 LIMIT 1")
    assert "prune: amount > 10" in text
    assert "(early)" in text


def test_plan_builds(engine):
    # A weak test: only checks the type of the result.
    assert isinstance(plan(engine, "SELECT id FROM orders WHERE id = 1"), Plan)
