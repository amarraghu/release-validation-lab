"""Well-known locations inside the repo."""

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
OUT = ROOT / "out"
POLICY = ROOT / "policy"
EVALS = ROOT / "evals"
TESTS = ROOT / "tests"

HISTORY_DB = DATA / "history.db"
COVERAGE_MAP = DATA / "test_file_map.json"
MUTATION_RESULTS = DATA / "mutation_results.json"
MODEL = DATA / "selector_model.pkl"
SELECTOR_EVAL = DATA / "selector_eval.json"
EFFICACY_REPORT = DATA / "efficacy_report.json"
QUARANTINE = DATA / "quarantine.json"
WORKLOAD = DATA / "prod_workload.json"
FAULTS = EVALS / "faults.toml"
RELEASE_POLICY = POLICY / "release_policy.toml"
TEST_POLICY = POLICY / "test_policy.toml"


def rel(path) -> str:
    """Show a path relative to the repo when it is inside it."""
    path = Path(path).resolve()
    try:
        return path.relative_to(ROOT).as_posix()
    except ValueError:
        return str(path)
