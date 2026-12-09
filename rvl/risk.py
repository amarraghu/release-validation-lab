"""Change risk scoring: decide how much verification a change deserves.

Not every change needs the same evidence. A typo fix in a low-criticality
function and an agent-written rewrite of partition pruning should not get the
same test budget, reviewers or rollout speed. The weights live in
policy/release_policy.toml so they can be tuned without code changes.

    python -m rvl risk --base origin/main --head HEAD
"""

import math

from rvl import collateral, integrity, policy

FRAMEWORK_PREFIXES = ("rvl/", "conftest.py", "tests/conftest.py", "pyproject.toml", "requirements.txt",
                      ".github/", "policy/")


def score_change(change, flags: list) -> dict:
    w = policy.release_policy()["risk"]["weights"]
    reasons = []
    score = 0.0
    source = [p for p in change.paths if p.startswith("minisnow/")]
    crits = {collateral.criticality_for_path(p) for p in source}
    for level in ("high", "medium", "low"):
        if level in crits:
            score += w[f"criticality_{level}"]
            reasons.append(f"touches {level}-criticality code (+{w[f'criticality_{level}']})")
            break
    lines = sum(change.files.get(p, 0) for p in change.paths)
    if lines:
        s = w["per_log2_lines"] * math.log2(1 + lines)
        score += s
        reasons.append(f"{lines} lines changed (+{s:.1f})")
    teams = {collateral.team_for_path(p) for p in source}
    if len(teams) > 1:
        s = w["per_extra_team"] * (len(teams) - 1)
        score += s
        reasons.append(f"spans {len(teams)} teams' code (+{s:.1f})")
    if change.author_kind == "agent":
        score += w["agent_authored"]
        reasons.append(f"agent-authored (+{w['agent_authored']})")
    test_teams = {collateral.team_for_test(p) for p in change.paths if p.startswith("tests/") and p.endswith(".py")}
    if teams & test_teams:
        score += w["tests_and_code_together"]
        reasons.append(f"edits code and its own tests together (+{w['tests_and_code_together']})")
    if flags:
        s = w["integrity_flag"] * len(flags)
        score += s
        reasons.append(f"{len(flags)} integrity flag(s) (+{s:.1f})")
    if any(p.startswith(FRAMEWORK_PREFIXES) for p in change.paths):
        score += w["framework_change"]
        reasons.append(f"changes the test harness, CI or policy (+{w['framework_change']})")
    tier, cfg = policy.tier_for_score(score)
    floor = policy.release_policy()["risk"].get("floors", {}).get("high_criticality_min_tier")
    order = ["low", "medium", "high"]
    if floor and "high" in crits and order.index(tier) < order.index(floor):
        tier, cfg = floor, policy.release_policy()["risk"]["tiers"][floor]
        reasons.append(f"high-criticality code never goes below the {floor} tier (policy floor)")
    return {"score": round(score, 2), "tier": tier, "ci_budget": cfg["ci_budget"],
            "review": cfg["review"], "rollout": cfg["rollout"], "reasons": reasons}


def render(result: dict) -> str:
    lines = [f"### Change risk: **{result['tier'].upper()}** (score {result['score']})", "",
             f"- CI budget: {result['ci_budget']:.0%} of the full suite's runtime",
             f"- Review: {result['review']}", f"- Rollout: {result['rollout']}", "", "Why:"]
    lines += [f"- {r}" for r in result["reasons"]] or ["- nothing notable"]
    return "\n".join(lines) + "\n"


def main(args) -> None:
    change, flags = integrity.check_change(args.base, args.head)
    result = score_change(change, flags)
    text = render(result)
    print(text)
    if args.summary:
        with open(args.summary, "a") as fh:
            fh.write(text + "\n")
    if args.github_output:
        with open(args.github_output, "a") as fh:
            fh.write(f"tier={result['tier']}\nbudget={result['ci_budget']}\nscore={result['score']}\n")
