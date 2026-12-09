"""Command line for the release validation lab: python -m rvl <command> --help"""

import argparse
import os
import subprocess
import sys

from rvl.paths import COVERAGE_MAP, ROOT


def coverage_map(args) -> None:
    env = {**os.environ, "RVL_COVERAGE_MAP": str(COVERAGE_MAP)}
    print("Running every test once with per-test file tracing (takes ~30s)...")
    proc = subprocess.run([sys.executable, "-m", "pytest", "-q"], cwd=ROOT, env=env)
    if proc.returncode != 0:
        raise SystemExit("tests must pass before building the coverage map")
    print(f"Wrote {COVERAGE_MAP.relative_to(ROOT)}")


def main(argv=None) -> None:
    p = argparse.ArgumentParser(prog="python -m rvl", description=__doc__)
    sub = p.add_subparsers(dest="command", required=True)

    sub.add_parser("coverage-map", help="record which source files each test executes")

    s = sub.add_parser("mutate", help="mutation analysis: which tests catch each seeded fault")
    s.add_argument("faults", nargs="*", help="fault ids (default: all)")

    s = sub.add_parser("simulate", help="generate six months of CI history into data/history.db")
    s.add_argument("--seed", type=int, default=7)

    sub.add_parser("train", help="train the test-selection model")
    sub.add_parser("evaluate", help="recall-vs-budget curves for the selector on held-out history")
    s = sub.add_parser("robustness", help="repeat simulate/train/evaluate over several seeds")
    s.add_argument("--seeds", type=int, nargs="+", default=[1, 2, 3, 4, 5, 7])
    sub.add_parser("efficacy", help="score every test; write quarantine/demote/delete decisions")
    sub.add_parser("workload", help="regenerate the captured production workload")

    for name, helptext in [("select", "pick tests for a diff"), ("risk", "score a diff's risk"),
                           ("integrity", "check a diff for test-weakening edits")]:
        s = sub.add_parser(name, help=helptext)
        s.add_argument("--base", default="origin/main")
        s.add_argument("--head", default="HEAD")
        s.add_argument("--summary", help="append a markdown summary to this file (e.g. $GITHUB_STEP_SUMMARY)")
        if name == "select":
            s.add_argument("--budget", type=float, help="share of full-suite runtime, e.g. 0.3")
            s.add_argument("--explore", type=float, help="exploration rate (default from policy)")
            s.add_argument("--strategy", choices=["model", "model_per_second"])
            s.add_argument("--out", default="selected.txt")
        if name == "risk":
            s.add_argument("--github-output", help="write tier/budget for later workflow steps")
        if name == "integrity":
            s.add_argument("--enforce", action="store_true", help="exit non-zero on blocking flags")

    s = sub.add_parser("cd", help="run the CD pipeline and produce a release certificate")
    s.add_argument("--baseline-ref", help="default: previous tag, else HEAD~1")
    s.add_argument("--candidate-ref", default="HEAD", help="a git ref, or WORKTREE for uncommitted code")
    s.add_argument("--fault", help="inject a seeded fault into the candidate (e.g. F10)")
    s.add_argument("--skip-ci", action="store_true")
    s.add_argument("--out", default="out/cd")
    s.add_argument("--enforce", action="store_true", help="exit non-zero unless BLESSED")

    s = sub.add_parser("bless", help="evaluate release policy over a certificate")
    s.add_argument("certificate", nargs="?", default="out/cd/certificate.json")
    s.add_argument("--summary")

    s = sub.add_parser("eval", help="evals of the verification system")
    s.add_argument("which", choices=["pipeline", "integrity", "selector"])
    s.add_argument("--fresh", action="store_true", help="re-run mutation analysis first")

    s = sub.add_parser("dashboard", help="build the multi-team dashboard (site/index.html)")
    s.add_argument("--out", default="site")

    s = sub.add_parser("record", help="append a real pytest run (RVL_RESULTS json) to history")
    s.add_argument("--results", default="out/results.json")

    args = p.parse_args(argv)
    cmd = args.command
    if cmd == "coverage-map":
        coverage_map(args)
    elif cmd == "mutate":
        from rvl.faults import main_mutate
        main_mutate(args)
    elif cmd == "simulate":
        from rvl.simulate import main as m
        m(args)
    elif cmd == "train":
        from rvl.selector import main_train
        main_train(args)
    elif cmd == "evaluate":
        from rvl.selector import main_evaluate
        main_evaluate(args)
    elif cmd == "robustness":
        from rvl.robustness import main as m
        m(args)
    elif cmd == "efficacy":
        from rvl.efficacy import main as m
        m(args)
    elif cmd == "workload":
        from rvl.workload import main as m
        m(args)
    elif cmd == "select":
        from rvl.selection import main as m
        m(args)
    elif cmd == "risk":
        from rvl.risk import main as m
        m(args)
    elif cmd == "integrity":
        from rvl.integrity import main as m
        m(args)
    elif cmd == "cd":
        from rvl.cd import main as m
        m(args)
    elif cmd == "bless":
        from rvl.bless import main as m
        m(args)
    elif cmd == "eval":
        from rvl.evals import main as m
        m(args)
    elif cmd == "dashboard":
        from rvl.dashboard import main as m
        m(args)
    elif cmd == "record":
        from rvl.record import main as m
        m(args)


if __name__ == "__main__":
    main()
