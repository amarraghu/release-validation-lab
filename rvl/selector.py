"""Predictive test selection: train, evaluate and use a model that ranks tests by
how likely they are to fail on a given change.

    python -m rvl train      # learn from data/history.db
    python -m rvl evaluate   # recall vs budget curves against simple baselines
    python -m rvl select --base origin/main --budget 0.3   # pick tests for a real diff
"""

import json
import pickle
import random
import time

import numpy as np

from rvl import collateral, history
from rvl.features import FEATURE_NAMES, Featurizer, HistoryState
from rvl.paths import MODEL, ROOT, SELECTOR_EVAL

BUDGETS = [0.05, 0.1, 0.15, 0.2, 0.3, 0.5, 0.75, 1.0]
TRAIN_SHARE = 0.75
RANDOM_DRAWS = 50


# ---------------------------------------------------------------- data loading
def load_history(conn):
    tests = [collateral.TestInfo(r["test_id"], r["team"], r["file"], r["tier"])
             for r in conn.execute("SELECT * FROM tests ORDER BY test_id")]
    runtimes = {r["test_id"]: r["runtime_s"] for r in conn.execute("SELECT test_id, runtime_s FROM tests")}
    commits = [dict(r) for r in conn.execute("SELECT * FROM commits ORDER BY seq")]
    files = {}
    for r in conn.execute("SELECT commit_id, path, lines FROM commit_files"):
        files.setdefault(r["commit_id"], {})[r["path"]] = r["lines"]
    outcomes = {}
    for r in conn.execute("SELECT commit_id, test_id, outcome FROM runs"):
        outcomes.setdefault(r["commit_id"], {})[r["test_id"]] = r["outcome"]
    return tests, runtimes, commits, files, outcomes


def build_dataset(conn):
    """Walk history in landing order. Features for a change use only earlier changes."""
    tests, runtimes, commits, files, outcomes = load_history(conn)
    featurizer = Featurizer(tests, collateral.coverage_map(), runtimes)
    state = HistoryState()
    X, y, groups = [], [], []
    for c in commits:
        cid = c["commit_id"]
        rows = featurizer.rows(files.get(cid, {}), c["author_kind"], state)
        outs = outcomes.get(cid, {})
        X.extend(rows)
        y.extend(1 if outs.get(t.test_id) == "fail" else 0 for t in tests)
        groups.append(cid)
        state.update(files.get(cid, {}), outs)
    X = np.array(X, dtype=float)
    y = np.array(y, dtype=int)
    return tests, runtimes, commits, groups, X, y, state, featurizer


# ---------------------------------------------------------------- training
def _model():
    from sklearn.ensemble import HistGradientBoostingClassifier
    return HistGradientBoostingClassifier(max_iter=200, learning_rate=0.08, max_leaf_nodes=31,
                                          l2_regularization=1.0, random_state=0)


def train(verbose=True) -> dict:
    conn = history.require()
    started = time.time()
    tests, runtimes, commits, groups, X, y, state, _ = build_dataset(conn)
    n_tests = len(tests)
    split = int(len(groups) * TRAIN_SHARE) * n_tests
    model = _model()
    model.fit(X[:split], y[:split])
    final = _model()  # the model we ship is trained on everything we know
    final.fit(X, y)
    bundle = {
        "model": final, "holdout_model": model, "split_row": split,
        "state": state, "feature_names": FEATURE_NAMES,
        "trained_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "n_changes": len(groups), "n_rows": int(len(y)), "positives": int(y.sum()),
    }
    MODEL.write_bytes(pickle.dumps(bundle))
    if verbose:
        print(f"Trained on {len(groups)} changes x {n_tests} tests = {len(y):,} rows "
              f"({int(y.sum())} real failures) in {time.time() - started:.1f}s -> {MODEL.relative_to(ROOT)}")
    return bundle


def load_bundle() -> dict:
    if not MODEL.exists():
        raise SystemExit("No model yet. Run `python -m rvl train` (or `make data`).")
    return pickle.loads(MODEL.read_bytes())


# ---------------------------------------------------------------- evaluation
def pick_within_budget(order: list, runtimes: list, budget_s: float, forced: set) -> set:
    chosen, spent = set(forced), sum(runtimes[i] for i in forced)
    for i in order:
        if i in chosen:
            continue
        if spent + runtimes[i] > budget_s + 1e-9:
            continue
        chosen.add(i)
        spent += runtimes[i]
    return chosen


