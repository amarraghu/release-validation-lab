"""Generate six months of realistic CI history for minisnow.

The lab's codebase is real but young, so it has no history. This module writes
one: about 2,500 changes over 26 weeks, every test's outcome on every change,
every bug, the stage that caught it and the change that fixed it.

It is grounded in the real repo wherever possible:
  * the tests and source files are the real ones;
  * which tests touch which files comes from the measured coverage map;
  * how good a test is at catching bugs comes partly from mutation analysis.
What is invented (and clearly marked below as HIDDEN TRUTH) is what a real
history would reveal over time: which tests are flaky, how often changes are
buggy, and the growing share of changes written by agents. The rest of the
lab has to rediscover those hidden truths from the data, as you would at work.
"""

import datetime as dt
import json
import math
import random

from rvl import collateral, history
from rvl.paths import COVERAGE_MAP, HISTORY_DB, MUTATION_RESULTS, ROOT

SEED = 7
WEEKS = 26
START = dt.date(2026, 6, 1)

# ---- HIDDEN TRUTH (the analysis tools never read these constants) -------------
WEAK_TESTS = {  # tests that assert almost nothing
    "tests/sql_frontend/test_lexer.py::test_tokenize_returns_tokens",
    "tests/sql_frontend/test_parser.py::test_parse_returns_something",
    "tests/storage/test_partitions.py::test_table_has_partitions",
    "tests/optimizer/test_plans.py::test_plan_builds",
    "tests/functions/test_builtins.py::test_upper_runs",
}
FLAKY_DEMO = "tests/api/test_stress.py::test_timing_sensitive_demo"
LATE_FLAKY = "tests/api/test_server_e2e.py::test_stats_are_reported"  # turns flaky in week 16
TIER_RUNTIME = {"unit": 0.3, "integration": 2.5, "e2e": 20.0, "slow": 75.0}
CRITICALITY_RISK = {"high": 1.25, "medium": 1.0, "low": 0.8}
KIND_RISK = {"feature": 1.0, "refactor": 0.7, "migration": 1.3, "fix": 0.3}
AGENT_RISK = 1.1          # a knob, not a finding: try 0.8 or 1.5 and re-run the lab
BASE_BUG_RATE = 0.06
CATCHABLE = 0.85          # share of bugs that some test could catch in principle
REPLAY_CATCH = {"storage": 0.6, "optimizer": 0.6, "execution": 0.55, "functions": 0.4,
                "sql-frontend": 0.3, "api": 0.15}
HUMANS = {
    "sql-frontend": ["ana", "ben"], "optimizer": ["priya", "omar"], "execution": ["marcus", "yuki"],
    "storage": ["dana", "ravi"], "functions": ["leo", "mia"], "api": ["sam", "ines"],
}
AGENTS = ["agent:codegen", "agent:migrator", "agent:fixer"]
# ---------------------------------------------------------------------------


def _hidden_test_profile(tests, rng, mutation, cov):
    """Assign each test a true detection power, flake rate and runtime."""
    kills = {}
    for key, fault in mutation.items():
        if key.startswith("_"):
            continue
        for tid in fault["killed_by"]:
            kills[tid] = kills.get(tid, 0) + 1
    profile = {}
    for t in tests:
        if t.test_id in WEAK_TESTS:
            p_detect = 0.0
        else:
            p_detect = rng.uniform(0.25, 0.75) + (0.2 if kills.get(t.test_id) else 0.0)
            if t.tier in ("e2e", "slow"):
                p_detect *= 0.8  # broad tests catch many things, each one weakly
        profile[t.test_id] = {
            "p_detect": min(p_detect, 0.95),
            "flake": 0.0,
            "runtime": round(TIER_RUNTIME[t.tier] * rng.uniform(0.6, 1.6), 2),
            "files": set(cov.get(t.test_id, [])),
        }
    by_tier = {}
    for t in tests:
        by_tier.setdefault(t.tier, []).append(t.test_id)
    for tier, count, lo, hi in [("e2e", 3, 0.03, 0.09), ("integration", 3, 0.01, 0.03),
                                ("unit", 2, 0.004, 0.01)]:
        candidates = sorted(set(by_tier.get(tier, [])) - {LATE_FLAKY, FLAKY_DEMO} - WEAK_TESTS)
        for tid in rng.sample(candidates, min(count, len(candidates))):
            profile[tid]["flake"] = round(rng.uniform(lo, hi), 4)
    if FLAKY_DEMO in profile:
        profile[FLAKY_DEMO]["flake"] = 0.08
    return profile


