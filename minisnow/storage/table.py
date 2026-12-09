"""Tables stored as a list of immutable-ish micro-partitions."""

from dataclasses import dataclass, field

from minisnow.errors import CatalogError, ExecutionError
from minisnow.storage.types import coerce, normalize_type
from minisnow.storage.zonemap import ColumnZone, may_match

DEFAULT_PARTITION_SIZE = 4


@dataclass
class ScanStats:
    """How much work a scan did. CD uses these as a deterministic cost signal."""
    partitions_total: int = 0
    partitions_scanned: int = 0
    rows_scanned: int = 0

    def as_dict(self) -> dict:
        return {
            "partitions_total": self.partitions_total,
            "partitions_scanned": self.partitions_scanned,
            "rows_scanned": self.rows_scanned,
        }


@dataclass
class MicroPartition:
    columns: list
    rows: list = field(default_factory=list)
    zones: dict = field(default_factory=dict)

    def append(self, row: tuple) -> None:
        self.rows.append(row)
        for name, value in zip(self.columns, row):
            self.zones.setdefault(name, ColumnZone()).add(value)


class Table:
    def __init__(self, name: str, columns: list, partition_size: int = DEFAULT_PARTITION_SIZE):
        if not columns:
            raise CatalogError("a table needs at least one column")
        names = [c for c, _ in columns]
        if len(set(names)) != len(names):
            raise CatalogError(f"duplicate column name in table {name}")
        self.name = name
        self.columns = [(c, normalize_type(t)) for c, t in columns]
        self.column_names = names
        self.partition_size = partition_size
        self.partitions = []

    def column_type(self, name: str) -> str:
        for col, typ in self.columns:
            if col == name:
                return typ
        raise CatalogError(f"column {name} does not exist in table {self.name}")

    def insert(self, rows: list, columns: list = None) -> int:
        """Insert rows of Python values. Missing columns are stored as NULL."""
        target = columns or self.column_names
        for col in target:
            self.column_type(col)  # raises for unknown columns
        count = 0
        for raw in rows:
            if len(raw) != len(target):
                raise ExecutionError(
                    f"expected {len(target)} values, got {len(raw)}"
                )
            by_name = dict(zip(target, raw))
            row = tuple(
                coerce(by_name.get(col), typ) for col, typ in self.columns
            )
            self._append(row)
            count += 1
        return count

    def _append(self, row: tuple) -> None:
        if not self.partitions or len(self.partitions[-1].rows) >= self.partition_size:
            self.partitions.append(MicroPartition(self.column_names))
        self.partitions[-1].append(row)

    def scan(self, predicates: list = (), stats: ScanStats = None):
        """Yield rows as dicts, skipping partitions the predicates rule out.

        predicates: list of (column, op, literal) tuples that the optimizer has
        proven are conjuncts of the WHERE clause.
        """
        stats = stats if stats is not None else ScanStats()
        stats.partitions_total += len(self.partitions)
        for part in self.partitions:
            if not self._partition_may_match(part, predicates):
                continue
            stats.partitions_scanned += 1
            for row in part.rows:
                stats.rows_scanned += 1
                yield dict(zip(self.column_names, row))

    @staticmethod
    def _partition_may_match(part: MicroPartition, predicates) -> bool:
        for column, op, literal in predicates:
            zone = part.zones.get(column)
            if zone is None:
                continue
            if not may_match(zone, op, literal):
                return False
        return True

    @property
    def row_count(self) -> int:
        return sum(len(p.rows) for p in self.partitions)
