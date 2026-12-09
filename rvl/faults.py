"""Seeded faults and mutation analysis.

Mutation analysis answers "would this test catch a real bug?" by injecting
known bugs (mutants) and checking which tests fail. A test that never kills a
mutant in the code it covers is a low-efficacy test, however green it is.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import tomllib
from contextlib import contextmanager
from pathlib import Path

from rvl.paths import FAULTS, MUTATION_RESULTS, ROOT

COPY_ITEMS = ["minisnow", "tests", "rvl", "conftest.py", "pyproject.toml", "data/prod_workload.json"]


def load_faults() -> list:
    return tomllib.loads(FAULTS.read_text())["fault"]


def get_fault(fault_id: str) -> dict:
    for f in load_faults():
        if f["id"] == fault_id:
            return f
    raise SystemExit(f"unknown fault {fault_id}; see {FAULTS}")


def _ignore(directory, names):
    return [n for n in names if n in ("__pycache__", ".pytest_cache")]


def materialize(dest: Path, fault: dict = None) -> Path:
    """Copy the code and tests into dest, optionally with one fault applied."""
    for item in COPY_ITEMS:
        src = ROOT / item
        if not src.exists():
            continue
        target = dest / item
        target.parent.mkdir(parents=True, exist_ok=True)
        if src.is_dir():
            shutil.copytree(src, target, ignore=_ignore)
        else:
            shutil.copy2(src, target)
    if fault:
        path = dest / fault["file"]
        source = path.read_text()
        if source.count(fault["find"]) != 1:
            raise RuntimeError(f"fault {fault['id']} does not apply cleanly to {fault['file']}")
        path.write_text(source.replace(fault["find"], fault["replace"]))
    return dest


@contextmanager
def workspace(fault: dict = None):
    with tempfile.TemporaryDirectory(prefix="rvl-") as tmp:
        yield materialize(Path(tmp), fault)


def run_pytest(cwd: Path, test_ids: list = None, extra_env: dict = None, timeout: int = 600) -> dict:
    """Run pytest in cwd and return {test_id: {"outcome", "duration"}}."""
    results_path = Path(cwd) / ".rvl_results.json"
    env = {**os.environ, "RVL_RESULTS": str(results_path), **(extra_env or {})}
    env.pop("RVL_COVERAGE_MAP", None)
    cmd = [sys.executable, "-m", "pytest", "-q", "--no-header"]
    if test_ids:
        cmd += list(test_ids)
    subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout)
    if not results_path.exists():
        return {}
    return json.loads(results_path.read_text())["results"]


def failing(results: dict) -> list:
    return sorted(t for t, r in results.items() if r["outcome"] == "failed")


def mutation_analysis(fault_ids: list = None, verbose: bool = True) -> dict:
    faults = [f for f in load_faults() if not fault_ids or f["id"] in fault_ids]
    started = time.time()
    with workspace() as clean:
        baseline = run_pytest(clean)
    broken = failing(baseline)
    if broken:
        raise SystemExit(f"the suite must be green before mutation analysis; failing: {broken}")
    out = {"_meta": {"tests": len(baseline), "created": time.strftime("%Y-%m-%d %H:%M:%S")}}
    for fault in faults:
        with workspace(fault) as ws:
            killed = failing(run_pytest(ws))
        out[fault["id"]] = {
            "title": fault["title"], "file": fault["file"], "kind": fault["kind"],
            "severity": fault["severity"], "killed_by": killed,
        }
        if verbose:
            mark = f"killed by {len(killed)} test(s)" if killed else "SURVIVED (no test caught it)"
            print(f"  {fault['id']} {fault['title'][:58]:<58} {mark}")
    out["_meta"]["seconds"] = round(time.time() - started, 1)
    return out


def main_mutate(args) -> None:
    n = len(args.faults) if args.faults else len(load_faults())
    print(f"Running the full suite once per seeded fault ({n} faults)...")
    results = mutation_analysis(args.faults or None)
    if args.faults and MUTATION_RESULTS.exists():
        # A partial run updates only the faults it ran; keep the others.
        merged = json.loads(MUTATION_RESULTS.read_text())
        merged.update({k: v for k, v in results.items() if not k.startswith("_")})
        MUTATION_RESULTS.write_text(json.dumps(merged, indent=1, sort_keys=True))
    else:
        MUTATION_RESULTS.write_text(json.dumps(results, indent=1, sort_keys=True))
    survived = [k for k, v in results.items() if not k.startswith("_") and not v["killed_by"]]
    print(f"\nWrote {MUTATION_RESULTS.relative_to(ROOT)}. "
          f"{len(results) - 1 - len(survived)} faults caught by tests, {len(survived)} survived: {survived}")
