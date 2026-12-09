import pytest

from minisnow.storage import ScanStats, Table
from minisnow.storage.zonemap import ColumnZone, may_match

pytestmark = pytest.mark.unit


def make_table(values, size=2):
    t = Table("t", [("x", "INT")], partition_size=size)
    t.insert([[v] for v in values])
    return t


def zone(*values):
    z = ColumnZone()
    for v in values:
        z.add(v)
    return z


def test_rows_split_into_partitions():
    t = make_table([1, 2, 3, 4, 5], size=2)
    assert [len(p.rows) for p in t.partitions] == [2, 2, 1]


def test_zone_map_tracks_min_max_and_nulls():
    z = zone(5, None, 2, 9)
    assert (z.min, z.max, z.null_count, z.row_count) == (2, 9, 1, 4)


def test_equality_inside_range_may_match():
    assert may_match(zone(1, 10), "=", 5)


def test_equality_outside_range_is_pruned():
    assert not may_match(zone(1, 10), "=", 11)


def test_boundary_values_are_never_pruned():
    z = zone(1, 10)
    assert may_match(z, "<=", 1)
    assert may_match(z, ">=", 10)
    assert may_match(z, "=", 10)
    assert may_match(z, "=", 1)


def test_strict_bounds_prune():
    z = zone(1, 10)
    assert not may_match(z, "<", 1)
    assert not may_match(z, ">", 10)


def test_is_null_pruning_uses_null_count():
    assert not may_match(zone(1, 2), "IS NULL", None)
    assert may_match(zone(1, None), "IS NULL", None)
    assert not may_match(zone(None, None), "IS NOT NULL", None)


def test_incomparable_types_never_prune():
    assert may_match(zone(1, 10), "=", "abc")


def test_scan_counts_pruned_partitions():
    t = make_table([1, 2, 3, 4, 5, 6], size=2)
    stats = ScanStats()
    rows = list(t.scan([("x", ">=", 5)], stats))
    assert [r["x"] for r in rows] == [5, 6]
    assert stats.partitions_total == 3
    assert stats.partitions_scanned == 1


def test_pruning_never_drops_matching_rows():
    """The invariant that matters most: pruned scan == full scan, then filter."""
    values = [7, 3, None, 3, 10, 1, 8, 8, None, 2, 5]
    t = make_table(values, size=3)
    for op, lit in [("=", 3), ("<", 3), ("<=", 3), (">", 8), (">=", 8),
                    ("!=", 8), ("IS NULL", None), ("IS NOT NULL", None)]:
        pruned = sorted((r["x"] for r in t.scan([("x", op, lit)])), key=str)
        everything = list(t.scan([]))
        expected = sorted((r["x"] for r in everything if _holds(r["x"], op, lit)), key=str)
        assert set(expected) <= set(pruned), (op, lit)


def _holds(value, op, lit):
    if op == "IS NULL":
        return value is None
    if op == "IS NOT NULL":
        return value is not None
    if value is None:
        return False
    return {"=": value == lit, "!=": value != lit, "<": value < lit,
            "<=": value <= lit, ">": value > lit, ">=": value >= lit}[op]


def test_table_has_partitions():
    # A weak test: it would pass even if pruning were completely broken.
    assert make_table([1, 2, 3]).partitions
