"""Thin wrapper around the GitHub CLI.

Every GitHub operation goes through `gh`, which is authenticated once on the
machine. No token is stored in this repository.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

ISSUE_URL = re.compile(r"^https?://github\.com/([^/]+)/([^/]+)/issues/(\d+)")


class GhError(RuntimeError):
    pass


def parse_issue_url(url: str) -> tuple[str, int]:
    match = ISSUE_URL.match(url.strip())
    if not match:
        raise GhError(f"not a GitHub issue URL: {url}")
    owner, name, number = match.groups()
    return f"{owner}/{name}", int(number)


def _run(args: list[str], timeout: int = 120, cwd: Path | None = None) -> str:
    try:
        proc = subprocess.run(
            args,
            cwd=str(cwd) if cwd else None,
            capture_output=True,
            text=True,
            timeout=timeout,
            env={"GIT_TERMINAL_PROMPT": "0", **os.environ},
        )
    except FileNotFoundError as exc:
        raise GhError("gh is not installed") from exc
    except subprocess.TimeoutExpired as exc:
        raise GhError(f"gh timed out after {timeout}s: {' '.join(args[:4])}") from exc
    if proc.returncode != 0:
        raise GhError((proc.stderr or proc.stdout or "gh failed").strip())
    return proc.stdout


@dataclass
class Issue:
    url: str
    repo: str
    number: int
    title: str
    body: str
    state: str


def issue(url: str) -> Issue:
    repo, _ = parse_issue_url(url)
    data = json.loads(
        _run(
            [
                "gh",
                "issue",
                "view",
                url,
                "--json",
                "number,title,body,url,state",
            ]
        )
    )
    return Issue(
        url=data["url"],
        repo=repo,
        number=int(data["number"]),
        title=data["title"],
        body=data.get("body") or "",
        state=data.get("state", "OPEN"),
    )


def default_branch(repo: str) -> str:
    out = _run(
        [
            "gh",
            "repo",
            "view",
            repo,
            "--json",
            "defaultBranchRef",
            "--jq",
            ".defaultBranchRef.name",
        ]
    )
    return out.strip() or "main"


def clone_url(repo: str) -> str:
    return f"https://github.com/{repo}.git"


def pr_for_branch(repo: str, branch: str) -> dict | None:
    out = _run(
        [
            "gh",
            "pr",
            "list",
            "--repo",
            repo,
            "--head",
            branch,
            "--state",
            "all",
            "--json",
            "number,url,state,isDraft",
        ]
    )
    items = json.loads(out)
    return items[0] if items else None


def create_pr(
    repo: str,
    head: str,
    base: str,
    title: str,
    body_file: Path,
    draft: bool = False,
) -> str:
    args = [
        "gh",
        "pr",
        "create",
        "--repo",
        repo,
        "--head",
        head,
        "--base",
        base,
        "--title",
        title,
        "--body-file",
        str(body_file),
    ]
    if draft:
        args.append("--draft")
    return _run(args).strip()


def edit_pr_body(repo: str, number: int, body_file: Path) -> None:
    # `gh pr edit` fetches projectCards over GraphQL and fails on deprecated
    # classic projects, so update the body through the REST API.
    _run(
        [
            "gh",
            "api",
            "-X",
            "PATCH",
            f"repos/{repo}/pulls/{number}",
            "-F",
            f"body=@{body_file}",
        ]
    )


def mark_ready(repo: str, number: int) -> None:
    try:
        _run(["gh", "pr", "ready", str(number), "--repo", repo])
    except GhError:
        # A pull request that is already ready makes gh exit non-zero.
        pass


def merge_pr(repo: str, number: int) -> None:
    _run(
        [
            "gh",
            "pr",
            "merge",
            str(number),
            "--repo",
            repo,
            "--squash",
            "--delete-branch",
        ],
        timeout=180,
    )


def comment(repo: str, number: int, body: str) -> None:
    _run(["gh", "pr", "comment", str(number), "--repo", repo, "--body", body])


def add_label(repo: str, number: int, label: str) -> None:
    """Add a label to an issue or pull request, creating the label when it is missing.

    `gh pr edit --add-label` fails on repositories with the deprecated Projects classic
    field and when the label does not exist yet, so the REST API is used instead.
    """
    try:
        _run(
            [
                "gh", "api", "-X", "POST", f"repos/{repo}/labels",
                "-f", f"name={label}", "-f", "color=fbca04", "--silent",
            ]
        )
    except GhError:
        # The label already exists.
        pass
    try:
        _run(
            [
                "gh", "api", "-X", "POST",
                f"repos/{repo}/issues/{number}/labels",
                "-f", f"labels[]={label}", "--silent",
            ]
        )
    except GhError:
        # A missing label must not fail a run.
        pass


def set_issue_status(repo: str, number: int, status_name: str) -> bool:
    """Move a GitHub issue to a planning status such as "In progress".

    Looks the status up by name on the repository first, so a repository without
    planning status fields or with another vocabulary is left untouched.
    """
    owner, name = repo.split("/", 1)
    query = """
    query($owner: String!, $name: String!, $number: Int!) {
      repository(owner: $owner, name: $name) {
        issue(number: $number) { id status { name } }
        planningStatuses(first: 50) { nodes { id name } }
      }
    }
    """
    out = _run(
        [
            "gh",
            "api",
            "graphql",
            "-f",
            f"query={query}",
            "-f",
            f"owner={owner}",
            "-f",
            f"name={name}",
            "-F",
            f"number={number}",
        ]
    )
    data = json.loads(out)["data"]["repository"]
    issue = data.get("issue") or {}
    issue_id = issue.get("id")
    wanted = status_name.strip().casefold()
    statuses = (data.get("planningStatuses") or {}).get("nodes") or []
    status_id = next(
        (
            item.get("id")
            for item in statuses
            if str(item.get("name", "")).strip().casefold() == wanted
        ),
        None,
    )
    if not issue_id or not status_id:
        return False
    mutation = """
    mutation($issueId: ID!, $statusId: ID!) {
      setIssueStatus(input: {issueId: $issueId, statusId: $statusId}) {
        issue { number status { name } }
      }
    }
    """
    _run(
        [
            "gh",
            "api",
            "graphql",
            "-f",
            f"query={mutation}",
            "-f",
            f"issueId={issue_id}",
            "-f",
            f"statusId={status_id}",
        ]
    )
    return True


def _bucket(item: dict) -> str:
    conclusion = str(item.get("conclusion") or "").upper()
    state = str(item.get("state") or "").upper()
    if conclusion in {"SUCCESS", "NEUTRAL", "SKIPPED"} or state == "SUCCESS":
        return "pass"
    if conclusion in {"FAILURE", "TIMED_OUT", "ACTION_REQUIRED", "STARTUP_FAILURE"} or state in {"FAILURE", "ERROR"}:
        return "fail"
    if conclusion == "CANCELLED" or state == "CANCELLED":
        return "cancel"
    return "pending"


def _run_id(url: str) -> str:
    match = re.search(r"/actions/runs/(\d+)", url or "")
    return match.group(1) if match else ""


def checks(repo: str, number: int) -> list[dict]:
    # `gh pr checks --json` does not exist in every gh release (2.46 has no
    # --json), so read the rollup through `gh pr view`.
    try:
        out = _run(
            [
                "gh",
                "pr",
                "view",
                str(number),
                "--repo",
                repo,
                "--json",
                "statusCheckRollup",
            ],
            timeout=60,
        )
    except GhError:
        return []
    try:
        data = json.loads(out or "{}")
    except json.JSONDecodeError:
        return []
    result = []
    for item in data.get("statusCheckRollup") or []:
        details = item.get("detailsUrl") or item.get("targetUrl") or ""
        result.append(
            {
                "name": item.get("name") or item.get("context") or "",
                "state": item.get("state") or item.get("status") or item.get("conclusion") or "",
                "bucket": _bucket(item),
                "run_id": _run_id(details),
            }
        )
    return result


def failure_logs(repo: str, items: list[dict], limit: int = 12000) -> str:
    """Return the failing check logs, truncated so the implementer prompt stays small."""
    run_ids: list[str] = []
    for item in items:
        if item.get("bucket") not in {"fail", "cancel"}:
            continue
        run_id = item.get("run_id") or ""
        if run_id and run_id not in run_ids:
            run_ids.append(run_id)
    parts: list[str] = []
    for run_id in run_ids:
        try:
            out = _run(
                ["gh", "run", "view", run_id, "--repo", repo, "--log-failed"],
                timeout=120,
            )
        except GhError as exc:
            out = f"could not read logs for run {run_id}: {exc}"
        parts.append(out.strip())
    text = "\n\n".join(part for part in parts if part)
    if len(text) > limit:
        text = text[-limit:]
    return text


def pr_head(repo: str, number: int) -> str:
    try:
        out = _run(
            [
                "gh",
                "pr",
                "view",
                str(number),
                "--repo",
                repo,
                "--json",
                "headRefOid",
                "--jq",
                ".headRefOid",
            ],
            timeout=60,
        )
    except GhError:
        return ""
    return out.strip()


def pr_merge_state(repo: str, number: int) -> tuple[str, str]:
    """Return (mergeable, mergeStateStatus) for a pull request, or empty strings."""
    try:
        out = _run(
            [
                "gh",
                "pr",
                "view",
                str(number),
                "--repo",
                repo,
                "--json",
                "mergeable,mergeStateStatus",
            ],
            timeout=60,
        )
    except GhError:
        return "", ""
    try:
        data = json.loads(out or "{}")
    except json.JSONDecodeError:
        return "", ""
    return str(data.get("mergeable") or ""), str(data.get("mergeStateStatus") or "")


def wait_for_merge_state(
    repo: str, number: int, timeout_seconds: float = 60, interval: float = 3
) -> tuple[str, str]:
    """Poll until GitHub has computed the merge state, not UNKNOWN.

    Right after a push GitHub reports mergeable=UNKNOWN while it recomputes. Acting on
    that stale state makes a healthy pull request look conflicting (or look like it has
    no checks), so callers wait for a definite answer first.
    """
    deadline = time.time() + timeout_seconds
    while True:
        mergeable, status = pr_merge_state(repo, number)
        if mergeable not in ("", "UNKNOWN"):
            return mergeable, status
        if time.time() >= deadline:
            return mergeable, status
        time.sleep(interval)


def wait_for_checks(
    repo: str, number: int, timeout_minutes: int, head: str | None = None
) -> tuple[bool, list[dict]]:
    """Poll the PR checks until green, failed, or the timeout is spent."""
    import time

    deadline = time.monotonic() + timeout_minutes * 60
    if head:
        while time.monotonic() < deadline:
            current = pr_head(repo, number)
            if not current or current == head:
                break
            time.sleep(5)
    last: list[dict] = []
    empty_polls = 0
    while time.monotonic() < deadline:
        last = checks(repo, number)
        if not last:
            empty_polls += 1
            if empty_polls >= 3:
                return False, []
        else:
            empty_polls = 0
            buckets = {item.get("bucket") for item in last}
            if buckets <= {"pass", "skipping"}:
                return True, last
            if buckets & {"fail", "cancel"}:
                return False, last
        time.sleep(20)
    return False, last
