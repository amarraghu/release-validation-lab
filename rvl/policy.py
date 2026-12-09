"""Load the policy files in policy/."""

import tomllib
from functools import lru_cache

from rvl.paths import RELEASE_POLICY, TEST_POLICY


@lru_cache(maxsize=1)
def release_policy() -> dict:
    return tomllib.loads(RELEASE_POLICY.read_text())


@lru_cache(maxsize=1)
def test_policy() -> dict:
    return tomllib.loads(TEST_POLICY.read_text())


def tier_for_score(score: float) -> tuple:
    tiers = release_policy()["risk"]["tiers"]
    for name in ("low", "medium", "high"):
        if score <= tiers[name]["max_score"]:
            return name, tiers[name]
    return "high", tiers["high"]
