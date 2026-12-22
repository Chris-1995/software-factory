"""Deterministic report for a run that stops for a human.

The reasons and the summary come from the run state, not from a model. The same
report is stored in run.json, posted as the pull request comment and printed by
`factory why`.
"""
from __future__ import annotations

import re
from pathlib import Path


def build(state: dict, reasons: list[str], stats=None) -> dict:
    done = {
        "round": int(state.get("round", 0)),
        "max_rounds": int(state.get("max_rounds", 0)),
        "verdict": state.get("verdict") or "",
        "ci": state.get("ci") or "not run",
        "gate": state.get("gate") or "not run",
        "branch": state.get("branch") or "",
        "pr_url": state.get("pr_url") or "",
    }
    if stats is not None:
        done["changed_lines"] = stats.lines
        done["changed_files"] = len(stats.files)
    findings = [
        {
            "severity": item.get("severity") or "should_fix",
            "title": item.get("title") or "untitled",
            "file": item.get("file"),
            "line": item.get("line"),
        }
        for item in state.get("findings", [])
    ]
    report = {"reasons": list(reasons), "what_was_done": done, "open_findings": findings}
    if is_policy_stop({**state, "status": "needs_human", "findings": state.get("findings", []),
                       "needs_human": {"reasons": list(reasons)}}):
        report["kind"] = "policy"
    return report


def reasons_from_state(values: dict) -> list[str]:
    """Derive the stop reasons from the stored run state, also for older runs."""
    stored = values.get("needs_human") or {}
    if stored.get("reasons"):
        return [str(reason) for reason in stored["reasons"]]
    if values.get("error"):
        return [part.strip() for part in str(values["error"]).split(";") if part.strip()]
    reasons: list[str] = []
    if values.get("draft"):
        if int(values.get("round", 0)) >= int(values.get("max_rounds", 3)):
            reasons.append(
                f"round limit reached after {values.get('round')} rounds"
            )
        if values.get("verdict") and values.get("verdict") != "approve":
            reasons.append(f"review verdict is {values.get('verdict')}")
        reasons.append("the pull request is a draft")
        must_fix = [
            item
            for item in values.get("findings", [])
            if (item.get("severity") or "") == "must_fix"
        ]
        if must_fix:
            reasons.append(f"{len(must_fix)} must_fix finding(s) open")
    if values.get("ci") in {"failed", "missing", "timeout"}:
        reasons.append(values.get("ci_summary") or f"CI is {values.get('ci')}")
    if values.get("gate") not in {None, "", "passed", "skipped", "not run"}:
        reasons.append(f"gate is {values.get('gate')}")
    return reasons


_THRESHOLD_RE = re.compile(r"^\d+ (changed lines|files) exceed \d+$")


def is_policy_stop(values: dict) -> bool:
    """True when the only reasons are the auto-merge size thresholds.

    Review approved, CI is green, the gate passed and the pull request is ready;
    only `changed lines` or `files` exceed the configured limit. Such a stop can
    be merged with `factory merge` after a human looks at the diff.
    """
    if values.get("status") != "needs_human":
        return False
    if values.get("verdict") != "approve" or values.get("draft"):
        return False
    if values.get("ci") != "passed" or values.get("gate") not in {"passed", "skipped"}:
        return False
    reasons = reasons_from_state(values)
    return bool(reasons) and all(_THRESHOLD_RE.match(reason) for reason in reasons)


def _diff_stats(values: dict):
    try:
        from . import merge

        path = values.get("gate_worktree") or values.get("worktree")
        base = values.get("base")
        if path and base:
            return merge.diff_stats(Path(path), f"origin/{base}")
    except Exception:  # noqa: BLE001 - the report must not fail on a missing worktree
        return None
    return None


def load_report(values: dict) -> dict:
    """Return the stored report, or rebuild it deterministically from the state."""
    stored = values.get("needs_human")
    if isinstance(stored, dict) and stored.get("reasons"):
        report = dict(stored)
        if "kind" not in report and is_policy_stop(values):
            report["kind"] = "policy"
        return report
    reasons = reasons_from_state(values)
    stats = None if "changed_lines" in (stored or {}).get("what_was_done", {}) else _diff_stats(values)
    return build(values, reasons, stats)


def render(report: dict, heading: str = "Factory needs a human.") -> str:
    lines = [heading, "", "Reasons:"]
    reasons = report.get("reasons") or []
    lines += [f"- {reason}" for reason in reasons] or ["- not recorded"]
    done = report.get("what_was_done", {})
    kind = report.get("kind")
    if kind == "policy":
        lines += [
            "",
            "Policy stop: review approved, CI green and the gate passed; only the "
            "auto-merge size limits hold it back. Review the diff and merge with "
            "`bin/factory merge <thread>`.",
        ]
    lines += ["", "What was done:"]
    lines.append(f"- rounds: {done.get('round', 0)}/{done.get('max_rounds', 0)}")
    lines.append(f"- review verdict: {done.get('verdict') or 'none'}")
    lines.append(f"- CI: {done.get('ci') or 'not run'}")
    lines.append(f"- gate: {done.get('gate') or 'not run'}")
    if "changed_lines" in done:
        lines.append(
            f"- diff: {done.get('changed_lines')} changed lines in "
            f"{done.get('changed_files')} files"
        )
    if done.get("branch"):
        lines.append(f"- branch: {done['branch']}")
    findings = report.get("open_findings") or []
    lines += ["", "Open findings:"]
    if not findings:
        lines.append("- none")
    else:
        for finding in findings:
            where = finding.get("file") or ""
            if where and finding.get("line"):
                where += f":{finding['line']}"
            suffix = f" ({where})" if where else ""
            lines.append(
                f"- [{finding.get('severity')}] {finding.get('title')}{suffix}"
            )
    return "\n".join(lines) + "\n"
