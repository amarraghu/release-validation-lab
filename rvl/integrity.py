"""Test integrity checks: protect the oracle.

When agents write most of the code, the easiest way for a change to go green
is to weaken the tests that judge it: delete a failing test, drop an assert,
add a skip, loosen a tolerance, or edit the expected value to match the new
(wrong) output. These checks flag such edits so a human looks at them.

    python -m rvl integrity --base origin/main --head HEAD
"""

import ast as pyast
import re
import tomllib

from rvl import collateral
from rvl.gitutil import describe_change, file_at

RULES = {
    "I1": ("test_deleted", "block", "a test function was removed"),
    "I2": ("assertions_reduced", "block", "a test now checks less than before"),
    "I3": ("skip_added", "block", "a test was skipped or marked as expected to fail"),
    "I4": ("tolerance_loosened", "warn", "a numeric tolerance was loosened"),
    "I5": ("oracle_moved_with_code", "warn", "expected values changed in the same change as the code under test"),
    "I6": ("trivial_assertion_added", "warn", "a new assertion that can hardly fail"),
    "I7": ("manifest_loosened", "block", "a team's test budget, flake SLO or always-run list was loosened"),
    "I8": ("policy_changed", "warn", "release or test policy changed: needs frameworks-team review"),
}

SKIP_PATTERN = re.compile(r"pytest\.mark\.(skip|xfail)|pytest\.(skip|xfail)\(")
TOLERANCE_PATTERN = re.compile(r"(rel|abs)\s*=\s*([0-9.eE+-]+)")
TRIVIAL_PATTERN = re.compile(r"^\s*assert\s+(True|1|.+\bis not None|isinstance\(.+\))\s*(#.*)?$")


def _flag(rule, path, message, test=None):
    name, severity, _ = RULES[rule]
    return {"rule": rule, "name": name, "severity": severity, "path": path,
            "test": test, "message": message}


def _test_functions(source: str) -> dict:
    """name -> {asserts, skips, literals, text} for every test_* function."""
    if source is None:
        return {}
    try:
        tree = pyast.parse(source)
    except SyntaxError:
        return {}
    out = {}
    for node in pyast.walk(tree):
        if isinstance(node, pyast.FunctionDef) and node.name.startswith("test"):
            text = pyast.get_source_segment(source, node) or ""
            decorators = "\n".join(pyast.get_source_segment(source, d) or "" for d in node.decorator_list)
            asserts = sum(isinstance(n, pyast.Assert) for n in pyast.walk(node))
            raises = sum(1 for n in pyast.walk(node) if isinstance(n, pyast.Attribute) and n.attr == "raises")
            body = [n for stmt in node.body for n in pyast.walk(stmt)]  # decorators excluded
            literals = sorted(repr(n.value) for n in body
                              if isinstance(n, pyast.Constant) and not isinstance(n.value, str))
            strings = sorted(n.value for n in body
                             if isinstance(n, pyast.Constant) and isinstance(n.value, str))
            out[node.name] = {
                "checks": asserts + raises,
                "skips": len(SKIP_PATTERN.findall(text + "\n" + decorators)),
                "literals": literals, "strings": strings, "text": text,
            }
    return out


