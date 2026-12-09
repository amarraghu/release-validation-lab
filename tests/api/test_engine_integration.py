import pytest

from minisnow import CatalogError, Engine, ParseError

pytestmark = pytest.mark.integration


def test_script_creates_inserts_and_selects():
    eng = Engine()
    results = eng.execute_script(
        "CREATE TABLE t (a INT, b TEXT); INSERT INTO t VALUES (1, 'x'), (2, 'y'); SELECT b FROM t WHERE a = 2;")
    assert results[1].message == "2 rows inserted"
    assert results[2].rows == [("y",)]


def test_insert_with_column_list_fills_nulls():
    eng = Engine()
    eng.execute("CREATE TABLE t (a INT, b TEXT, c FLOAT)")
    eng.execute("INSERT INTO t (c, a) VALUES (1.5, 7)")
    assert eng.execute("SELECT * FROM t").rows == [(7, None, 1.5)]


def test_duplicate_table_is_rejected():
    eng = Engine()
    eng.execute("CREATE TABLE t (a INT)")
    with pytest.raises(CatalogError):
        eng.execute("CREATE TABLE t (a INT)")


def test_unknown_table_is_rejected():
    with pytest.raises(CatalogError):
        Engine().execute("SELECT * FROM missing")


def test_parse_errors_surface_as_parse_error():
    with pytest.raises(ParseError):
        Engine().execute("SELEC 1 FROM t")


def test_results_as_dicts(engine):
    first = engine.execute("SELECT id, region FROM orders ORDER BY id LIMIT 1").as_dicts()
    assert first == [{"id": 1, "region": "us"}]


def test_pruned_and_unpruned_engines_agree():
    """Same data, different partition sizes: answers must be identical."""
    script = "CREATE TABLE t (k INT, v TEXT); INSERT INTO t VALUES " + ", ".join(
        f"({i % 17}, '{'abc'[i % 3]}')" for i in range(60)) + ";"
    queries = [
        "SELECT COUNT(*) FROM t WHERE k >= 10",
        "SELECT COUNT(*) FROM t WHERE k = 16 OR v = 'a'",
        "SELECT v, COUNT(*) FROM t WHERE k < 5 GROUP BY v ORDER BY v",
        "SELECT k FROM t WHERE k > 3 AND k <= 6 ORDER BY k DESC LIMIT 4",
    ]
    small, big = Engine(partition_size=3), Engine(partition_size=1000)
    small.execute_script(script)
    big.execute_script(script)
    for q in queries:
        assert small.execute(q).rows == big.execute(q).rows, q
