"""The CD pipeline: qualify a release candidate and produce its certificate.

    python -m rvl cd --baseline-ref v1.3.0 --candidate-ref HEAD
    python -m rvl cd --baseline-ref HEAD --candidate-ref WORKTREE --fault F10   # rehearse a bad release

Stages, cheapest first. Every stage adds evidence to one certificate:
  1. build     package the candidate and baseline (a content hash is the build id)
  2. ci        run the FULL suite against the candidate (CD is where selection stops)
  3. deploy    start the candidate as a separate process: an isolated environment
  4. e2e       run the end-to-end tests over HTTP against that deployed process
  5. replay    run the captured production workload on baseline and candidate; compare
  6. canary    a SIMULATED canary: replayed traffic split 80/20 between baseline and
               candidate; compare error rate and 95th-percentile latency. A real canary
               uses live traffic and statistical tests over many minutes.
  7. bless     evaluate policy/release_policy.toml over the evidence (rvl/bless.py)
"""

import hashlib
import json
import os
import random
import shutil
import socket
import subprocess
import sys
import tarfile
import io
import time
import urllib.error
import urllib.request
from pathlib import Path

from rvl import faults, policy, replay
from rvl.gitutil import git, short_sha
from rvl.paths import OUT, QUARANTINE, ROOT, WORKLOAD, rel


# ---------------------------------------------------------------- build
def build(ref: str, dest: Path, fault: dict = None) -> dict:
    """Materialize minisnow at a git ref (or the working tree) into dest/minisnow."""
    dest.mkdir(parents=True, exist_ok=True)
    if ref == "WORKTREE":
        shutil.copytree(ROOT / "minisnow", dest / "minisnow",
                        ignore=shutil.ignore_patterns("__pycache__"))
        label = "working tree"
    else:
        sha = git("rev-parse", ref).strip()
        archive = subprocess.run(["git", "archive", "--format=tar", sha, "minisnow"],
                                 cwd=ROOT, capture_output=True, check=True).stdout
        with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
            tar.extractall(dest, filter="data")
        label = f"{ref} ({sha[:8]})"
    if fault:
        path = dest / fault["file"]
        path.write_text(path.read_text().replace(fault["find"], fault["replace"]))
        label += f" + injected fault {fault['id']}"
    digest = hashlib.sha256()
    for f in sorted((dest / "minisnow").rglob("*.py")):
        digest.update(f.relative_to(dest).as_posix().encode())
        digest.update(f.read_bytes())
    return {"ref": ref, "label": label, "digest": digest.hexdigest()[:16], "path": str(dest)}


# ---------------------------------------------------------------- ci (full suite)
def full_ci(candidate_dir: Path) -> dict:
    quarantined = set()
    if QUARANTINE.exists():
        q = json.loads(QUARANTINE.read_text())
        quarantined = set(q.get("quarantined", [])) | set(q.get("demoted", []))
    with faults.workspace() as ws:
        shutil.rmtree(ws / "minisnow")
        shutil.copytree(candidate_dir / "minisnow", ws / "minisnow")
        results = faults.run_pytest(ws)
    failed = faults.failing(results)
    blocking = [t for t in failed if t not in quarantined]
    return {"tests": len(results), "failed": failed, "blocking_failures": blocking,
            "quarantined_failures": [t for t in failed if t in quarantined],
            "passed": not blocking and bool(results)}


# ---------------------------------------------------------------- deploy
def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Deployment:
    """A build running as its own process, like a service in a staging environment."""

    def __init__(self, build_dir: Path, name: str):
        self.port = _free_port()
        self.url = f"http://127.0.0.1:{self.port}"
        env = {**os.environ, "PYTHONPATH": str(build_dir)}
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "minisnow.api.server", "--port", str(self.port)],
            cwd=build_dir, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        self.name = name
        deadline = time.time() + 15
        while time.time() < deadline:
            try:
                with urllib.request.urlopen(self.url + "/health", timeout=1) as r:
                    self.health = json.loads(r.read())
                    return
            except (urllib.error.URLError, ConnectionError, OSError):
                time.sleep(0.1)
        self.stop()
        raise RuntimeError(f"{name} did not become healthy")

    def query(self, sql: str):
        req = urllib.request.Request(self.url + "/query", data=json.dumps({"sql": sql}).encode(),
                                     headers={"Content-Type": "application/json"}, method="POST")
        t0 = time.perf_counter()
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                status = r.status
                r.read()
        except urllib.error.HTTPError as err:
            status = err.code
        return status, (time.perf_counter() - t0) * 1000

    def stop(self):
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()


# ---------------------------------------------------------------- e2e on the deployed build
def e2e_against(url: str, out_dir: Path) -> dict:
    results_path = out_dir / "e2e_results.json"
    env = {**os.environ, "RVL_TARGET_URL": url, "RVL_RESULTS": str(results_path)}
    subprocess.run([sys.executable, "-m", "pytest", "-q", "tests/api/test_server_e2e.py"],
                   cwd=ROOT, env=env, capture_output=True, text=True, timeout=300)
    results = json.loads(results_path.read_text())["results"] if results_path.exists() else {}
    failed = faults.failing(results)
    return {"tests": len(results), "failed": failed, "passed": bool(results) and not failed}


