"""Data carried through a factory run."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TypedDict


@dataclass
class Contract:
    goal: str
    context: str
    acceptance: list[str]
    areas: str
    non_goals: str
    shape: str  # "spec", "ticket" or "free"

    def is_usable(self) -> bool:
        return bool(self.goal.strip() or self.acceptance)


@dataclass
class Finding:
    severity: str
    title: str
    detail: str = ""
    file: str | None = None
    line: int | None = None


@dataclass
class Verdict:
    verdict: str  # "approve" or "changes_requested"
    summary: str = ""
    findings: list[Finding] = field(default_factory=list)

    @property
    def approved(self) -> bool:
        return self.verdict == "approve"


class RunState(TypedDict, total=False):
    issue_url: str
    repo: str
    project: str
    issue_number: int
    title: str
    body: str
    base: str
    branch: str
    worktree: str
    run_dir: str
    contract: dict
    round: int
    max_rounds: int
    findings: list[dict]
    verdict: str
    summary: str
    implement_summary: str
    pr_number: int
    pr_url: str
    draft: bool
    status: str
    error: str
    last_node: str
    failed_node: str
    gate: str
    gate_worktree: str
    ci: str
    ci_summary: str
    merge_reasons: list[str]
    merged: bool
    needs_human: dict
    post_merge: str
    post_merge_commit: str
    post_merge_error: str
