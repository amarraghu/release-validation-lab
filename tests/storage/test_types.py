import pytest

from minisnow.errors import ExecutionError
from minisnow.storage import coerce, normalize_type

pytestmark = pytest.mark.unit


def test_type_aliases():
    assert normalize_type("integer") == "INT"
    assert normalize_type("VARCHAR") == "TEXT"
    assert normalize_type("double") == "FLOAT"


def test_null_fits_every_type():
    for t in ("INT", "FLOAT", "TEXT", "BOOL"):
        assert coerce(None, t) is None


def test_int_to_float_widens():
    value = coerce(3, "FLOAT")
    assert value == 3.0 and isinstance(value, float)


def test_whole_float_into_int_is_allowed():
    assert coerce(4.0, "INT") == 4


def test_fractional_float_into_int_is_rejected():
    with pytest.raises(ExecutionError):
        coerce(2.7, "INT")


def test_bool_is_not_a_number():
    with pytest.raises(ExecutionError):
        coerce(True, "INT")


def test_text_requires_string():
    with pytest.raises(ExecutionError):
        coerce(5, "TEXT")