# ---------------------------------------------------------------- canary
def canary(baseline: Deployment, candidate: Deployment, share: float = 0.2, requests: int = 300) -> dict:
    workload = json.loads(WORKLOAD.read_text())
    for customer in workload["customers"]:
        for stmt in customer["setup"]:
            for dep in (baseline, candidate):
                dep.query(stmt)
    queries = [q["sql"] for c in workload["customers"] for q in c["queries"]]
    rng = random.Random(42)
    samples = {"baseline": [], "candidate": []}
    for _ in range(requests):
        sql = rng.choice(queries)
        target = "candidate" if rng.random() < share else "baseline"
        dep = candidate if target == "candidate" else baseline
        samples[target].append(dep.query(sql))

    def summarize(rows):
        if not rows:
            return {"requests": 0, "error_rate": 0.0, "p95_ms": 0.0}
        lat = sorted(ms for _, ms in rows)
        errors = sum(1 for status, _ in rows if status != 200)
        return {"requests": len(rows), "error_rate": round(errors / len(rows), 4),
                "p95_ms": round(lat[int(0.95 * (len(lat) - 1))], 2)}

    base, cand = summarize(samples["baseline"]), summarize(samples["candidate"])
    return {"traffic_share": share, "baseline": base, "candidate": cand,
            "error_rate_delta": round(cand["error_rate"] - base["error_rate"], 4),
            "p95_ratio": round(cand["p95_ms"] / base["p95_ms"], 2) if base["p95_ms"] else 1.0}


# ---------------------------------------------------------------- the pipeline
def run_pipeline(baseline_ref: str, candidate_ref: str, out_dir: Path, fault_id: str = None,
                 skip_ci: bool = False, verbose: bool = True) -> dict:
    say = print if verbose else (lambda *a, **k: None)
    out_dir.mkdir(parents=True, exist_ok=True)
    builds = out_dir / "builds"
    if builds.exists():
        shutil.rmtree(builds)
    fault = faults.get_fault(fault_id) if fault_id else None
    pol = policy.release_policy()
    started = time.time()

    say(f"[1/7] build     baseline={baseline_ref} candidate={candidate_ref}"
        + (f" (+ fault {fault_id})" if fault_id else ""))
    base_build = build(baseline_ref, builds / "baseline")
    cand_build = build(candidate_ref, builds / "candidate", fault)

    cert = {
        "release_id": f"rc-{cand_build['digest'][:8]}",
        "created": time.strftime("%Y-%m-%d %H:%M:%S"),
        "repo_head": short_sha("HEAD"),
        "baseline": base_build, "candidate": cand_build,
        "policy_version": pol["version"], "evidence": {},
    }
    if skip_ci:
        say("[2/7] ci        skipped (--skip-ci)")
        cert["evidence"]["ci"] = {"skipped": True, "passed": False}
    else:
        say("[2/7] ci        full suite against the candidate ...")
        cert["evidence"]["ci"] = full_ci(Path(cand_build["path"]))
        say(f"                {cert['evidence']['ci']['tests']} tests, "
            f"blocking failures: {len(cert['evidence']['ci']['blocking_failures'])}")

    say("[3/7] deploy    starting baseline and candidate as separate processes")
    base_dep = Deployment(Path(base_build["path"]), "baseline")
    cand_dep = Deployment(Path(cand_build["path"]), "candidate")
    try:
        cert["evidence"]["deploy"] = {"candidate_url": cand_dep.url, "candidate_health": cand_dep.health}
        say("[4/7] e2e       end-to-end tests over HTTP against the deployed candidate")
        cert["evidence"]["e2e"] = e2e_against(cand_dep.url, out_dir)
        say(f"                {cert['evidence']['e2e']['tests']} tests, failed: {cert['evidence']['e2e']['failed']}")

        say("[5/7] replay    production workload on baseline vs candidate")
        b = replay.replay_build(Path(base_build["path"]), out_dir / "replay_baseline.json")
        c = replay.replay_build(Path(cand_build["path"]), out_dir / "replay_candidate.json")
        cert["evidence"]["replay"] = replay.compare(b, c, pol["blessing"]["perf_regression_threshold"])
        r = cert["evidence"]["replay"]
        say(f"                {r['queries']} queries: {r['correctness_diffs']} result diffs, "
            f"{r['new_errors']} new errors, {r['perf_regressions']} perf regressions")

        say("[6/7] canary    simulated canary: 20% of replayed traffic to the candidate")
        cert["evidence"]["canary"] = canary(base_dep, cand_dep)
        cn = cert["evidence"]["canary"]
        say(f"                error rate {cn['baseline']['error_rate']:.1%} -> {cn['candidate']['error_rate']:.1%}, "
            f"p95 ratio {cn['p95_ratio']}")
    finally:
        base_dep.stop()
        cand_dep.stop()

    from rvl.bless import evaluate
    cert["blessing"] = evaluate(cert)
    cert["seconds"] = round(time.time() - started, 1)
    (out_dir / "certificate.json").write_text(json.dumps(cert, indent=1))
    say(f"[7/7] bless     {cert['blessing']['verdict']}")
    for reason in cert["blessing"]["reasons"]:
        say(f"                - {reason}")
    say(f"\nCertificate: {rel(out_dir / 'certificate.json')}  ({cert['seconds']}s)")
    return cert


def default_baseline() -> str:
    """The previous release tag; else the previous commit; else HEAD itself."""
    tag = git("describe", "--tags", "--abbrev=0", "HEAD^", check=False).strip()
    if tag:
        return tag
    if git("rev-parse", "--verify", "--quiet", "HEAD~1", check=False).strip():
        return "HEAD~1"
    return "HEAD"


def main(args) -> None:
    baseline = args.baseline_ref or default_baseline()
    cert = run_pipeline(baseline, args.candidate_ref, ROOT / args.out, args.fault, args.skip_ci)
    if args.enforce and cert["blessing"]["verdict"] != "BLESSED":
        raise SystemExit(1)
