"""Scalar functions. Every function follows SQL NULL rules unless noted."""

from decimal import ROUND_HALF_UP, Decimal

from minisnow.errors import ExecutionError


def _upper(value):
    return None if value is None else str(value).upper()


def _lower(value):
    return None if value is None else str(value).lower()


def _length(value):
    return None if value is None else len(str(value))


def _abs(value):
    return None if value is None else abs(value)


def _round(value, digits=0):
    """Round half away from zero, like Snowflake (Python's round() is banker's)."""
    if value is None or digits is None:
        return None
    quantum = Decimal(1).scaleb(-int(digits))
    rounded = Decimal(str(value)).quantize(quantum, rounding=ROUND_HALF_UP)
    if isinstance(value, int) and int(digits) >= 0:
        return int(rounded)
    return float(rounded)


def _coalesce(*values):
    """Return the first non-NULL argument (NULL if all are NULL)."""
    for value in values:
        if value is not None:
            return value
    return None


def _concat(*values):
    """Concatenate strings; NULL if any argument is NULL."""
    if any(v is None for v in values):
        return None
    return "".join(str(v) for v in values)


FUNCTIONS = {
    "UPPER": (_upper, 1, 1),
    "LOWER": (_lower, 1, 1),
    "LENGTH": (_length, 1, 1),
    "ABS": (_abs, 1, 1),
    "ROUND": (_round, 1, 2),
    "COALESCE": (_coalesce, 1, 99),
    "CONCAT": (_concat, 1, 99),
}


def call_function(name: str, args: list):
    try:
        fn, min_args, max_args = FUNCTIONS[name]
    except KeyError:
        raise ExecutionError(f"unknown function {name}") from None
    if not min_args <= len(args) <= max_args:
        raise ExecutionError(f"{name} takes {min_args}..{max_args} arguments, got {len(args)}")
    try:
        return fn(*args)
    except (TypeError, ValueError, ArithmeticError) as exc:
        raise ExecutionError(f"{name} failed: {exc}") from None
