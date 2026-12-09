"""Evals: measure the verification system itself, not the product.

  python -m rvl eval pipeline    seeded faults -> which stage catches each one?
  python -m rvl eval integrity   labelled diffs -> precision/recall of the integrity checker
  python -m rvl eval selector    alias for `python -m rvl evaluate`

The pipeline eval is the most important number this lab produces. It answers:
"if a bug like this landed today, where would we catch it, and what would it
cost?" Track it per release; a drop means the verification system regressed,
even if every test is green.
"""

import json
import shutil
import tempfile
from pathlib import Path

from rvl import faults, integrity, replay, risk
from rvl.gitutil import Change
from rvl.paths import DATA, EVALS, MUTATION_RESULTS, QUARANTINE, ROOT

PIPELINE_EVAL = DATA / "pipeline_eval.json"


def eval_pipeline(fresh: bool = False, verbose: bool = True) -> dict:
    from rvl.selection import select_for_change

    if fresh or not MUTATION_RESULTS.exists():
        if verbose:
            print("Running mutation analysis first (full suite per fault)...")
        MUTATION_RESULTS.write_text(json.dumps(faults.mutation_analysis(verbose=verbose), indent=1))
    mutation = json.loads(MUTATION_RESULTS.read_text())
    quarantined = set()
    if QUARANTINE.exists():
        q = json.loads(QUARANTINE.read_text())
        quarantined = set(q.get("quarantined", [])) | set(q.get("demoted", []))

    rows = []
    with tempfile.TemporaryDirectory(prefix="rvl-eval-") as tmp:
        tmp = Path(tmp)
        shutil.copytree(ROOT / "minisnow", tmp / "baseline" / "minisnow")
        base = replay.replay_build(tmp / "baseline", tmp / "baseline.json")
        for fault in faults.load_faults():
            killers = set(mutation[fault["id"]]["killed_by"])
            change = Change(base="main", head=f"fault-{fault['id']}", files={fault["file"]: 3},
                            author_kind="agent")
            risk_result = risk.score_change(change, [])
            selection = select_for_change(change, risk_result["ci_budget"])
            selected = {t["test_id"] for t in selection["tests"]}
            ci_selected = bool(killers & selected)
            ci_full = bool(killers - quarantined)
            build_dir = tmp / fault["id"]
            shutil.copytree(ROOT / "minisnow", build_dir / "minisnow")
            target = build_dir / fault["file"]
            target.write_text(target.read_text().replace(fault["find"], fault["replace"]))
            cand = replay.replay_build(build_dir, tmp / f"{fault['id']}.json")
            cmp = replay.compare(base, cand, 0.25)
            cd_replay = (cmp["correctness_diffs"] + cmp["new_errors"] + cmp["perf_regressions"]) > 0
            if ci_selected:
                stage = "presubmit (selected tests)"
            elif ci_full:
                stage = "post-merge (full suite)"
            elif cd_replay:
                stage = "CD (production replay)"
            else:
                stage = "ESCAPED to production"
            rows.append({
                "fault": fault["id"], "title": fault["title"], "kind": fault["kind"],
                "severity": fault["severity"], "risk_tier": risk_result["tier"],
                "selected_tests": len(selected), "selection_runtime_s": selection["selected_runtime_s"],
                "killers": len(killers), "ci_selected": ci_selected, "ci_full": ci_full,
                "cd_replay": cd_replay, "caught_at": stage,
            })
    n = len(rows)
    summary = {
        "faults": n,
        "caught_presubmit": sum(r["ci_selected"] for r in rows),
        "caught_by_full_ci": sum(r["ci_selected"] or r["ci_full"] for r in rows),
        "caught_by_pipeline": sum(r["caught_at"] != "ESCAPED to production" for r in rows),
        "escaped": [r["fault"] for r in rows if r["caught_at"] == "ESCAPED to production"],
    }
    result = {"summary": summary, "faults": rows}
    PIPELINE_EVAL.write_text(json.dumps(result, indent=1))
    if verbose:
        print(f"{'fault':<5} {'tier':<7} {'sel':>4} {'kill':>4}  caught at")
        for r in rows:
            print(f"{r['fault']:<5} {r['risk_tier']:<7} {r['selected_tests']:>4} {r['killers']:>4}  "
                  f"{r['caught_at']:<28} {r['title'][:52]}")
        print(f"\nPipeline recall: presubmit {summary['caught_presubmit']}/{n}, "
              f"+ full CI {summary['caught_by_full_ci']}/{n}, + CD replay {summary['caught_by_pipeline']}/{n}. "
              f"Escaped: {summary['escaped'] or 'none'}")
        print(f"Wrote {PIPELINE_EVAL.relative_to(ROOT)}")
    return result


def eval_integrity(verbose: bool = True) -> dict:
    cases = json.loads((EVALS / "integrity" / "cases.json").read_text())
    tp = fp = fn = 0
    rows = []
    for case in cases:
        pairs = [(f["path"], f["before"], f["after"]) for f in case["files"]]
        paths = [f["path"] for f in case["files"]] + case.get("also_changed", [])
        got = {f["rule"] for f in integrity.check_pairs(pairs, paths)}
        want = set(case["expected"])
        tp += len(got & want)
        fp += len(got - want)
        fn += len(want - got)
        rows.append({"id": case["id"], "description": case["description"], "expected": sorted(want),
                     "got": sorted(got), "ok": got == want})
    precision = tp / (tp + fp) if tp + fp else 1.0
    recall = tp / (tp + fn) if tp + fn else 1.0
    if verbose:
        for r in rows:
            print(f"  [{'ok' if r['ok'] else 'XX'}] {r['id']} {r['description'][:60]:<60} "
                  f"expected {r['expected'] or '-'} got {r['got'] or '-'}")
        print(f"\nIntegrity checker: precision {precision:.0%}, recall {recall:.0%} "
              f"over {len(cases)} labelled cases")
    return {"precision": precision, "recall": recall, "cases": rows}


def main(args) -> None:
    if args.which == "pipeline":
        eval_pipeline(fresh=args.fresh)
    elif args.which == "integrity":
        eval_integrity()
    else:
        from rvl.selector import evaluate
        evaluate()
