import pytest

from minisnow.errors import ExecutionError

pytestmark = pytest.mark.integration


def ids(engine, sql):
    return [r[0] for r in engine.execute(sql).rows]


def test_order_by_ascending(engine):
    assert ids(engine, "SELECT id FROM orders WHERE qty >= 3 ORDER BY id") == [4, 5, 9]


def test_order_by_descending(engine):
    assert ids(engine, "SELECT id FROM orders WHERE qty >= 3 ORDER BY id DESC") == [9, 5, 4]


def test_nulls_last_ascending_first_descending(engine):
    asc = engine.execute("SELECT amount FROM orders ORDER BY amount").rows
    desc = engine.execute("SELECT amount FROM orders ORDER BY amount DESC").rows
    assert asc[-1] == (None,)
    assert desc[0] == (None,)


def test_multi_key_sort(engine):
    rows = engine.execute(
        "SELECT region, id FROM orders WHERE qty <= 2 AND region IS NOT NULL "
        "ORDER BY region DESC, id DESC").rows
    assert rows == [("us", 7), ("us", 1), ("latam", 8), ("eu", 6), ("eu", 2), ("apac", 10)]


def test_order_by_position_and_alias(engine):
    by_pos = ids(engine, "SELECT id, qty AS q FROM orders ORDER BY 2 DESC, 1 LIMIT 3")
    by_alias = ids(engine, "SELECT id, qty AS q FROM orders ORDER BY q DESC, id LIMIT 3")
    assert by_pos == by_alias == [5, 9, 4]


def test_order_by_unselected_column_is_rejected(engine):
    with pytest.raises(ExecutionError):
        engine.execute("SELECT id FROM orders ORDER BY amount")


def test_limit_zero(engine):
    assert engine.execute("SELECT id FROM orders LIMIT 0").rows == []
