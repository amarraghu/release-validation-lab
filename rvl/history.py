"""The run-history database: every commit, every test run, every bug and its fix.

This is the frameworks team's most valuable asset. Test selection, efficacy
scoring, flake detection and the dashboard are all just queries over it.
"""

import sqlite3

from rvl.paths import HISTORY_DB

SCHEMA = """
CREATE TABLE IF NOT EXISTS teams (
    team TEXT PRIMARY KEY, owner TEXT, criticality TEXT);

CREATE TABLE IF NOT EXISTS tests (
    test_id TEXT PRIMARY KEY, team TEXT, file TEXT, tier TEXT,
    runtime_s REAL           -- typical runtime in a full-size suite
);

CREATE TABLE IF NOT EXISTS commits (
    commit_id TEXT PRIMARY KEY,
    seq INTEGER,              -- order of landing on main
    ts TEXT, week INTEGER,
    author TEXT, author_kind TEXT,   -- human | agent
    team TEXT,                -- team whose code was changed most
    kind TEXT,                -- feature | fix | refactor | migration
    lines_changed INTEGER, n_files INTEGER,
    release_id TEXT
);

CREATE TABLE IF NOT EXISTS commit_files (
    commit_id TEXT, path TEXT, lines INTEGER);

-- Post-merge runs of the full suite. outcome: pass | fail | flaky
-- 'flaky' = failed, then passed on an automatic retry with no code change.
CREATE TABLE IF NOT EXISTS runs (
    commit_id TEXT, test_id TEXT, outcome TEXT, duration_s REAL, stage TEXT);

-- Real defects: where they came from, who caught them, and the fixing commit.
CREATE TABLE IF NOT EXISTS bugs (
    bug_id TEXT PRIMARY KEY,
    introduced_in TEXT, fixed_in TEXT,
    path TEXT, team TEXT, severity TEXT,
    detected_stage TEXT,      -- ci | replay | production
    detected_by TEXT,         -- comma-separated test ids, or 'replay' / 'customer'
    escaped INTEGER);

CREATE TABLE IF NOT EXISTS releases (
    release_id TEXT PRIMARY KEY, week INTEGER, ts TEXT,
    n_commits INTEGER, verdict TEXT, escapes INTEGER);

CREATE INDEX IF NOT EXISTS runs_by_commit ON runs(commit_id);
CREATE INDEX IF NOT EXISTS runs_by_test ON runs(test_id);
CREATE INDEX IF NOT EXISTS files_by_commit ON commit_files(commit_id);
"""


def connect(path=HISTORY_DB) -> sqlite3.Connection:
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def require(path=HISTORY_DB) -> sqlite3.Connection:
    if not path.exists():
        raise SystemExit(
            f"{path} does not exist yet. Run `python -m rvl simulate` (or `make data`) first.")
    return connect(path)
