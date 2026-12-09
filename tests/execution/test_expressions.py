import pytest

from minisnow.errors import ExecutionError

pytestmark = pytest.mark.integration


def ids(engine, where):
    return [r[0] for r in engine.execute(f"SELECT id FROM orders WHERE {where} ORDER BY id").rows]


def test_comparison_filters(engine):
    assert ids(engine, "amount > 15") == [2, 5, 9]


def test_null_comparison_is_unknown_not_false(engine):
    # Row 4 has amount NULL: neither amount > 15 nor NOT (amount > 15) holds.
    assert 4 not in ids(engine, "amount > 15")
    assert 4 not in ids(engine, "NOT (amount > 15)")


def test_not_inverts_known_values(engine):
    assert ids(engine, "NOT (amount > 15)") == [1, 3, 6, 7, 8, 10]


def test_or_with_null_side(engine):
    # region IS NULL for row 3; amount NULL for row 4.
    assert ids(engine, "region = 'apac' OR amount < 1") == [5, 10]


def test_and_short_circuits_on_false(engine):
    assert ids(engine, "qty > 100 AND amount / 0 > 1") == []


def test_division_by_zero_is_an_error(engine):
    with pytest.raises(ExecutionError):
        engine.execute("SELECT amount / 0 FROM orders")


def test_arithmetic_in_projection(engine):
    rows = engine.execute("SELECT id, amount * qty FROM orders WHERE id <= 2 ORDER BY id").rows
    assert rows == [(1, 10.5), (2, 40.0)]


def test_arithmetic_with_null_is_null(engine):
    assert engine.execute("SELECT amount + 1 FROM orders WHERE id = 4").rows == [(None,)]


def test_is_null_and_is_not_null(engine):
    assert ids(engine, "region IS NULL") == [3]
    assert len(ids(engine, "amount IS NOT NULL")) == 9


def test_boolean_column_filter(engine):
    assert ids(engine, "shipped = FALSE") == [2, 7, 10]
