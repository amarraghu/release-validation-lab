"""Test efficacy: which tests earn their place in the blocking path?

A test costs compute and attention on every run. It pays that back only when
it catches a real bug. This module scores every test on:
  * bugs caught       real failures on changes that really were buggy
  * unique catches    bugs no other test caught
  * flake rate        failures that vanished on retry (noise, not signal)
  * mutation kills    seeded faults it catches (data/mutation_results.json)
  * cost              runtime x runs
and applies policy/test_policy.toml to decide: keep, quarantine, demote, or
flag for deletion. The result (data/quarantine.json) feeds test selection.

    python -m rvl efficacy
"""

import json
import math

from rvl import collateral, history, policy
from rvl.paths import EFFICACY_REPORT, MUTATION_RESULTS, QUARANTINE, ROOT


def wilson_lower(failures: int, runs: int, z: float = 1.645) -> float:
    """One-sided 95% lower bound on a rate. With few runs, one flake proves little."""
    if runs == 0:
        return 0.0
    p = failures / runs
    denom = 1 + z * z / runs
    centre = p + z * z / (2 * runs)
    margin = z * math.sqrt(p * (1 - p) / runs + z * z / (4 * runs * runs))
    return max(0.0, (centre - margin) / denom)


def compute(conn) -> list:
    pol = policy.test_policy()
    manifests = collateral.load_manifests()
    total_changes = conn.execute("SELECT COUNT(*) FROM commits").fetchone()[0]
    tests = {r["test_id"]: dict(r) for r in conn.execute("SELECT * FROM tests")}
    mutation = json.loads(MUTATION_RESULTS.read_text()) if MUTATION_RESULTS.exists() else {}
    kills = {}
    for key, fault in mutation.items():
        if not key.startswith("_"):
            for tid in fault["killed_by"]:
                kills[tid] = kills.get(tid, 0) + 1

    # Which tests caught each CI-detected bug?
    caught_by = {}
    for r in conn.execute("SELECT bug_id, detected_by FROM bugs WHERE detected_stage = 'ci'"):
        for tid in r["detected_by"].split(","):
            caught_by.setdefault(tid, []).append(r["bug_id"])
    catchers = {}
    for tid, bugs in caught_by.items():
        for b in bugs:
            catchers.setdefault(b, set()).add(tid)

    # Recent-window flake rate (the quarantine decision looks at recent behaviour).
    window = pol["quarantine"]["window_runs"]
    recent = {}
    rows = conn.execute("""
        SELECT r.test_id, r.outcome FROM runs r JOIN commits c ON c.commit_id = r.commit_id
        ORDER BY c.seq DESC""")
    for r in rows:
        bucket = recent.setdefault(r["test_id"], [0, 0])
        if bucket[0] < window:
            bucket[0] += 1
            bucket[1] += 1 if r["outcome"] == "flaky" else 0

    totals = {r["test_id"]: dict(r) for r in conn.execute("""
        SELECT test_id, COUNT(*) AS runs, SUM(outcome = 'fail') AS fails,
               SUM(outcome = 'flaky') AS flaky, SUM(duration_s) AS seconds
        FROM runs GROUP BY test_id""")}

    report = []
    for tid, t in sorted(tests.items()):
        tot = totals.get(tid, {"runs": 0, "fails": 0, "flaky": 0, "seconds": 0})
        bugs = caught_by.get(tid, [])
        unique = [b for b in bugs if catchers[b] == {tid}]
        n_recent, f_recent = recent.get(tid, [0, 0])
        recent_flake = f_recent / n_recent if n_recent else 0.0
        slo = manifests[t["team"]].flake_rate_slo if t["team"] in manifests else 0.02
        decision, why = "keep", ""
        flake_floor = wilson_lower(f_recent, n_recent)
        if n_recent >= pol["quarantine"]["min_runs"] and flake_floor > slo:
            decision, why = "quarantine", (f"flake rate {recent_flake:.1%} over last {n_recent} runs "
                                           f"(at least {flake_floor:.1%} with 95% confidence) > team SLO {slo:.1%}")
        elif (t["runtime_s"] >= pol["demote"]["min_runtime_seconds"]
              and tot["runs"] >= pol["demote"]["min_runs"]
              and len(unique) <= pol["demote"]["max_unique_catches"]
              and len(bugs) / tot["runs"] <= pol["demote"]["max_catch_rate"]):
            decision, why = "demote", (f"{t['runtime_s']:.0f}s per run, caught {len(bugs)} bugs in {tot['runs']} runs, "
                                       f"none that other tests missed")
        elif (mutation and tot["runs"] >= pol["delete_candidates"]["min_runs"]
              and len(bugs) <= pol["delete_candidates"]["max_bugs_caught"] and not kills.get(tid)):
            decision, why = "delete-candidate", (f"caught {len(bugs)} bug(s) in {tot['runs']} runs "
                                                 f"and kills no seeded fault")
        report.append({
            "test_id": tid, "team": t["team"], "tier": t["tier"], "runtime_s": t["runtime_s"],
            "runs": tot["runs"], "real_failures": tot["fails"], "flaky_failures": tot["flaky"],
            "flake_rate": round(tot["flaky"] / tot["runs"], 4) if tot["runs"] else 0.0,
            "recent_flake_rate": round(recent_flake, 4),
            "recent_flake_lower_bound": round(flake_floor, 4),
            "bugs_caught": len(bugs), "unique_catches": len(unique),
            "mutation_kills": kills.get(tid, 0),
            "signal_ratio": round(tot["fails"] / (tot["fails"] + tot["flaky"]), 3) if (tot["fails"] + tot["flaky"]) else None,
            "test_hours": round((tot["seconds"] or 0) / 3600, 2),
            "decision": decision, "why": why,
        })
    return report


def main(args) -> None:
    conn = history.require()
    report = compute(conn)
    EFFICACY_REPORT.write_text(json.dumps(report, indent=1))
    quarantine = {
        "quarantined": sorted(r["test_id"] for r in report if r["decision"] == "quarantine"),
        "demoted": sorted(r["test_id"] for r in report if r["decision"] == "demote"),
        "delete_candidates": sorted(r["test_id"] for r in report if r["decision"] == "delete-candidate"),
        "policy_version": policy.test_policy()["version"],
    }
    QUARANTINE.write_text(json.dumps(quarantine, indent=1))
    print(f"Scored {len(report)} tests. Decisions:")
    for decision in ("quarantine", "demote", "delete-candidate"):
        rows = [r for r in report if r["decision"] == decision]
        print(f"\n  {decision.upper()} ({len(rows)})")
        for r in rows:
            print(f"    {r['test_id']}\n        {r['why']}")
    print(f"\nWrote {EFFICACY_REPORT.relative_to(ROOT)} and {QUARANTINE.relative_to(ROOT)}")
