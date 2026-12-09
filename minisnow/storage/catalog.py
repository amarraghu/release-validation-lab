"""The catalog maps table names to tables."""

from minisnow.errors import CatalogError
from minisnow.storage.table import DEFAULT_PARTITION_SIZE, Table


class Catalog:
    def __init__(self, partition_size: int = DEFAULT_PARTITION_SIZE):
        self.partition_size = partition_size
        self._tables = {}

    def create_table(self, name: str, columns: list) -> Table:
        if name in self._tables:
            raise CatalogError(f"table {name} already exists")
        table = Table(name, columns, self.partition_size)
        self._tables[name] = table
        return table

    def get(self, name: str) -> Table:
        try:
            return self._tables[name]
        except KeyError:
            raise CatalogError(f"table {name} does not exist") from None

    def names(self) -> list:
        return sorted(self._tables)
