"""Slow tests: a larger randomized workload, and a deliberately flaky demo test."""

import os
import random
import time

import pytest

from minisnow import Engine

pytestmark = [pytest.mark.e2e, pytest.mark.slow]


def test_randomized_queries_match_a_python_oracle():
    """Differential test: compare the engine against a tiny Python reference."""
    rng = random.Random(1234)
    data = [(i, rng.choice(["a", "b", "c", None]), rng.choice([None, *range(50)])) for i in range(400)]
    eng = Engine(partition_size=7)
    eng.execute("CREATE TABLE t (id INT, tag TEXT, n INT)")
    values = ", ".join(
        f"({i}, {'NULL' if g is None else repr(g)}, {'NULL' if n is None else n})" for i, g, n in data)
    eng.execute(f"INSERT INTO t VALUES {values}")
    for _ in range(150):
        lo, hi = sorted(rng.sample(range(50), 2))
        tag = rng.choice(["a", "b", "c"])
        got = eng.execute(
            f"SELECT COUNT(*), SUM(n) FROM t WHERE n >= {lo} AND n < {hi} AND tag = '{tag}'").rows[0]
        match = [n for _, g, n in data if n is not None and lo <= n < hi and g == tag]
        assert got == (len(match), sum(match) if match else None)


def test_timing_sensitive_demo():
    """Flaky on purpose when RVL_CHAOS=1, to show what flakiness does to CI.

    It asserts on wall-clock time, a classic source of flakiness.
    """
    start = time.perf_counter()
    Engine().execute_script("CREATE TABLE t (a INT); INSERT INTO t VALUES (1), (2), (3);")
    elapsed = time.perf_counter() - start
    budget = 0.5
    if os.environ.get("RVL_CHAOS") == "1":
        budget = random.choice([0.5, 0.5, 0.5, 0.0])
    assert elapsed <= budget
