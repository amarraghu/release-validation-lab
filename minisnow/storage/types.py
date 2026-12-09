"""Column types and value coercion on insert."""

from minisnow.errors import ExecutionError

_ALIASES = {
    "INT": "INT", "INTEGER": "INT",
    "FLOAT": "FLOAT", "DOUBLE": "FLOAT",
    "TEXT": "TEXT", "VARCHAR": "TEXT", "STRING": "TEXT",
    "BOOL": "BOOL", "BOOLEAN": "BOOL",
}


def normalize_type(type_name: str) -> str:
    try:
        return _ALIASES[type_name.upper()]
    except KeyError:
        raise ExecutionError(f"unknown type {type_name}") from None


def coerce(value, type_name: str):
    """Convert a literal into a column's type, or raise ExecutionError.

    NULL is valid for every type. INT columns accept floats only when they are
    whole numbers: silently truncating 2.7 to 2 would be a data-loss bug.
    """
    if value is None:
        return None
    t = normalize_type(type_name)
    if t == "INT":
        if isinstance(value, bool):
            raise ExecutionError("cannot store BOOL in INT column")
        if isinstance(value, int):
            return value
        if isinstance(value, float) and value.is_integer():
            return int(value)
        raise ExecutionError(f"cannot store {value!r} in INT column")
    if t == "FLOAT":
        if isinstance(value, bool):
            raise ExecutionError("cannot store BOOL in FLOAT column")
        if isinstance(value, (int, float)):
            return float(value)
        raise ExecutionError(f"cannot store {value!r} in FLOAT column")
    if t == "TEXT":
        if isinstance(value, str):
            return value
        raise ExecutionError(f"cannot store {value!r} in TEXT column")
    if t == "BOOL":
        if isinstance(value, bool):
            return value
        raise ExecutionError(f"cannot store {value!r} in BOOL column")
    raise ExecutionError(f"unknown type {type_name}")