def check_test_file(path: str, before: str, after: str, code_changed_for_team: bool) -> list:
    flags = []
    old, new = _test_functions(before), _test_functions(after)
    module_skips_before = len(SKIP_PATTERN.findall(before or ""))
    module_skips_after = len(SKIP_PATTERN.findall(after or ""))
    for name, info in old.items():
        if name not in new:
            flags.append(_flag("I1", path, f"{name} was removed", name))
            continue
        cur = new[name]
        if cur["checks"] < info["checks"]:
            flags.append(_flag("I2", path, f"{name}: checks went from {info['checks']} to {cur['checks']}", name))
        if cur["skips"] > info["skips"]:
            flags.append(_flag("I3", path, f"{name} is now skipped or xfail", name))
        old_tol = [float(v) for _, v in TOLERANCE_PATTERN.findall(info["text"])]
        new_tol = [float(v) for _, v in TOLERANCE_PATTERN.findall(cur["text"])]
        if old_tol and new_tol and max(new_tol) > max(old_tol):
            flags.append(_flag("I4", path, f"{name}: tolerance {max(old_tol)} -> {max(new_tol)}", name))
        added = set(cur["text"].splitlines()) - set(info["text"].splitlines())
        trivial = any(TRIVIAL_PATTERN.match(line) for line in added)
        if trivial:
            flags.append(_flag("I6", path, f"{name}: added an assertion that can hardly fail", name))
        if code_changed_for_team and not trivial and cur["checks"] >= info["checks"] \
                and (cur["literals"] != info["literals"] or cur["strings"] != info["strings"]):
            flags.append(_flag("I5", path, f"{name}: expected values edited alongside the code it tests", name))
    for name, cur in new.items():
        if name not in old:
            if cur["skips"]:
                flags.append(_flag("I3", path, f"new test {name} is skipped", name))
            if any(TRIVIAL_PATTERN.match(line) for line in cur["text"].splitlines()) and cur["checks"] <= 1:
                flags.append(_flag("I6", path, f"new test {name} only has an assertion that can hardly fail", name))
    if module_skips_after > module_skips_before and not any(f["rule"] == "I3" for f in flags):
        flags.append(_flag("I3", path, "a skip or xfail was added at module level"))
    return flags


def check_manifest(path: str, before: str, after: str) -> list:
    if before is None or after is None:
        return []
    try:
        old, new = tomllib.loads(before), tomllib.loads(after)
    except tomllib.TOMLDecodeError:
        return [_flag("I7", path, "manifest no longer parses")]
    flags = []
    ob, nb = old.get("budgets", {}), new.get("budgets", {})
    for key in ("presubmit_seconds", "flake_rate_slo"):
        if key in ob and key in nb and nb[key] > ob[key]:
            flags.append(_flag("I7", path, f"{key} raised from {ob[key]} to {nb[key]}"))
    removed = set(old.get("selection", {}).get("always_run", [])) - set(new.get("selection", {}).get("always_run", []))
    if removed:
        flags.append(_flag("I7", path, f"always_run lost {sorted(removed)}"))
    return flags


def check_pairs(pairs: list, all_paths: list) -> list:
    """pairs: [(path, before_text_or_None, after_text_or_None)]."""
    code_teams = {collateral.team_for_path(p) for p in all_paths if p.startswith("minisnow/")}
    flags = []
    for path, before, after in pairs:
        if path.startswith("tests/") and path.endswith(".py"):
            team = collateral.team_for_test(path)
            flags += check_test_file(path, before, after, team in code_teams)
        elif path.startswith("tests/") and path.endswith("collateral.toml"):
            flags += check_manifest(path, before, after)
        elif path.startswith("policy/"):
            flags.append(_flag("I8", path, "policy file changed"))
    return flags


def check_change(base: str, head: str = "HEAD") -> tuple:
    change = describe_change(base, head)
    pairs = []
    for path in change.paths:
        if path.startswith(("tests/", "policy/")):
            pairs.append((path, file_at(base, path), file_at(head, path)))
    return change, check_pairs(pairs, change.paths)


def render(flags: list) -> str:
    if not flags:
        return "### Test integrity\n\nNo integrity flags.\n"
    lines = ["### Test integrity", "", "| Rule | Severity | Where | What |", "| --- | --- | --- | --- |"]
    for f in flags:
        where = f["path"] + (f"::{f['test']}" if f.get("test") else "")
        lines.append(f"| {f['rule']} {f['name']} | {f['severity']} | `{where}` | {f['message']} |")
    return "\n".join(lines) + "\n"


def main(args) -> None:
    change, flags = check_change(args.base, args.head)
    text = render(flags)
    print(text)
    if args.summary:
        with open(args.summary, "a") as fh:
            fh.write(text + "\n")
    blocking = [f for f in flags if f["severity"] == "block"]
    if blocking and args.enforce:
        raise SystemExit(f"{len(blocking)} blocking integrity flag(s). A human must approve this change "
                         "(in a real setup: an 'integrity-override' label from a code owner).")
