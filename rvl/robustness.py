"""Is the selector's result real, or one lucky seed?

    python -m rvl robustness --seeds 1 2 3 4 5 7     # about 20 seconds per seed

For each seed it regenerates the simulated history in a scratch copy of the
repo, retrains, re-evaluates, and reports the mean and range of recall at
10% and 30% of runtime for each strategy. Always look at this before quoting
a number: a single seed can make any method look like a winner.
"""

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from rvl.paths import ROOT

STRATEGIES = ["model", "coverage", "team", "model_per_second", "random"]
COPY = ["minisnow", "tests", "rvl", "policy", "evals", "conftest.py", "pyproject.toml",
        "data/test_file_map.json", "data/mutation_results.json"]


def run_seed(seed: int) -> dict:
    with tempfile.TemporaryDirectory(prefix=f"rvl-seed{seed}-") as tmp:
        tmp = Path(tmp)
        for item in COPY:
            src, dst = ROOT / item, tmp / item
            dst.parent.mkdir(parents=True, exist_ok=True)
            if src.is_dir():
                shutil.copytree(src, dst, ignore=shutil.ignore_patterns("__pycache__"))
            elif src.exists():
                shutil.copy2(src, dst)
        for cmd in (["simulate", "--seed", str(seed)], ["train"], ["evaluate"]):
            subprocess.run([sys.executable, "-m", "rvl", *cmd], cwd=tmp, check=True, capture_output=True)
        return json.loads((tmp / "data" / "selector_eval.json").read_text())


def main(args) -> None:
    results = {}
    for seed in args.seeds:
        print(f"seed {seed} ...", flush=True)
        results[seed] = run_seed(seed)
    print()
    for budget in (0.1, 0.3):
        print(f"At {budget:.0%} of full-suite runtime, mean [min-max] over seeds {args.seeds}:")
        print(f"{'strategy':<18}{'bad changes':>22}{'hard bad changes':>24}{'failing tests':>22}")
        for s in STRATEGIES:
            cells = []
            for metric in ("change_recall", "hard_change_recall", "test_recall"):
                vals = [next(c for c in r["curves"][s] if c["budget"] == budget)[metric] or 0
                        for r in results.values()]
                cells.append(f"{sum(vals) / len(vals):.0%} [{min(vals):.0%}-{max(vals):.0%}]")
            print(f"{s:<18}{cells[0]:>22}{cells[1]:>24}{cells[2]:>22}")
        print()
    hard = [r["hard_changes"] for r in results.values()]
    bad = [r["evaluated_changes"] for r in results.values()]
    print(f"Held-out bad changes per seed: {bad}; of which hard: {hard}")
