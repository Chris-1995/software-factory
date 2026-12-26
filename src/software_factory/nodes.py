"""Graph nodes. Each one does one thing and returns only what changed."""
from __future__ import annotations

import json
from pathlib import Path

from . import gate as gate_mod
from . import (
    github,
    issue as issue_mod,
    merge,
    opencode,
    post_merge,
    report as report_mod,
    verdict as verdict_mod,
    worktree as wt,
)
from .config import PACKAGE_ROOT, load
from .models import RunState

PROMPT_DIR = Path(__file__).resolve().parent / "prompts"


def thread_id(repo: str, number: int) -> str:
    return f"{repo.replace('/', '__')}-{number}"


def run_dir_for(cfg, thread: str) -> Path:
    path = cfg.state_dir / "runs" / thread
    path.mkdir(parents=True, exist_ok=True)
    return path


def _save(run_dir: Path, state: dict) -> None:
    safe = {key: value for key, value in state.items() if isinstance(value, (str, int, float, bool, list, dict, type(None)))}
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "run.json").write_text(
        json.dumps(safe, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )


def _render(name: str, values: dict) -> str:
    text = (PROMPT_DIR / f"{name}.md").read_text(encoding="utf-8")
    for key, value in values.items():
        text = text.replace("{{" + key + "}}", str(value))
    return text


def _contract_text(state: RunState) -> str:
    contract = issue_mod.contract_from_dict(state.get("contract", {}))
    return issue_mod.render_contract(contract)


def _config(state: RunState):
    worktree = state.get("worktree")
    return load(repo=Path(worktree) if worktree else None, project=state.get("repo"))


def _build_note(cfg) -> str:
    if cfg.local_build:
        return (
            "Run the fast checks this repository documents: formatter check, linter, "
            "type check, and the tests that cover the change. Do not start a full build "
            "or a full test suite; CI owns that. If a check cannot run on this machine, "
            "say so instead of hiding it."
        )
    return (
        "This machine cannot build this repository, so CI owns the build. Run only the "
        "checks that work here without the missing toolchain, do not attempt the build, "
        "and say in your summary which checks you could not run. The factory feeds "
        "failing CI logs into the next round."
    )


def _head_of(path: str | None) -> str:
    if not path:
        return ""
    try:
        return wt.git(["rev-parse", "HEAD"], cwd=Path(path))
    except wt.WorktreeError:
        return ""


def _findings_text(findings: list[dict]) -> str:
    if not findings:
        return ""
    lines = ["## Findings from the previous round", ""]
    for item in findings:
        where = item.get("file") or ""
        if item.get("line"):
            where += f":{item['line']}"
        lines.append(f"- **{item.get('title', 'finding')}** ({where or 'no file'})")
        if item.get("detail"):
            lines.append(f"  {item['detail']}")
    return "\n".join(lines)


def _ahead_of_base(worktree: Path, base: str) -> bool:
    """True when HEAD carries commits that origin/<base> does not."""
    count = wt.git(["rev-list", "--count", f"origin/{base}..HEAD"], cwd=worktree)
    return int(count or 0) > 0


def _commit(worktree: Path, message: str) -> str | None:
    if not wt.git(["status", "--porcelain"], cwd=worktree).strip():
        return None
    wt.git(["add", "-A"], cwd=worktree)
    wt.git(
        [
            "-c",
            "user.name=Software Factory",
            "-c",
            "user.email=software-factory@localhost",
            "commit",
            "-m",
            message,
        ],
        cwd=worktree,
    )
    return wt.git(["rev-parse", "HEAD"], cwd=worktree)


def _push(worktree: Path, branch: str) -> None:
    try:
        wt.git(["push", "-u", "origin", branch], cwd=worktree, timeout=600)
    except wt.WorktreeError:
        wt.git(["push", "--force-with-lease", "-u", "origin", branch], cwd=worktree, timeout=600)


def _pr_body(state: RunState, cfg) -> Path:
    summary = (
        state.get("implement_summary")
        or state.get("summary")
        or f"Implements #{state.get('issue_number')}."
    )
    changes = wt.git(
        ["log", "--oneline", f"origin/{state['base']}..HEAD"], cwd=Path(state["worktree"])
    )
    findings = ""
    if state.get("findings"):
        findings = "\n## Open findings\n\n" + "\n".join(
            f"- {item.get('title')}" for item in state["findings"]
        )
    template = (PACKAGE_ROOT / "templates" / "pr.md").read_text(encoding="utf-8")
    body = (
        template.replace("{{summary}}", summary)
        .replace("{{changes}}", changes or "See the commits on this branch.")
        .replace("{{tests}}", "CI runs on this pull request. The reviewer and the gate ran before the merge decision.")
        .replace("{{issue}}", str(state.get("issue_number")))
        .replace("{{risks}}", "Squash merge; revert with one commit on the default branch.")
        .replace("{{findings}}", findings)
    )
    path = Path(state["run_dir"]) / "pr-body.md"
    path.write_text(body, encoding="utf-8")
    return path


def _set_issue_status(repo: str, number: int, name: str) -> None:
    """Best-effort issue status; a repository without it must not fail the run."""
    try:
        github.set_issue_status(repo, number, name)
    except github.GhError:
        pass


def load_issue(state: RunState) -> dict:
    cfg = load()
    try:
        item = github.issue(state["issue_url"])
    except github.GhError as exc:
        return {"status": "failed", "error": f"cannot read issue: {exc}"}

    if item.state.upper() != "OPEN":
        return {"status": "failed", "error": f"issue is {item.state.lower()}"}

    try:
        contract = issue_mod.parse_issue(item.body)
    except issue_mod.ContractError as exc:
        return {"status": "invalid_issue", "error": str(exc)}

    thread = thread_id(item.repo, item.number)
    run_dir = run_dir_for(cfg, thread)
    state = {
        "issue_url": item.url,
        "repo": item.repo,
        "issue_number": item.number,
        "title": item.title,
        "body": item.body,
        "base": "",
        "contract": issue_mod.contract_to_dict(contract),
        "round": 0,
        "max_rounds": cfg.max_rounds,
        "run_dir": str(run_dir),
        "status": "issue_loaded",
        "error": "",
    }
    _save(run_dir, state)
    return state


def prepare(state: RunState) -> dict:
    cfg = load()
    try:
        base = github.default_branch(state["repo"])
        workspace = wt.RepoWorkspace(
            cfg.workspaces, state["repo"], github.clone_url(state["repo"])
        )
        workspace.ensure()
        slug = wt.slugify(state["title"])
        branch = f"factory/{state['issue_number']}-{slug}"
        worktree = workspace.add(state["issue_number"], slug, branch, base)
        checkout = workspace.main_checkout(base)
        from .kb import registry

        project = registry.register(state["repo"].split("/")[-1], state["repo"], checkout)
    except (github.GhError, wt.WorktreeError, OSError) as exc:
        return {"status": "failed", "error": f"cannot prepare workspace: {exc}"}

    _set_issue_status(state["repo"], state["issue_number"], "In progress")
    updates = {
        "base": base,
        "branch": branch,
        "worktree": str(worktree),
        "project": project,
        "status": "ready",
    }
    _save(Path(state["run_dir"]), {**state, **updates})
    return updates


def implement(state: RunState) -> dict:
    cfg = _config(state)
    round_number = int(state.get("round", 0))
    prompt = _render(
        "implement",
        {
            "repo": state["repo"],
            "number": state["issue_number"],
            "title": state["title"],
            "branch": state["branch"],
            "round": round_number + 1,
            "max_rounds": state["max_rounds"],
            "contract": _contract_text(state),
            "body": state["body"],
            "findings": _findings_text(state.get("findings", [])),
            "build": _build_note(cfg),
            "learnings_path": str(PACKAGE_ROOT / "docs" / "learnings.md"),
        },
    )
    result = opencode.run(
        role="implement",
        prompt=prompt,
        cwd=Path(state["worktree"]),
        model=str(cfg.get("models", "implementer")),
        run_dir=Path(state["run_dir"]),
        timeout_minutes=cfg.timeout_minutes,
        binary=str(cfg.get("opencode", "binary", default="opencode")),
        standalone=bool(cfg.get("opencode", "standalone", default=True)),
        retries=int(cfg.get("opencode", "retries", default=1)),
        retry_delay=float(cfg.get("opencode", "retry_delay_seconds", default=2.0)),
    )
    if not result.ok:
        return {"status": "failed", "error": f"implementation failed: {result.error or result.exit_code}"}

    message = f"Implement #{state['issue_number']}: {state['title']}"
    if round_number:
        message = f"Address findings for #{state['issue_number']} (round {round_number + 1})"
    try:
        commit = _commit(Path(state["worktree"]), message)
    except wt.WorktreeError as exc:
        return {"status": "failed", "error": f"cannot commit: {exc}"}
    if commit is None and round_number == 0:
        if not _ahead_of_base(Path(state["worktree"]), state["base"]):
            return {"status": "failed", "error": "the agent changed nothing"}

    updates = {"status": "implemented"}
    summary = result.output.strip()
    if summary:
        updates["implement_summary"] = summary
    _save(Path(state["run_dir"]), {**state, **updates})
    return updates


def _existing_verdict(review_path: Path, head_path: Path, head: str):
    """Reuse a verdict left behind by an interrupted review of the same commit.

    A restart between the agent writing review-<n>.json and the node saving its
    state otherwise re-runs the review on the same commit, and review verdicts are
    not deterministic.
    """
    if not review_path.exists() or not head or not head_path.exists():
        return None
    try:
        if head_path.read_text(encoding="utf-8").strip() != head:
            return None
        return verdict_mod.load(review_path)
    except (OSError, verdict_mod.VerdictError):
        return None


def review(state: RunState) -> dict:
    cfg = _config(state)
    round_number = int(state.get("round", 0)) + 1
    run_dir = Path(state["run_dir"])
    review_path = run_dir / f"review-{round_number}.json"
    head_path = run_dir / f"review-{round_number}.head"
    head = _head_of(state["worktree"])
    verdict = _existing_verdict(review_path, head_path, head)
    if verdict is None:
        head_path.write_text(head + "\n", encoding="utf-8")
        prompt = _render(
            "review",
            {
                "repo": state["repo"],
                "number": state["issue_number"],
                "title": state["title"],
                "base": state["base"],
                "project": state.get("project", ""),
                "round": round_number,
                "max_rounds": state["max_rounds"],
                "contract": _contract_text(state),
                "review_path": str(review_path),
                "learnings_path": str(PACKAGE_ROOT / "docs" / "learnings.md"),
            },
        )
        result = opencode.run(
            role="review",
            prompt=prompt,
            cwd=Path(state["worktree"]),
            model=str(cfg.get("models", "reviewer")),
            run_dir=run_dir,
            timeout_minutes=cfg.timeout_minutes,
            binary=str(cfg.get("opencode", "binary", default="opencode")),
            standalone=bool(cfg.get("opencode", "standalone", default=True)),
            retries=int(cfg.get("opencode", "retries", default=1)),
            retry_delay=float(cfg.get("opencode", "retry_delay_seconds", default=2.0)),
        )
        if not result.ok:
            return {"status": "failed", "error": f"review failed: {result.error or result.exit_code}"}

        try:
            verdict = verdict_mod.load(review_path)
        except verdict_mod.VerdictError as exc:
            verdict = verdict_mod.Verdict(
                verdict="changes_requested",
                summary="The reviewer produced no readable verdict.",
                findings=[
                    verdict_mod.Finding(
                        severity="must_fix",
                        title="review verdict missing or invalid",
                        detail=str(exc),
                    )
                ],
            )
    updates = {
        "round": round_number,
        "verdict": verdict.verdict,
        "summary": verdict.summary,
        "findings": [
            {
                "severity": finding.severity,
                "title": finding.title,
                "detail": finding.detail,
                "file": finding.file,
                "line": finding.line,
            }
            for finding in verdict.findings
        ],
        "status": "reviewed",
    }
    _save(run_dir, {**state, **updates})
    return updates


def open_pr(state: RunState) -> dict:
    worktree = Path(state["worktree"])
    draft = state.get("verdict") != "approve"
    try:
        _commit(worktree, f"Finalize #{state['issue_number']}")
        _push(worktree, state["branch"])
        body = _pr_body({**state, "draft": draft}, _config(state))
        existing = github.pr_for_branch(state["repo"], state["branch"])
        if existing:
            github.edit_pr_body(state["repo"], existing["number"], body)
            if not draft:
                github.mark_ready(state["repo"], existing["number"])
            number, url = existing["number"], existing["url"]
        else:
            url = github.create_pr(
                repo=state["repo"],
                head=state["branch"],
                base=state["base"],
                title=state["title"],
                body_file=body,
                draft=draft,
            )
            number = int(url.rstrip("/").split("/")[-1])
    except (github.GhError, wt.WorktreeError, OSError) as exc:
        return {"status": "failed", "error": f"cannot open pull request: {exc}"}

    _set_issue_status(state["repo"], state["issue_number"], "In review")
    updates = {"pr_number": number, "pr_url": url, "draft": draft, "status": "pr_open"}
    _save(Path(state["run_dir"]), {**state, **updates})
    return updates


def check_ci(state: RunState) -> dict:
    cfg = _config(state)
    run_dir = Path(state["run_dir"])
    pr_number = int(state.get("pr_number", 0))
    if not pr_number:
        return {"status": "failed", "error": "no pull request to check"}
    if not bool(cfg.get("merge", "require_ci", default=True)):
        updates = {"ci": "skipped", "ci_summary": "", "status": "checks_skipped"}
        _save(run_dir, {**state, **updates})
        return updates

    timeout = int(cfg.get("merge", "ci_timeout_minutes", default=30))
    head = _head_of(state.get("worktree"))
    ci_ok, items = github.wait_for_checks(state["repo"], pr_number, timeout, head=head)
    if ci_ok:
        updates = {"ci": "passed", "ci_summary": "", "status": "checks_passed"}
        _save(run_dir, {**state, **updates})
        return updates

    names = ", ".join(
        f"{item.get('name')}={item.get('bucket')}" for item in items
    ) or "no checks reported"
    if not items:
        mergeable, _ = github.wait_for_merge_state(state["repo"], pr_number)
        if mergeable == "CONFLICTING":
            updates = {
                "ci": "conflict",
                "ci_summary": (
                    f"PR conflicts with {state.get('base', 'main')}: merge it into the "
                    "branch, resolve and push"
                ),
                "status": "checks_conflict",
            }
        else:
            updates = {
                "ci": "missing",
                "ci_summary": "CI has no checks",
                "status": "checks_missing",
            }
        _save(run_dir, {**state, **updates})
        return updates

    failing = [item for item in items if item.get("bucket") in {"fail", "cancel"}]
    if not failing:
        updates = {
            "ci": "timeout",
            "ci_summary": f"CI did not finish in time: {names}",
            "status": "checks_pending",
        }
        _save(run_dir, {**state, **updates})
        return updates

    logs = github.failure_logs(state["repo"], failing)
    detail = f"Failing checks: {names}."
    if logs:
        detail += "\n\n" + logs
    finding = {
        "severity": "must_fix",
        "title": f"CI is not green: {names}",
        "detail": detail,
        "file": None,
        "line": None,
    }
    updates = {
        "ci": "failed",
        "ci_summary": f"CI is not green: {names}",
        "findings": list(state.get("findings", [])) + [finding],
        "status": "checks_failed",
    }
    _save(run_dir, {**state, **updates})
    return updates


def gate(state: RunState) -> dict:
    cfg = _config(state)
    run_dir = Path(state["run_dir"])
    contract = _contract_text(state)
    intent = run_dir / "gate-intent.md"
    intent.write_text(
        f"# Intent\n\n{state['title']}\n\n{contract}\n\n## Issue\n\n{state['body']}\n",
        encoding="utf-8",
    )
    try:
        workspace = wt.RepoWorkspace(
            cfg.workspaces, state["repo"], github.clone_url(state["repo"])
        )
        gate_worktree = workspace.gate_checkout(state["branch"], state["base"])
    except (github.GhError, wt.WorktreeError, OSError) as exc:
        return {"status": "failed", "error": f"cannot prepare gate checkout: {exc}"}

    if state.get("draft") or not state.get("pr_number"):
        reason = "no ready pull request (draft or missing PR number)"
        (run_dir / "gate.log").write_text(f"gate skipped: {reason}\n", encoding="utf-8")
        updates = {
            "gate": "skipped",
            "gate_skip_reason": reason,
            "gate_worktree": str(gate_worktree),
            "status": "gated",
        }
        _save(run_dir, {**state, **updates})
        return updates

    try:
        stats = merge.diff_stats(gate_worktree, f"origin/{state['base']}")
        small = gate_mod.skip_reason(stats, cfg)
    except Exception:  # noqa: BLE001 - im Zweifel laeuft die Pruefung
        small = None
    if small:
        (run_dir / "gate.log").write_text(f"gate skipped: {small}\n", encoding="utf-8")
        updates = {
            "gate": "skipped",
            "gate_skip_reason": small,
            "gate_worktree": str(gate_worktree),
            "status": "gated",
        }
        _save(run_dir, {**state, **updates})
        return updates

    before = wt.git(["rev-parse", "HEAD"], cwd=gate_worktree)
    result = gate_mod.run_gate(gate_worktree, intent, cfg, run_dir / "gate.log")
    after = wt.git(["rev-parse", "HEAD"], cwd=gate_worktree)
    if after != before:
        try:
            wt.git(
                ["push", "origin", f"HEAD:refs/heads/{state['branch']}"],
                cwd=gate_worktree,
                timeout=600,
            )
        except wt.WorktreeError:
            pass
    updates = {
        "gate": result.status,
        "gate_worktree": str(gate_worktree),
        "status": "gated",
    }
    _save(run_dir, {**state, **updates})
    return updates


def _sync_branch(worktree: Path, base: str, branch: str) -> tuple[str, str]:
    """Merge origin/<base> into the branch when it is behind.

    Returns ("current", ""), ("merged", head), ("conflict", text) or
    ("failed", text). Strict branch protection rejects a merge of a branch that
    is behind the base branch, so the factory catches up before the merge.
    """
    try:
        wt.git(
            ["fetch", "origin", f"+refs/heads/{base}:refs/remotes/origin/{base}"],
            cwd=worktree,
            timeout=600,
        )
        try:
            wt.git(["merge-base", "--is-ancestor", f"origin/{base}", "HEAD"], cwd=worktree)
            return "current", ""
        except wt.WorktreeError:
            pass
        try:
            wt.git(
                [
                    "-c",
                    "user.name=Software Factory",
                    "-c",
                    "user.email=software-factory@localhost",
                    "merge",
                    "--no-edit",
                    f"origin/{base}",
                ],
                cwd=worktree,
                timeout=600,
            )
        except wt.WorktreeError:
            try:
                wt.git(["merge", "--abort"], cwd=worktree)
            except wt.WorktreeError:
                pass
            return "conflict", (
                f"branch conflicts with origin/{base}: merge {base} into the branch, "
                "resolve the conflicts and push"
            )
        wt.git(["push", "origin", f"HEAD:refs/heads/{branch}"], cwd=worktree, timeout=600)
        head = wt.git(["rev-parse", "HEAD"], cwd=worktree)
        return "merged", head
    except wt.WorktreeError as exc:
        return "failed", str(exc)


def decide(state: RunState) -> dict:
    cfg = _config(state)
    run_dir = Path(state["run_dir"])
    pr_number = int(state.get("pr_number", 0))

    worktree = Path(state.get("gate_worktree") or state.get("worktree") or ".")

    def stats_best_effort():
        try:
            return merge.diff_stats(worktree, f"origin/{state['base']}")
        except Exception:  # noqa: BLE001 - the report must not hide the real reason
            return None

    def stop(reasons) -> dict:
        if isinstance(reasons, str):
            reasons = [reasons]
        reasons = [str(reason) for reason in reasons]
        report = report_mod.build(state, reasons, stats_best_effort())
        if pr_number:
            try:
                github.comment(state["repo"], pr_number, report_mod.render(report))
                github.add_label(state["repo"], pr_number, "factory:needs-human")
            except github.GhError:
                pass
        updates = {
            "status": "needs_human",
            "error": "; ".join(reasons),
            "merged": False,
            "needs_human": report,
        }
        _save(run_dir, {**state, **updates})
        return updates

    if state.get("draft"):
        reasons = []
        if int(state.get("round", 0)) >= int(state.get("max_rounds", 3)):
            reasons.append(
                f"round limit reached after {state.get('round')} rounds"
            )
        if state.get("verdict") and state.get("verdict") != "approve":
            reasons.append(f"review verdict is {state.get('verdict')}")
        reasons.append("the pull request is a draft")
        must_fix = [
            item
            for item in state.get("findings", [])
            if (item.get("severity") or "") == "must_fix"
        ]
        if must_fix:
            reasons.append(f"{len(must_fix)} must_fix finding(s) open")
        return stop(reasons)

    if state.get("ci") in {"failed", "missing", "timeout", "conflict"}:
        return stop(state.get("ci_summary") or f"CI is {state.get('ci')}")

    if state.get("gate") not in {"passed", "skipped"}:
        if state.get("gate") == "parked":
            return stop("gate is parked; inspect with `no-mistakes axi status` and answer it")
        return stop(f"gate is {state.get('gate', 'unknown')}")

    sync_state, sync_detail = _sync_branch(worktree, state["base"], state["branch"])
    if sync_state == "conflict":
        return stop(sync_detail)
    if sync_state == "failed":
        return stop(f"cannot sync {state['base']}: {sync_detail}")

    ci_ok = True
    if bool(cfg.get("merge", "require_ci", default=True)) and pr_number:
        head = _head_of(state.get("gate_worktree") or state.get("worktree"))
        ci_ok, checks = github.wait_for_checks(
            state["repo"],
            pr_number,
            int(cfg.get("merge", "ci_timeout_minutes", default=30)),
            head=head,
        )
        if not ci_ok:
            return stop("CI is not green: " + ", ".join(
                f"{item.get('name')}={item.get('bucket')}" for item in checks
            ))

    stats = merge.diff_stats(
        Path(state.get("gate_worktree") or state["worktree"]), f"origin/{state['base']}"
    )
    decision = merge.evaluate(
        stats,
        cfg,
        approved=state.get("verdict") == "approve",
        draft=bool(state.get("draft")),
        gate_ok=state.get("gate") in {"passed", "skipped"},
        ci_ok=ci_ok,
    )
    if not decision.allowed:
        return stop(decision.reasons)

    try:
        github.merge_pr(state["repo"], pr_number)
    except github.GhError as exc:
        return stop(f"merge failed: {exc}")

    try:
        workspace = wt.RepoWorkspace(
            cfg.workspaces, state["repo"], github.clone_url(state["repo"])
        )
        workspace.remove(Path(state["worktree"]))
        if state.get("gate_worktree"):
            workspace.remove(Path(state["gate_worktree"]))
    except wt.WorktreeError:
        pass

    deploy = post_merge.run(cfg, state["repo"], state.get("base", "main"))
    updates = {
        "status": "merged",
        "merged": True,
        "merge_reasons": [],
        "post_merge": deploy.get("status", "skipped"),
        "post_merge_commit": deploy.get("commit", ""),
        "post_merge_error": deploy.get("error", ""),
    }
    if deploy.get("status") == "failed":
        updates["error"] = f"post-merge failed: {deploy.get('error', 'unknown error')}"
    _save(run_dir, {**state, **updates})
    return updates
