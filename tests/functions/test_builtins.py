import pytest

from minisnow.errors import ExecutionError
from minisnow.functions import call_function

pytestmark = pytest.mark.unit


def test_upper_lower():
    assert call_function("UPPER", ["eu"]) == "EU"
    assert call_function("LOWER", ["EU"]) == "eu"


def test_length():
    assert call_function("LENGTH", ["snow"]) == 4


@pytest.mark.parametrize("name", ["UPPER", "LOWER", "LENGTH", "ABS", "ROUND"])
def test_null_in_null_out(name):
    assert call_function(name, [None]) is None


def test_abs():
    assert call_function("ABS", [-3]) == 3


def test_round_half_away_from_zero():
    assert call_function("ROUND", [2.5]) == 3.0
    assert call_function("ROUND", [-2.5]) == -3.0
    assert call_function("ROUND", [1.005, 2]) == 1.01


def test_round_keeps_int_type():
    assert call_function("ROUND", [7]) == 7 and isinstance(call_function("ROUND", [7]), int)


def test_coalesce_returns_first_non_null():
    assert call_function("COALESCE", [None, "a", "b"]) == "a"
    assert call_function("COALESCE", [None, None]) is None


def test_concat_null_propagates():
    assert call_function("CONCAT", ["a", "b", "c"]) == "abc"
    assert call_function("CONCAT", ["a", None]) is None


def test_unknown_function():
    with pytest.raises(ExecutionError):
        call_function("NOPE", [1])


def test_wrong_arity():
    with pytest.raises(ExecutionError):
        call_function("UPPER", ["a", "b"])


def test_functions_in_sql(engine):
    rows = engine.execute(
        "SELECT UPPER(COALESCE(region, 'none')) FROM orders WHERE id = 3").rows
    assert rows == [("NONE",)]


def test_upper_runs():
    # A weak test: it would pass if UPPER returned the input unchanged.
    assert call_function("UPPER", ["x"]) is not None