def _source_files_by_team(cov):
    files = sorted({f for fs in cov.values() for f in fs})
    by_team = {}
    for f in files:
        by_team.setdefault(collateral.team_for_path(f), []).append(f)
    return files, by_team


def simulate(seed: int = SEED, db_path=HISTORY_DB, verbose: bool = True) -> dict:
    if not COVERAGE_MAP.exists():
        raise SystemExit("data/test_file_map.json is missing; run `python -m rvl coverage-map` first.")
    rng = random.Random(seed)
    cov = json.loads(COVERAGE_MAP.read_text())
    mutation = json.loads(MUTATION_RESULTS.read_text()) if MUTATION_RESULTS.exists() else {}
    tests = collateral.inventory(sorted(cov))
    manifests = collateral.load_manifests()
    profile = _hidden_test_profile(tests, rng, mutation, cov)
    all_files, files_by_team = _source_files_by_team(cov)
    teams = [t for t in manifests if files_by_team.get(t)]

    if db_path.exists():
        db_path.unlink()
    conn = history.connect(db_path)
    conn.executemany("INSERT INTO teams VALUES (?,?,?)",
                     [(m.team, m.owner, m.criticality) for m in manifests.values()])
    conn.executemany("INSERT INTO tests VALUES (?,?,?,?,?)",
                     [(t.test_id, t.team, t.file, t.tier, profile[t.test_id]["runtime"]) for t in tests])

    seq = 0
    pending_fixes = []  # (due_seq, bug_id, team, path)
    stats = {"changes": 0, "bugs": 0, "ci": 0, "replay": 0, "production": 0, "runs": 0}
    commit_rows, file_rows, run_rows, bug_rows, release_rows = [], [], [], [], []

    def record_change(cid, when, week, author, kind_of_author, team, kind, files, release_id):
        commit_rows.append((cid, seq, when.isoformat(timespec="minutes"), week, author, kind_of_author,
                            team, kind, sum(files.values()), len(files), release_id))
        file_rows.extend((cid, p, n) for p, n in files.items())

    def run_suite(cid, week, bug_path):
        failed = []
        bug_team = collateral.team_for_path(bug_path) if bug_path else None
        for t in tests:
            prof = profile[t.test_id]
            flake = prof["flake"]
            if t.test_id == LATE_FLAKY and week >= 16:
                flake = 0.06
            outcome = "pass"
            if bug_path is not None:
                if bug_path in prof["files"]:
                    # Tests mostly catch bugs in the code they were written for; code they
                    # only pass through on the way (setup, parsing) is caught far less often.
                    aim = 1.0 if t.team == bug_team else 0.3
                    if rng.random() < prof["p_detect"] * aim:
                        outcome = "fail"
                elif rng.random() < 0.002:  # an indirect dependency (config, data, timing)
                    outcome = "fail"
            if outcome == "pass" and flake and rng.random() < flake:
                outcome = "flaky"
            if outcome == "fail":
                failed.append(t.test_id)
            duration = prof["runtime"] * rng.uniform(0.85, 1.25)
            run_rows.append((cid, t.test_id, outcome, round(duration, 2), "presubmit-full"))
        return failed

    for week in range(WEEKS):
        release_id = f"R{(START + dt.timedelta(weeks=week)).isocalendar()[0]}.w{week + 1:02d}"
        n_changes = 50 + 3 * week
        agent_share = 0.15 + 0.55 * week / (WEEKS - 1)
        week_start = dt.datetime.combine(START + dt.timedelta(weeks=week), dt.time(8, 0))
        escapes, replay_caught = 0, 0
        for i in range(n_changes):
            when = week_start + dt.timedelta(minutes=int(i * (5 * 24 * 60) / n_changes))
            seq += 1
            # A fix for an escaped bug comes due before new work.
            if pending_fixes and pending_fixes[0][0] <= seq:
                _, bug_id, fteam, fpath = pending_fixes.pop(0)
                cid = f"c{seq:05d}"
                fixer = rng.choice(HUMANS[fteam]) if rng.random() < 0.5 else "agent:fixer"
                record_change(cid, when, week, fixer, "agent" if fixer.startswith("agent") else "human",
                              fteam, "fix", {fpath: rng.randint(2, 30)}, release_id)
                run_suite(cid, week, None)
                bug_rows[[b[0] for b in bug_rows].index(bug_id)][2] = cid
                stats["changes"] += 1
                seq += 1

            is_agent = rng.random() < agent_share
            team = rng.choice(teams)
            if is_agent:
                author = rng.choice(AGENTS[:2])
                kind = rng.choices(["feature", "refactor", "migration"], [0.45, 0.25, 0.30])[0]
            else:
                author = rng.choice(HUMANS[team])
                kind = rng.choices(["feature", "refactor", "migration"], [0.65, 0.30, 0.05])[0]
            if kind == "migration":
                files = {f: max(1, int(rng.lognormvariate(3.2, 0.8)))
                         for f in rng.sample(all_files, rng.randint(3, 7))}
            else:
                own = files_by_team[team]
                files = {f: max(1, int(rng.lognormvariate(3.0, 1.0)))
                         for f in rng.sample(own, min(len(own), rng.randint(1, 3)))}
                if rng.random() < 0.2:
                    files[rng.choice(all_files)] = max(1, int(rng.lognormvariate(2.0, 0.8)))
            lines = sum(files.values())
            crit = max(CRITICALITY_RISK[collateral.criticality_for_path(f)] for f in files)
            p_bug = BASE_BUG_RATE * (1 + math.log10(lines) / 2) * crit * KIND_RISK[kind]
            if is_agent:
                p_bug *= AGENT_RISK
            cid = f"c{seq:05d}"
            record_change(cid, when, week, author, "agent" if is_agent else "human",
                          team, kind, files, release_id)
            stats["changes"] += 1

            if rng.random() >= p_bug:
                run_suite(cid, week, None)
                continue

            # This change carries a real bug.
            stats["bugs"] += 1
            bug_path = rng.choices(list(files), weights=list(files.values()))[0]
            bug_team = collateral.team_for_path(bug_path)
            bug_id = f"B{stats['bugs']:04d}"
            severity = rng.choices(["sev1", "sev2", "sev3"], [0.15, 0.35, 0.5])[0]
            catchable = rng.random() < CATCHABLE
            failed = run_suite(cid, week, bug_path if catchable else None)
            if failed:
                # Caught before merge: the author fixes it and resubmits the same change.
                stats["ci"] += 1
                seq += 1
                fix_id = f"{cid}r"
                record_change(fix_id, when + dt.timedelta(minutes=40), week, author,
                              "agent" if is_agent else "human", team, kind, files, release_id)
                run_suite(fix_id, week, None)
                bug_rows.append([bug_id, cid, fix_id, bug_path, bug_team, severity, "ci",
                                 ",".join(failed), 0])
            elif rng.random() < REPLAY_CATCH.get(bug_team, 0.2):
                stats["replay"] += 1
                replay_caught += 1
                bug_rows.append([bug_id, cid, None, bug_path, bug_team, severity, "replay", "replay", 0])
                pending_fixes.append((seq + rng.randint(1, 4), bug_id, bug_team, bug_path))
            else:
                stats["production"] += 1
                escapes += 1
                bug_rows.append([bug_id, cid, None, bug_path, bug_team, severity, "production",
                                 "customer", 1])
                pending_fixes.append((seq + rng.randint(3, 12), bug_id, bug_team, bug_path))
            pending_fixes.sort()
        verdict = "blessed" if replay_caught == 0 else "blessed after fixes"
        release_rows.append((release_id, week + 1, (week_start + dt.timedelta(days=4)).isoformat(),
                             n_changes, verdict, escapes))

    conn.executemany("INSERT INTO commits VALUES (?,?,?,?,?,?,?,?,?,?,?)", commit_rows)
    conn.executemany("INSERT INTO commit_files VALUES (?,?,?)", file_rows)
    conn.executemany("INSERT INTO runs VALUES (?,?,?,?,?)", run_rows)
    conn.executemany("INSERT INTO bugs VALUES (?,?,?,?,?,?,?,?,?)", [tuple(b) for b in bug_rows])
    conn.executemany("INSERT INTO releases VALUES (?,?,?,?,?,?)", release_rows)
    conn.commit()
    conn.close()
    stats["runs"] = len(run_rows)
    if verbose:
        print(f"Wrote {db_path.relative_to(ROOT)}: {stats['changes']} changes, {stats['runs']:,} test runs, "
              f"{stats['bugs']} bugs (caught in CI {stats['ci']}, in CD replay {stats['replay']}, "
              f"escaped to production {stats['production']}).")
    return stats


def main(args) -> None:
    simulate(seed=args.seed)
