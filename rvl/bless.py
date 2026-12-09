"""Release blessing as policy over evidence.

A release is not blessed in a meeting. It is blessed when its certificate
carries the evidence that policy/release_policy.toml requires. The output is
a verdict plus the exact reasons, so a blocked release says why.

    python -m rvl bless out/cd/certificate.json
"""

import json
from pathlib import Path

from rvl import policy


def evaluate(cert: dict) -> dict:
    rules = policy.release_policy()["blessing"]
    ev = cert.get("evidence", {})
    reasons, checks = [], []

    def check(name, ok, detail):
        checks.append({"check": name, "passed": bool(ok), "detail": detail})
        if not ok:
            reasons.append(f"{name}: {detail}")

    ci = ev.get("ci", {})
    if rules["require_full_ci_pass"]:
        if ci.get("skipped"):
            check("full CI", False, "skipped; a release needs a full run")
        else:
            check("full CI", ci.get("passed"),
                  f"{len(ci.get('blocking_failures', []))} blocking failure(s)"
                  + (f": {', '.join(ci['blocking_failures'][:3])}" if ci.get("blocking_failures") else ""))
    e2e = ev.get("e2e", {})
    if rules["require_e2e_on_deployed_build"]:
        check("e2e on deployed build", e2e.get("passed"), f"{len(e2e.get('failed', []))} failure(s)")
    rp = ev.get("replay", {})
    check("replay correctness", rp.get("correctness_diffs", 1) <= rules["max_replay_correctness_diffs"],
          f"{rp.get('correctness_diffs', 'n/a')} production queries returned different results")
    check("replay errors", rp.get("new_errors", 1) <= rules["max_replay_errors"],
          f"{rp.get('new_errors', 'n/a')} production queries started failing")
    check("replay performance", rp.get("perf_regressions", 1) <= rules["max_perf_regressions"],
          f"{rp.get('perf_regressions', 'n/a')} queries scan >{rules['perf_regression_threshold']:.0%} more rows")
    cn = ev.get("canary", {})
    check("canary errors", cn.get("error_rate_delta", 1) <= rules["canary_max_error_rate_delta"],
          f"error rate delta {cn.get('error_rate_delta', 'n/a')}")
    check("canary latency", cn.get("p95_ratio", 99) <= rules["canary_max_p95_latency_ratio"],
          f"p95 latency ratio {cn.get('p95_ratio', 'n/a')}")
    verdict = "BLESSED" if not reasons else "BLOCKED"
    if not reasons:
        reasons = ["all required evidence present and within policy"]
    return {"verdict": verdict, "reasons": reasons, "checks": checks,
            "policy_version": policy.release_policy()["version"]}


def main(args) -> None:
    cert = json.loads(Path(args.certificate).read_text())
    result = evaluate(cert)
    print(f"{cert.get('release_id', 'release')}: {result['verdict']}")
    for c in result["checks"]:
        print(f"  [{'x' if c['passed'] else ' '}] {c['check']:<24} {c['detail']}")
    if args.summary:
        with open(args.summary, "a") as fh:
            fh.write(f"### Release {cert.get('release_id')}: {result['verdict']}\n\n| Check | Result | Detail |\n"
                     "| --- | --- | --- |\n" + "\n".join(
                         f"| {c['check']} | {'pass' if c['passed'] else 'FAIL'} | {c['detail']} |"
                         for c in result["checks"]) + "\n")
    if result["verdict"] != "BLESSED":
        raise SystemExit(1)
