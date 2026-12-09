"""Error types shared by every minisnow component."""


class SqlError(Exception):
    """Base class for errors a user can cause with a SQL statement."""


class ParseError(SqlError):
    """The SQL text could not be tokenized or parsed."""


class CatalogError(SqlError):
    """A table or column does not exist, or already exists."""


class ExecutionError(SqlError):
    """The statement parsed but failed while running (e.g. division by zero)."""
