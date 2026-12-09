"""Production replay: run the captured workload on two builds and compare.

This is the lab's version of what Snowflake describes publicly as testing with
production queries (Snowtrail): replay real customer queries against the new
release and compare outcomes, using result fingerprints so nobody sees the
customer's data. Three things can go wrong for a query:
  * new_error         it worked on the baseline and fails on the candidate
  * correctness_diff  both ran, but the results differ
  * perf_regression   same result, but the candidate read far more data
The cost signal is rows scanned, not wall-clock time: it is deterministic, so
a perf gate on it does not flake.

The worker half of this module runs inside a build directory, so `import
minisnow` loads that build's code:
    cd <build> && PYTHONPATH=<build>:<repo> python -m rvl.replay --worker ...
"""

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from rvl.paths import ROOT, WORKLOAD


def _canonical(value):
    if isinstance(value, float):
        return repr(round(value, 9))
    return repr(value)


def fingerprint(columns, rows, ordered: bool) -> str:
    lines = ["|".join(_canonical(v) for v in row) for row in rows]
    if not ordered:
        lines.sort()
    payload = ",".join(columns) + "\n" + "\n".join(lines)
    return hashlib.sha256(payload.encode()).hexdigest()[:16]


def run_worker(workload_path: str, out_path: str) -> None:
    import minisnow
    from minisnow import Engine, SqlError

    workload = json.loads(Path(workload_path).read_text())
    results = {"version": minisnow.__version__, "engine_path": str(Path(minisnow.__file__).parent),
               "queries": {}}
    for customer in workload["customers"]:
        engine = Engine()
        setup_error = None
        try:
            for stmt in customer["setup"]:
                engine.execute(stmt)
        except Exception as exc:  # the candidate cannot even load this customer's data
            setup_error = f"setup failed: {type(exc).__name__}"
        for q in customer["queries"]:
            entry = {"customer": customer["name"]}
            if setup_error:
                entry.update(status="error", error_type=setup_error)
                results["queries"][q["id"]] = entry
                continue
            try:
                timings = []
                for _ in range(3):
                    t0 = time.perf_counter()
                    res = engine.execute(q["sql"])
                    timings.append((time.perf_counter() - t0) * 1000)
                ordered = "order by" in q["sql"].lower()
                entry.update(status="ok", fingerprint=fingerprint(res.columns, res.rows, ordered),
                             rows=len(res.rows), rows_scanned=res.stats.get("rows_scanned", 0),
                             partitions_scanned=res.stats.get("partitions_scanned", 0),
                             latency_ms=round(sorted(timings)[1], 3))
            except SqlError as exc:
                entry.update(status="error", error_type=type(exc).__name__)
            except Exception as exc:  # an engine crash
                entry.update(status="crash", error_type=type(exc).__name__)
            results["queries"][q["id"]] = entry
    Path(out_path).write_text(json.dumps(results, indent=1))


def replay_build(build_dir: Path, out_path: Path, workload: Path = WORKLOAD) -> dict:
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(build_dir), str(ROOT)])}
    proc = subprocess.run(
        [sys.executable, "-m", "rvl.replay", "--worker", "--workload", str(workload), "--out", str(out_path)],
        cwd=build_dir, env=env, capture_output=True, text=True, timeout=600)
    if proc.returncode != 0:
        raise RuntimeError(f"replay worker failed in {build_dir}:\n{proc.stderr[-2000:]}")
    return json.loads(out_path.read_text())


def compare(baseline: dict, candidate: dict, perf_threshold: float) -> dict:
    findings = []
    for qid, base in baseline["queries"].items():
        cand = candidate["queries"].get(qid, {"status": "missing"})
        if base["status"] == "ok" and cand["status"] != "ok":
            findings.append({"query": qid, "type": "new_error",
                             "detail": f"baseline ok, candidate {cand['status']} ({cand.get('error_type', '')})"})
        elif base["status"] == "ok" and cand["status"] == "ok":
            if base["fingerprint"] != cand["fingerprint"]:
                findings.append({"query": qid, "type": "correctness_diff",
                                 "detail": f"result fingerprint changed ({base['rows']} -> {cand['rows']} rows)"})
            elif base["rows_scanned"] and cand["rows_scanned"] > base["rows_scanned"] * (1 + perf_threshold):
                findings.append({"query": qid, "type": "perf_regression",
                                 "detail": f"rows scanned {base['rows_scanned']} -> {cand['rows_scanned']}"})
        elif base["status"] != "ok" and cand["status"] == "ok":
            findings.append({"query": qid, "type": "fixed", "detail": "failed on baseline, works on candidate"})
    count = lambda t: sum(1 for f in findings if f["type"] == t)  # noqa: E731
    return {
        "queries": len(baseline["queries"]),
        "baseline_version": baseline["version"], "candidate_version": candidate["version"],
        "correctness_diffs": count("correctness_diff"), "new_errors": count("new_error"),
        "perf_regressions": count("perf_regression"), "fixed": count("fixed"),
        "rows_scanned_baseline": sum(q.get("rows_scanned", 0) for q in baseline["queries"].values()),
        "rows_scanned_candidate": sum(q.get("rows_scanned", 0) for q in candidate["queries"].values()),
        "findings": findings,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--worker", action="store_true")
    parser.add_argument("--workload", default=str(WORKLOAD))
    parser.add_argument("--out", required=True)
    a = parser.parse_args()
    run_worker(a.workload, a.out)