def evaluate(verbose=True) -> dict:
    conn = history.require()
    bundle = load_bundle()
    tests, runtimes_by_id, commits, groups, X, y, _, featurizer = build_dataset(conn)
    n = len(tests)
    split = bundle["split_row"]
    model = bundle["holdout_model"]
    runtimes = [runtimes_by_id[t.test_id] for t in tests]
    full_cost = sum(runtimes)
    always = {i for i, t in enumerate(tests) if t.test_id in collateral.always_run_tests()}
    rng = random.Random(0)

    test_changes = []  # (scores_by_strategy, failing indices)
    for start in range(split, len(y), n):
        labels = y[start:start + n]
        failing = set(np.flatnonzero(labels).tolist())
        if not failing:
            continue
        rows = X[start:start + n]
        p = model.predict_proba(rows)[:, 1]
        cov_rank = rows[:, 0] * 10 + rows[:, 5]
        team_rank = rows[:, 2] * 10 + rows[:, 5]
        test_changes.append(({"model": p, "model_per_second": p / np.array(runtimes),
                              "coverage": cov_rank, "team": team_rank}, failing))

    strategies = ["model", "model_per_second", "coverage", "team", "random"]
    curves = {s: [] for s in strategies}
    for b in BUDGETS:
        budget_s = b * full_cost
        for s in strategies:
            caught_changes = caught_tests = total_tests = 0
            hard_total = hard_caught = 0
            cost = 0.0
            draws = RANDOM_DRAWS if s == "random" else 1
            for scores, failing in test_changes:
                for _ in range(draws):
                    if s == "random":
                        order = list(range(n))
                        rng.shuffle(order)
                    else:
                        order = list(np.argsort(-scores[s]))
                    chosen = pick_within_budget(order, runtimes, budget_s, always)
                    hit = failing & chosen
                    w = 1 / draws  # random is averaged over many shuffles, not one lucky draw
                    caught_changes += w if hit else 0
                    if len(failing) <= 3:  # "hard" changes: only a few tests can see the bug
                        hard_total += w
                        hard_caught += w if hit else 0
                    caught_tests += w * len(hit)
                    total_tests += w * len(failing)
                    cost += w * sum(runtimes[i] for i in chosen)
            curves[s].append({
                "budget": b,
                "change_recall": round(caught_changes / len(test_changes), 4),
                "test_recall": round(caught_tests / total_tests, 4),
                "hard_change_recall": round(hard_caught / hard_total, 4) if hard_total else None,
                "cost_share": round(cost / len(test_changes) / full_cost, 4),
            })
    result = {
        "evaluated_changes": len(test_changes),
        "hard_changes": sum(1 for _, f in test_changes if len(f) <= 3),
        "holdout_share": round(1 - TRAIN_SHARE, 2),
        "full_suite_seconds": round(full_cost, 1),
        "curves": curves,
        "created": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    SELECTOR_EVAL.write_text(json.dumps(result, indent=1))
    if verbose:
        print(f"Held-out evaluation on the last {int((1 - TRAIN_SHARE) * 100)}% of history: "
              f"{len(test_changes)} changes that broke at least one test.")
        print(f"Full suite costs {full_cost / 60:.1f} test-minutes per change.\n")
        print("Share of BAD CHANGES caught (change recall) at each budget (share of full-suite runtime):")
        header = "budget  " + "".join(f"{s:>18}" for s in strategies)
        print(header)
        for k, b in enumerate(BUDGETS):
            print(f"{b:>6.0%}  " + "".join(f"{curves[s][k]['change_recall']:>18.1%}" for s in strategies))
        print("\nShare of HARD bad changes caught (only 1-3 tests can see the bug):")
        print(header)
        for k, b in enumerate(BUDGETS):
            print(f"{b:>6.0%}  " + "".join(f"{curves[s][k]['hard_change_recall'] or 0:>18.1%}" for s in strategies))
        print("\nShare of FAILING TESTS caught (test recall):")
        print(header)
        for k, b in enumerate(BUDGETS):
            print(f"{b:>6.0%}  " + "".join(f"{curves[s][k]['test_recall']:>18.1%}" for s in strategies))
        print(f"\nWrote {SELECTOR_EVAL.relative_to(ROOT)}")
    return result


def main_train(args):
    train()


def main_evaluate(args):
    evaluate()
