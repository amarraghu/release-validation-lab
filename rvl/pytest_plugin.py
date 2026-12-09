"""pytest plugin for the frameworks team. Inactive unless an RVL_* variable is set.

RVL_COVERAGE_MAP=path
    Record which minisnow source files each test executes (a lightweight,
    dependency-free stand-in for per-test coverage). This is the "test -> code"
    map the selector uses as its strongest feature.
RVL_RESULTS=path
    Record each test's outcome and duration, so real runs can be added to the
    history database (python -m rvl record).
"""

import json
import os
import sys
import threading
import time
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
_coverage = {}
_results = {}
_current = {"files": None}


def _profiler(frame, event, arg):
    if event == "call" and _current["files"] is not None:
        filename = frame.f_code.co_filename
        if "minisnow" in filename:
            try:
                rel = Path(filename).resolve().relative_to(_ROOT).as_posix()
            except ValueError:
                rel = filename[filename.index("minisnow"):].replace(os.sep, "/")
            if rel.startswith("minisnow/"):
                _current["files"].add(rel)


def pytest_runtest_setup(item):
    if os.environ.get("RVL_COVERAGE_MAP"):
        _current["files"] = set()
        sys.setprofile(_profiler)
        threading.setprofile(_profiler)


def pytest_runtest_teardown(item, nextitem):
    if os.environ.get("RVL_COVERAGE_MAP") and _current["files"] is not None:
        sys.setprofile(None)
        threading.setprofile(None)
        _coverage[item.nodeid] = sorted(_current["files"])
        _current["files"] = None


def pytest_runtest_logreport(report):
    if not os.environ.get("RVL_RESULTS"):
        return
    entry = _results.setdefault(report.nodeid, {"outcome": "passed", "duration": 0.0})
    entry["duration"] += report.duration
    if report.failed:
        entry["outcome"] = "failed"
    elif report.skipped and report.when in ("setup", "call"):
        entry["outcome"] = "skipped"


def pytest_sessionfinish(session, exitstatus):
    path = os.environ.get("RVL_COVERAGE_MAP")
    if path and _coverage:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(json.dumps(_coverage, indent=1, sort_keys=True))
    path = os.environ.get("RVL_RESULTS")
    if path:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(json.dumps(
            {"finished_at": time.time(), "results": _results}, indent=1, sort_keys=True))
