"""Zone maps: per-partition min/max/null-count metadata used for pruning.

Pruning is a pure optimization. It may keep a partition that turns out to have
no matching rows, but it must NEVER drop a partition that has one. A pruning
bug therefore shows up as silently wrong query results, the scariest kind of
database bug, which is why this file is owned by a high-criticality team.
"""

from dataclasses import dataclass


@dataclass
class ColumnZone:
    min: object = None
    max: object = None
    null_count: int = 0
    row_count: int = 0

    def add(self, value) -> None:
        self.row_count += 1
        if value is None:
            self.null_count += 1
            return
        if self.min is None or value < self.min:
            self.min = value
        if self.max is None or value > self.max:
            self.max = value


def may_match(zone: ColumnZone, op: str, literal) -> bool:
    """Could any row in a partition with this zone satisfy `column <op> literal`?"""
    if op == "IS NULL":
        return zone.null_count > 0
    if op == "IS NOT NULL":
        return zone.null_count < zone.row_count
    if literal is None:
        return True  # comparisons with NULL are never true, but stay conservative
    if zone.min is None:  # every value in the partition is NULL
        return False
    try:
        if op == "=":
            return zone.min <= literal <= zone.max
        if op == "!=":
            return not (zone.min == zone.max == literal)
        if op == "<":
            return zone.min < literal
        if op == "<=":
            return zone.min <= literal
        if op == ">":
            return zone.max > literal
        if op == ">=":
            return zone.max >= literal
    except TypeError:
        return True  # incomparable types: never prune on a guess
    return True
