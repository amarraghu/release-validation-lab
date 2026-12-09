"""Select the tests to run for a real change (a git diff).

    python -m rvl select --base origin/main --head HEAD --budget 0.3 --out selected.txt

Order of precedence, from the safest rule to the learned one:
  1. Changes to the harness itself (rvl/, conftest, CI, policy) run everything:
     we cannot predict the impact of changing the thing that does the predicting.
  2. Always-run tests from every team's manifest run on every change.
  3. Tests in changed test files, and tests the model has never seen, run.
  4. The model ranks every other test; we take the top ones until the budget is spent.
  5. A small random sample of the rest runs too ("exploration"), so future
     training data includes outcomes the model did not ask for.
Quarantined tests are excluded from the blocking run.
"""

import hashlib
import json
import random

from rvl import collateral, history, policy
from rvl.features import Featurizer
from rvl.gitutil import describe_change
from rvl.paths import HISTORY_DB, MODEL, QUARANTINE, ROOT, rel
from rvl.risk import FRAMEWORK_PREFIXES


def _quarantined() -> set:
    if not QUARANTINE.exists():
        return set()
    data = json.loads(QUARANTINE.read_text())
    return set(data.get("quarantined", [])) | set(data.get("demoted", []))


def select_for_change(change, budget: float, explore_rate: float = None, strategy: str = None) -> dict:
    cfg = policy.release_policy()["selection"]
    explore_rate = cfg["explore_rate"] if explore_rate is None else explore_rate
    strategy = strategy or cfg["strategy"]
    current = collateral.collect_test_ids()
    infos = {t.test_id: t for t in collateral.inventory(current)}
    picked = {}  # test_id -> (reason, probability)

    def add(tid, reason, p=None):
        if tid in infos and tid not in picked:
            picked[tid] = (reason, p)

    framework = [p for p in change.paths if p.startswith(FRAMEWORK_PREFIXES)]
    if framework or not MODEL.exists() or not HISTORY_DB.exists():
        why = ("harness/CI/policy changed: " + ", ".join(framework[:3])) if framework else \
              "no trained model yet (run `make data`)"
        for tid in current:
            add(tid, "full run: " + why)
        return _result(change, picked, infos, budget, strategy, full_run=True)

    quarantined = _quarantined()
    for tid in collateral.always_run_tests():
        add(tid, "always-run (team manifest)")
    changed_test_files = {p for p in change.paths if p.startswith("tests/") and p.endswith(".py")}
    for tid in current:
        if tid.split("::")[0] in changed_test_files:
            add(tid, "its test file changed")

    from rvl.selector import load_bundle
    bundle = load_bundle()
    conn = history.connect()
    runtimes = {r["test_id"]: r["runtime_s"] for r in conn.execute("SELECT test_id, runtime_s FROM tests")}
    known = [infos[t] for t in current if t in runtimes]
    for tid in current:
        if tid not in runtimes:
            add(tid, "new test: no history yet")

    featurizer = Featurizer(known, collateral.coverage_map(), runtimes)
    rows = featurizer.rows(change.files, change.author_kind, bundle["state"])
    probs = bundle["model"].predict_proba(rows)[:, 1] if rows else []
    scored = []
    for t, p in zip(known, probs):
        key = p / runtimes[t.test_id] if strategy == "model_per_second" else p
        scored.append((key, float(p), t.test_id))
    scored.sort(reverse=True)

    full_cost = sum(runtimes.values())
    spent = sum(runtimes.get(t, 0) for t in picked)
    for _, p, tid in scored:
        if tid in picked:
            picked[tid] = (picked[tid][0], p)
            continue
        if tid in quarantined:
            continue
        if spent + runtimes[tid] <= budget * full_cost:
            add(tid, "model", p)
            spent += runtimes[tid]
    rest = [tid for _, _, tid in scored if tid not in picked and tid not in quarantined]
    seed = int(hashlib.sha1((change.head + "|" + ",".join(change.paths)).encode()).hexdigest()[:8], 16)
    rng = random.Random(seed)
    for tid in rng.sample(rest, min(len(rest), round(explore_rate * len(rest)))):
        add(tid, "exploration (random)", dict((t, p) for _, p, t in scored).get(tid))
    result = _result(change, picked, infos, budget, strategy, full_run=False, runtimes=runtimes)
    result["quarantined_skipped"] = sorted(quarantined & set(current))
    return result


def _result(change, picked, infos, budget, strategy, full_run, runtimes=None) -> dict:
    runtimes = runtimes or {}
    tests = [{"test_id": tid, "team": infos[tid].team, "tier": infos[tid].tier, "reason": reason,
              "p_fail": None if p is None else round(p, 4), "runtime_s": runtimes.get(tid)}
             for tid, (reason, p) in picked.items()]
    tests.sort(key=lambda t: (-(t["p_fail"] or 0), t["test_id"]))
    total = len(infos)
    cost = sum(t["runtime_s"] or 0 for t in tests)
    full_cost = sum(runtimes.values()) if runtimes else None
    return {
        "base": change.base, "head": change.head, "author_kind": change.author_kind,
        "changed_files": change.paths, "budget": budget, "strategy": strategy, "full_run": full_run,
        "selected": len(tests), "total_tests": total,
        "selected_runtime_s": round(cost, 1), "full_runtime_s": round(full_cost, 1) if full_cost else None,
        "tests": tests,
    }


def render(result: dict) -> str:
    lines = ["### Test selection", ""]
    if result["full_run"]:
        reason = result["tests"][0]["reason"] if result["tests"] else "full run"
        lines.append(f"Running all {result['total_tests']} tests ({reason}).")
        return "\n".join(lines) + "\n"
    share = (result["selected_runtime_s"] / result["full_runtime_s"]) if result["full_runtime_s"] else 1
    lines.append(f"Selected **{result['selected']} of {result['total_tests']}** tests, "
                 f"{share:.0%} of full-suite runtime (budget {result['budget']:.0%}, "
                 f"author: {result['author_kind']}).")
    if result.get("quarantined_skipped"):
        lines.append(f"Quarantined (not blocking): {len(result['quarantined_skipped'])} tests.")
    lines += ["", "| Test | Team | Why | P(fail) |", "| --- | --- | --- | --- |"]
    for t in result["tests"][:40]:
        p = "" if t["p_fail"] is None else f"{t['p_fail']:.3f}"
        lines.append(f"| `{t['test_id']}` | {t['team']} | {t['reason']} | {p} |")
    if len(result["tests"]) > 40:
        lines.append(f"| ... {len(result['tests']) - 40} more | | | |")
    return "\n".join(lines) + "\n"


def main(args) -> None:
    change = describe_change(args.base, args.head)
    budget = args.budget if args.budget is not None else policy.release_policy()["risk"]["tiers"]["medium"]["ci_budget"]
    result = select_for_change(change, budget, args.explore, args.strategy)
    out = ROOT / args.out
    out.write_text("\n".join(t["test_id"] for t in result["tests"]) + "\n")
    (out.with_suffix(".json")).write_text(json.dumps(result, indent=1))
    text = render(result)
    print(text)
    print(f"Wrote {rel(out)} ({result['selected']} tests). Run them with:\n"
          f"  python -m pytest @{rel(out)}")
    if args.summary:
        with open(args.summary, "a") as fh:
            fh.write(text + "\n")
