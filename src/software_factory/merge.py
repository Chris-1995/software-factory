"""The auto-merge rule.

Automatic only when the change is small, touches no dangerous path, the review
approved, the gate passed and CI is green. Every condition is checked here, not
by a model.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from .worktree import git


@dataclass
class DiffStats:
    files: list[str] = field(default_factory=list)
    added: int = 0
    deleted: int = 0

    @property
    def lines(self) -> int:
        return self.added + self.deleted


@dataclass
class MergeDecision:
    allowed: bool
    reasons: list[str]


def diff_stats(worktree: Path, base_ref: str) -> DiffStats:
    raw = git(["diff", "--numstat", f"{base_ref}...HEAD"], cwd=worktree)
    stats = DiffStats()
    for line in raw.splitlines():
        parts = line.split("\t")
        if len(parts) != 3:
            continue
        added, deleted, path = parts
        stats.files.append(path)
        if added.isdigit():
            stats.added += int(added)
        if deleted.isdigit():
            stats.deleted += int(deleted)
    return stats


def _blocked(path: str, blocked_paths: list[str], blocked_files: list[str]) -> str | None:
    normalized = path.replace("\\", "/")
    for entry in blocked_paths:
        prefix = entry.strip("/")
        if normalized.startswith(prefix + "/") or f"/{prefix}/" in normalized:
            return entry
    name = normalized.rsplit("/", 1)[-1]
    if name in blocked_files:
        return name
    return None


def evaluate(
    stats: DiffStats,
    config,
    *,
    approved: bool,
    draft: bool,
    gate_ok: bool,
    ci_ok: bool,
) -> MergeDecision:
    reasons: list[str] = []
    if draft:
        reasons.append("the pull request is a draft")
    if not approved:
        reasons.append("the review did not approve")
    if not gate_ok:
        reasons.append("the gate did not pass")
    if not ci_ok:
        reasons.append("CI is not green")

    max_lines = int(config.get("merge", "max_lines", default=200))
    max_files = int(config.get("merge", "max_files", default=5))
    if stats.lines > max_lines:
        reasons.append(f"{stats.lines} changed lines exceed {max_lines}")
    if len(stats.files) > max_files:
        reasons.append(f"{len(stats.files)} files exceed {max_files}")

    blocked_paths = config.get("merge", "blocked_paths", default=[])
    blocked_files = config.get("merge", "blocked_files", default=[])
    for path in stats.files:
        hit = _blocked(path, blocked_paths, blocked_files)
        if hit:
            reasons.append(f"{path} touches a blocked path ({hit})")

    if not stats.files:
        reasons.append("the diff is empty")

    return MergeDecision(allowed=not reasons, reasons=reasons)
