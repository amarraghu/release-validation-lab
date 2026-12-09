"""Add a real test run to the history database.

    RVL_RESULTS=out/results.json python -m pytest      # run tests, record outcomes
    python -m rvl record --results out/results.json     # append them as a new change

This is how history grows in real life: every CI run writes its outcomes back.
(In this lab most history is simulated; recording lets you add your own runs,
for example after the RVL_CHAOS=1 flaky-test exercise.)
"""

import json
from pathlib import Path

from rvl import history
from rvl.gitutil import git, short_sha


def main(args) -> None:
    conn = history.require()
    data = json.loads(Path(args.results).read_text())["results"]
    seq = (conn.execute("SELECT MAX(seq) FROM commits").fetchone()[0] or 0) + 1
    week = conn.execute("SELECT MAX(week) FROM commits").fetchone()[0] or 0
    cid = f"real-{short_sha()}-{seq}"
    author = git("log", "-1", "--format=%an", check=False).strip() or "you"
    conn.execute("INSERT INTO commits VALUES (?,?,datetime('now'),?,?,?,?,?,?,?,?)",
                 (cid, seq, week, author, "human", "unknown", "local-run", 0, 0, None))
    known = {r[0] for r in conn.execute("SELECT test_id FROM tests")}
    rows = []
    for tid, r in data.items():
        if tid not in known:
            continue
        outcome = {"passed": "pass", "failed": "fail"}.get(r["outcome"], "pass")
        rows.append((cid, tid, outcome, round(r["duration"], 3), "local"))
    conn.executemany("INSERT INTO runs VALUES (?,?,?,?,?)", rows)
    conn.commit()
    fails = sum(1 for r in rows if r[2] == "fail")
    print(f"Recorded {len(rows)} results as change {cid} ({fails} failures).")
    print("Note: a failure recorded here counts as a real failure. If it was a flake, re-run and record again;"
          " real pipelines retry automatically and record 'flaky' when the retry passes.")
