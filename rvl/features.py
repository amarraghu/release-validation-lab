"""Features for predictive test selection: one row per (change, test) pair.

The question the model answers is: "if we run test T on change C, how likely
is it to fail because of C?" Good features describe three things:
  1. the change  (how big, who wrote it, what it touches)
  2. the test    (how often it fails, how flaky, how expensive)
  3. the pair    (does the test execute the changed code? has it failed
                  before when these files changed?)
The pair features carry most of the signal.
"""

import math
import re
from dataclasses import dataclass, field

from rvl import collateral

TIER_INDEX = {"unit": 0, "integration": 1, "e2e": 2, "slow": 3}

FEATURE_NAMES = [
    "cov_hits",        # changed files this test executes
    "cov_frac",        # ... as a share of all changed source files
    "same_team",       # the test's team owns some changed code
    "team_share",      # share of changed lines in the test team's code
    "path_sim",        # name similarity between changed files and the test file
    "fail_rate",       # how often this test failed for real, historically
    "flaky_rate",      # how often it failed and then passed on retry
    "cofail_max",      # max over changed files: P(test fails | file changed), historically
    "cofail_sum",      # sum of the same over all changed files
    "log_lines",       # size of the change
    "n_files",
    "is_agent",        # change written by an agent
    "tier",            # unit=0 .. slow=3
    "log_runtime",     # cost of running the test
    "breadth",         # how many source files the test executes
]


def _tokens(path: str) -> set:
    return {t for t in re.split(r"[/_.]", path.lower()) if t and t not in ("py", "test", "tests", "minisnow")}


def path_similarity(changed: list, test_file: str) -> float:
    tt = _tokens(test_file)
    best = 0.0
    for f in changed:
        ft = _tokens(f)
        if ft and tt:
            best = max(best, len(ft & tt) / len(ft | tt))
    return best


@dataclass
class HistoryState:
    """Running counts over past changes. Only the past is ever used for a feature."""
    test_runs: dict = field(default_factory=dict)
    test_fails: dict = field(default_factory=dict)
    test_flaky: dict = field(default_factory=dict)
    file_changes: dict = field(default_factory=dict)
    cofail: dict = field(default_factory=dict)  # (file, test) -> count

    def update(self, files: dict, outcomes: dict) -> None:
        failed = [t for t, o in outcomes.items() if o == "fail"]
        for t, o in outcomes.items():
            self.test_runs[t] = self.test_runs.get(t, 0) + 1
            if o == "fail":
                self.test_fails[t] = self.test_fails.get(t, 0) + 1
            elif o == "flaky":
                self.test_flaky[t] = self.test_flaky.get(t, 0) + 1
        for f in files:
            self.file_changes[f] = self.file_changes.get(f, 0) + 1
            for t in failed:
                self.cofail[(f, t)] = self.cofail.get((f, t), 0) + 1


class Featurizer:
    def __init__(self, tests: list, coverage: dict, runtimes: dict):
        self.tests = tests
        self.coverage = {t: set(fs) for t, fs in coverage.items()}
        self.runtimes = runtimes
        self.team_of_path = {}

    def _team(self, path):
        if path not in self.team_of_path:
            self.team_of_path[path] = collateral.team_for_path(path)
        return self.team_of_path[path]

    def rows(self, files: dict, author_kind: str, state: HistoryState) -> list:
        """One feature vector per test, in self.tests order."""
        source = {f: n for f, n in files.items() if f.startswith("minisnow/")}
        changed = list(source) or list(files)
        total_lines = sum(files.values()) or 1
        lines_by_team = {}
        for f, n in files.items():
            lines_by_team[self._team(f)] = lines_by_team.get(self._team(f), 0) + n
        teams = set(lines_by_team)
        log_lines = math.log1p(total_lines)
        is_agent = 1.0 if author_kind == "agent" else 0.0
        out = []
        for t in self.tests:
            cov = self.coverage.get(t.test_id, set())
            hits = sum(1 for f in source if f in cov)
            runs = state.test_runs.get(t.test_id, 0)
            cof = [state.cofail.get((f, t.test_id), 0) / (state.file_changes.get(f, 0) + 1)
                   for f in changed]
            out.append([
                float(hits),
                hits / len(source) if source else 0.0,
                1.0 if t.team in teams else 0.0,
                lines_by_team.get(t.team, 0) / total_lines,
                path_similarity(changed, t.file),
                (state.test_fails.get(t.test_id, 0) + 0.1) / (runs + 10),
                state.test_flaky.get(t.test_id, 0) / (runs + 10),
                max(cof) if cof else 0.0,
                sum(cof),
                log_lines,
                float(len(files)),
                is_agent,
                float(TIER_INDEX.get(t.tier, 0)),
                math.log1p(self.runtimes.get(t.test_id, 1.0)),
                float(len(cov)),
            ])
        return out
