"""Fixtures shared by every team's tests."""

import pytest

from minisnow import Engine

ORDERS_SQL = """
CREATE TABLE orders (id INT, region TEXT, amount FLOAT, qty INT, shipped BOOL);
INSERT INTO orders VALUES
  (1, 'us', 10.5, 1, TRUE),
  (2, 'eu', 20.0, 2, FALSE),
  (3, NULL, 5.0, 1, TRUE),
  (4, 'us', NULL, 3, NULL),
  (5, 'apac', 100.0, 5, TRUE),
  (6, 'eu', 7.25, 1, TRUE),
  (7, 'us', 3.0, 2, FALSE),
  (8, 'latam', 1.0, 1, TRUE),
  (9, 'eu', 50.0, 4, TRUE),
  (10, 'apac', 0.5, 1, FALSE);
"""


@pytest.fixture
def engine():
    """An engine with partition size 4, so the 10 orders span 3 micro-partitions."""
    eng = Engine(partition_size=4)
    eng.execute_script(ORDERS_SQL)
    return eng


@pytest.fixture
def empty_engine():
    return Engine(partition_size=4)


def rows(engine, sql):
    return engine.execute(sql).rows


def col(engine, sql):
    return [r[0] for r in engine.execute(sql).rows]
