import pytest

from minisnow.errors import ExecutionError

pytestmark = pytest.mark.integration


def one(engine, sql):
    return engine.execute(sql).rows[0]


def test_count_star_counts_all_rows(engine):
    assert one(engine, "SELECT COUNT(*) FROM orders") == (10,)


def test_count_column_skips_nulls(engine):
    assert one(engine, "SELECT COUNT(amount), COUNT(region) FROM orders") == (9, 9)


def test_sum_and_avg_skip_nulls(engine):
    total, avg = one(engine, "SELECT SUM(amount), AVG(amount) FROM orders")
    assert total == pytest.approx(197.25)
    assert avg == pytest.approx(197.25 / 9)


def test_min_max(engine):
    assert one(engine, "SELECT MIN(amount), MAX(amount) FROM orders") == (0.5, 100.0)


def test_aggregates_over_empty_input(engine):
    assert one(engine, "SELECT COUNT(*), SUM(amount), MAX(id) FROM orders WHERE id > 99") == (0, None, None)


def test_group_by_counts(engine):
    rows = engine.execute("SELECT region, COUNT(*) FROM orders WHERE region IS NOT NULL "
                          "GROUP BY region ORDER BY region").rows
    assert rows == [("apac", 2), ("eu", 3), ("latam", 1), ("us", 3)]


def test_group_by_keeps_null_group(engine):
    rows = engine.execute("SELECT region, COUNT(*) FROM orders GROUP BY region ORDER BY region").rows
    assert rows[-1] == (None, 1)
    assert len(rows) == 5


def test_expression_over_aggregates(engine):
    rows = engine.execute("SELECT region, SUM(qty) * 10 FROM orders WHERE region = 'eu' GROUP BY region").rows
    assert rows == [("eu", 70)]


def test_bare_column_must_be_grouped(engine):
    with pytest.raises(ExecutionError):
        engine.execute("SELECT region, id, COUNT(*) FROM orders GROUP BY region")


def test_sum_of_text_is_an_error(engine):
    with pytest.raises(ExecutionError):
        engine.execute("SELECT SUM(region) FROM orders")
