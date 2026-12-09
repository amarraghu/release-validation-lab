"""minisnow: a tiny SQL engine used as the "product" in the release validation lab.

It is deliberately small, but it has the parts that make database release
validation hard: a SQL front end, an optimizer that prunes micro-partitions,
an executor with SQL NULL semantics, built-in functions and an HTTP API.
Each package is owned by a different team (see tests/*/collateral.toml).
"""

from minisnow.engine import Engine, Result
from minisnow.errors import SqlError, ParseError, CatalogError, ExecutionError

__version__ = "1.4.0"

__all__ = [
    "Engine",
    "Result",
    "SqlError",
    "ParseError",
    "CatalogError",
    "ExecutionError",
    "__version__",
]
