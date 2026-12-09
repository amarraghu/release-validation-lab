"""Small helpers around git, used to describe a change (a diff between two refs)."""

import os
import re
import subprocess
from dataclasses import dataclass, field

from rvl.paths import ROOT

AGENT_PATTERNS = [
    r"\[bot\]", r"\bagent\b", r"co-authored-by:.*claude", r"co-authored-by:.*copilot",
    r"generated with", r"co-authored-by:.*codex",
]


def git(*args, check=True) -> str:
    proc = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)
    if check and proc.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {proc.stderr.strip()}")
    return proc.stdout


@dataclass
class Change:
    base: str
    head: str
    files: dict = field(default_factory=dict)  # path -> lines changed
    author_kind: str = "human"
    messages: str = ""

    @property
    def lines_changed(self) -> int:
        return sum(self.files.values())

    @property
    def paths(self) -> list:
        return sorted(self.files)


def describe_change(base: str, head: str = "HEAD") -> Change:
    """Files and line counts changed between base and head (three-dot: since they diverged)."""
    change = Change(base=base, head=head)
    out = git("diff", "--numstat", f"{base}...{head}")
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) != 3:
            continue
        added, removed, path = parts
        added = int(added) if added.isdigit() else 0
        removed = int(removed) if removed.isdigit() else 0
        if " => " in path:  # rename: keep the new name
            path = re.sub(r"\{.* => (.*)\}", r"\1", path).split(" => ")[-1]
        change.files[path] = added + removed
    change.messages = git("log", "--format=%an <%ae>%n%B", f"{base}..{head}", check=False)
    change.author_kind = detect_author_kind(change.messages)
    return change


def detect_author_kind(log_text: str) -> str:
    override = os.environ.get("RVL_AUTHOR_KIND")
    if override in ("human", "agent"):
        return override
    text = log_text.lower()
    return "agent" if any(re.search(p, text) for p in AGENT_PATTERNS) else "human"


def file_at(ref: str, path: str):
    """Contents of a file at a ref, or None if it does not exist there."""
    proc = subprocess.run(["git", "show", f"{ref}:{path}"], cwd=ROOT, capture_output=True, text=True)
    return proc.stdout if proc.returncode == 0 else None


def short_sha(ref: str = "HEAD") -> str:
    return git("rev-parse", "--short", ref, check=False).strip() or "unknown"
