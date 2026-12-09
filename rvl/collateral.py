"""Test collateral: every team's manifest, plus an inventory of every test.

A manifest (tests/<team>/collateral.toml) is the contract between a product
team and the frameworks team: who owns the tests, which code they protect,
how critical that code is, and the budgets the suite must live within.
"""

import ast as pyast
import json
import subprocess
import sys
import tomllib
from dataclasses import dataclass, field
from functools import lru_cache

from rvl.paths import COVERAGE_MAP, ROOT, TESTS

TIER_ORDER = ["unit", "integration", "e2e", "slow"]


@dataclass
class Manifest:
    team: str
    owner: str
    channel: str
    directory: str
    component_paths: list
    criticality: str
    presubmit_seconds: float
    flake_rate_slo: float
    always_run: list = field(default_factory=list)


@dataclass
class TestInfo:
    test_id: str
    team: str
    file: str
    tier: str


@lru_cache(maxsize=1)
def load_manifests() -> dict:
    manifests = {}
    for path in sorted(TESTS.glob("*/collateral.toml")):
        raw = tomllib.loads(path.read_text())
        m = Manifest(
            team=raw["team"],
            owner=raw.get("owner", "unowned"),
            channel=raw.get("channel", ""),
            directory=path.parent.relative_to(ROOT).as_posix() + "/",
            component_paths=raw.get("component_paths", []),
            criticality=raw.get("criticality", "medium"),
            presubmit_seconds=float(raw.get("budgets", {}).get("presubmit_seconds", 30)),
            flake_rate_slo=float(raw.get("budgets", {}).get("flake_rate_slo", 0.02)),
            always_run=list(raw.get("selection", {}).get("always_run", [])),
        )
        manifests[m.team] = m
    return manifests


def team_for_test(test_id: str) -> str:
    for m in load_manifests().values():
        if test_id.startswith(m.directory):
            return m.team
    return "unowned"


def team_for_path(path: str) -> str:
    """Which team owns a source file? Longest matching prefix wins."""
    best, best_len = "unowned", -1
    for m in load_manifests().values():
        for prefix in m.component_paths:
            if path.startswith(prefix) and len(prefix) > best_len:
                best, best_len = m.team, len(prefix)
        if path.startswith(m.directory) and len(m.directory) > best_len:
            best, best_len = m.team, len(m.directory)
    return best


def criticality_for_path(path: str) -> str:
    team = team_for_path(path)
    m = load_manifests().get(team)
    return m.criticality if m else "medium"


@lru_cache(maxsize=None)
def _file_tier(rel_file: str) -> str:
    """Read `pytestmark = ...` from a test module without importing it."""
    source = (ROOT / rel_file).read_text()
    marks = set()
    for node in pyast.walk(pyast.parse(source)):
        if isinstance(node, pyast.Assign) and any(
                isinstance(t, pyast.Name) and t.id == "pytestmark" for t in node.targets):
            for sub in pyast.walk(node.value):
                if isinstance(sub, pyast.Attribute) and sub.attr in TIER_ORDER:
                    marks.add(sub.attr)
    for tier in reversed(TIER_ORDER):
        if tier in marks:
            return tier
    return "unit"


def collect_test_ids() -> list:
    """Ask pytest for every test id (handles parametrized tests)."""
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q"],
        cwd=ROOT, capture_output=True, text=True)
    ids = [line.strip() for line in proc.stdout.splitlines() if "::" in line]
    if not ids:
        raise RuntimeError("pytest collected no tests:\n" + proc.stdout + proc.stderr)
    return ids


def inventory(test_ids: list = None) -> list:
    if test_ids is None:
        if COVERAGE_MAP.exists():
            test_ids = sorted(json.loads(COVERAGE_MAP.read_text()))
        else:
            test_ids = collect_test_ids()
    out = []
    for tid in test_ids:
        file = tid.split("::", 1)[0]
        out.append(TestInfo(tid, team_for_test(tid), file, _file_tier(file)))
    return out


def always_run_tests() -> set:
    tests = set()
    for m in load_manifests().values():
        tests.update(m.always_run)
    return tests


def coverage_map() -> dict:
    if not COVERAGE_MAP.exists():
        return {}
    return json.loads(COVERAGE_MAP.read_text())
