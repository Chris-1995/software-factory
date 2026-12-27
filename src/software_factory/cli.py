"""Command line entry point."""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

from .config import PACKAGE_ROOT, load
from .graph import build
from .models import RunState
from .slots import SlotLimiter
from . import doctor, github, post_merge, report as report_mod
from . import nodes as nodes_mod
from . import worktree as wt

ISSUE_URL = re.compile(r"^https?://github\.com/([^/]+)/([^/]+)/issues/(\d+)")


def thread_from_url(url: str) -> str:
    match = ISSUE_URL.match(url.strip())
    if not match:
        raise SystemExit(f"not a GitHub issue URL: {url}")
    owner, name, number = match.groups()
    return f"{owner}__{name}-{number}"


def _checkpointer(cfg):
    cfg.state_dir.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(cfg.state_dir / "checkpoints.sqlite", check_same_thread=False)
    from langgraph.checkpoint.sqlite import SqliteSaver

    return SqliteSaver(conn)


def _print_result(values: dict) -> None:
    print(f"status: {values.get('status', 'unknown')}")
    if values.get("pr_url"):
        print(f"pull request: {values['pr_url']}")
    if values.get("error"):
        print(f"note: {values['error']}")
    if values.get("post_merge") and values.get("post_merge") != "skipped":
        line = f"post-merge: {values.get('post_merge')}"
        if values.get("post_merge_commit"):
            line += f" {values['post_merge_commit']}"
        print(line)


def _result_code(result: dict) -> int:
    if result.get("post_merge_error"):
        return 1
    return 0 if result.get("status") in {"merged", "pr_open", "needs_human"} else 1


def _stream(app, payload, config) -> dict:
    """Print each node as it finishes, so a long run is not a black box."""
    final: dict = {}
    try:
        for update in app.stream(payload, config, stream_mode="updates"):
            for node, values in update.items():
                if not isinstance(values, dict):
                    continue
                final.update(values)
                status = values.get("status") or ""
                print(f"[{node}] {status}", flush=True)
                if values.get("error"):
                    print(f"  {values['error']}", flush=True)
    except KeyboardInterrupt:
        raise
    except Exception as exc:  # noqa: BLE001 - the checkpoint keeps the rest
        final.setdefault("status", "failed")
        final.setdefault("error", str(exc))
        print(f"[error] {exc}", flush=True)
    return final


def _apply_rounds(cfg, rounds):
    if rounds:
        cfg.raw.setdefault("run", {})["max_rounds"] = int(rounds)
    return cfg


def cmd_run(args: argparse.Namespace) -> int:
    cfg = _apply_rounds(load(), getattr(args, "rounds", None))
    thread = thread_from_url(args.issue)
    app = build(_checkpointer(cfg))
    config = {"configurable": {"thread_id": thread}}

    state = app.get_state(config)
    plan: tuple[str, dict] | None = None
    if state.values and not args.restart:
        status = state.values.get("status")
        stuck = not state.next and status in {"ready", "issue_loaded"}
        if status == "failed":
            # `resume` on a failed run does nothing: there is no next node. Rewind
            # to the predecessor of the failed one, the same plan `factory retry` uses.
            plan = retry_plan(state.values)
            if plan is None:
                _print_result(state.values)
                print(
                    "failed run cannot be retried automatically; failed node: "
                    + (state.values.get("failed_node") or "unknown")
                )
                return 1
            print(f"retrying failed node from {plan[0]}")
            payload = None
        elif stuck:
            print(f"restarting stuck {thread} (status {state.values.get('status')}, no checkpoint)")
            payload = {"issue_url": args.issue}
        else:
            print(f"resuming {thread}")
            payload = None
            if getattr(args, "rounds", None):
                app.update_state(config, {"max_rounds": int(args.rounds)})
    else:
        payload = {"issue_url": args.issue}
    with SlotLimiter(
        cfg.state_dir, thread, limit=cfg.max_parallel, command="run"
    ):
        if plan is not None:
            app.update_state(config, plan[1], as_node=plan[0])
        result = _stream(app, payload, config)
    _print_result(result)
    return _result_code(result)


def failed_node_from_error(error: str) -> str:
    error = error or ""
    prefixes = (
        ("cannot read issue", "load_issue"),
        ("issue is ", "load_issue"),
        ("cannot prepare workspace", "prepare"),
        ("implementation failed", "implement"),
        ("cannot commit", "implement"),
        ("the agent changed nothing", "implement"),
        ("review failed", "review"),
        ("cannot open pull request", "open_pr"),
        ("no pull request to check", "checks"),
        ("cannot prepare gate checkout", "gate"),
        ("merge failed", "decide"),
    )
    for prefix, node in prefixes:
        if error.startswith(prefix):
            return node
    return ""


def retry_plan(values: dict) -> tuple[str, dict] | None:
    """Return (predecessor node, state patch) that makes the failed node run again."""
    node = values.get("failed_node") or failed_node_from_error(values.get("error", ""))
    base = {"error": "", "failed_node": ""}
    if node == "prepare":
        return "load_issue", {**base, "status": "issue_loaded"}
    if node == "implement":
        return "prepare", {**base, "status": "ready"}
    if node == "review":
        return "implement", {**base, "status": "implemented"}
    if node == "open_pr":
        approved = values.get("verdict") == "approve"
        at_limit = int(values.get("round", 0)) >= int(values.get("max_rounds", 3))
        if approved or at_limit:
            return "review", {**base, "status": "reviewed"}
        return None
    if node == "checks":
        return "open_pr", {**base, "status": "pr_open", "draft": False}
    if node == "gate":
        return "checks", {**base, "status": "checks_passed", "ci": "passed"}
    if node == "decide":
        return "gate", {**base, "status": "gated"}
    return None


def continue_plan(values: dict) -> tuple[str, dict] | None:
    """Pick the predecessor node and patch that continue a stopped run.

    Policy stops (only the auto-merge size thresholds) use `factory merge`
    instead. A parked gate needs an answer through no-mistakes and cannot be
    continued blindly.
    """
    if values.get("status") != "needs_human":
        return None
    if report_mod.is_policy_stop(values):
        return None
    reasons = " ; ".join(report_mod.reasons_from_state(values)).lower()
    base = {"error": "", "failed_node": "", "needs_human": None}
    if values.get("draft") or values.get("verdict") not in (None, "", "approve"):
        return "prepare", {**base, "status": "ready"}
    if "merge failed" in reasons or "not mergeable" in reasons or "not up to date" in reasons:
        return "open_pr", {**base, "status": "pr_open", "draft": False}
    if values.get("ci") == "failed" or "ci is not green" in reasons:
        return "checks", {**base, "status": "checks_failed", "ci": "failed"}
    if values.get("ci") == "conflict" or "conflicts with" in reasons:
        # open_pr pushes what is in the worktree; it does not merge the base
        # branch. Only the implementer resolves the conflict, so the run goes
        # back through implement with the conflict as its finding.
        return "prepare", {
            **base,
            "status": "ready",
            "findings": [
                {
                    "severity": "must_fix",
                    "title": "Resolve the conflicts with the base branch",
                    "detail": (
                        f"The pull request conflicts with {values.get('base', 'main')}. "
                        f"Run `git fetch origin` and `git merge origin/{values.get('base', 'main')}` "
                        "in the worktree, resolve every conflict keeping both sides' "
                        "semantics, tests and docs, and leave the resolved files in the "
                        "working tree. Do not commit."
                    ),
                }
            ],
        }
    if values.get("ci") in {"missing", "timeout"} or "no checks" in reasons:
        return "open_pr", {**base, "status": "pr_open", "draft": False}
    if values.get("gate") not in {"passed", "skipped", None, ""} or "gate is" in reasons:
        if "parked" in reasons:
            return None
        return "checks", {**base, "status": "checks_passed", "ci": "passed"}
    return None


def cmd_continue(args: argparse.Namespace) -> int:
    cfg = load()
    thread = args.thread
    if thread.startswith("http"):
        thread = thread_from_url(thread)
    app = build(_checkpointer(cfg))
    config = {"configurable": {"thread_id": thread}}
    state = app.get_state(config)
    if not state.values:
        print(f"no run found for {thread}")
        return 1
    values = state.values
    plan = continue_plan(values)
    if plan is None:
        if report_mod.is_policy_stop(values):
            print("policy stop: approved, CI green, gate passed, only the size limits hold it")
            print(f"merge it with `factory merge {thread}`")
        elif state.next:
            print(f"run is still active at {state.next}; use `factory resume {thread}`")
        else:
            print(report_mod.render(report_mod.load_report(values)))
        return 1
    previous, patch = plan
    added = int(getattr(args, "rounds", 0) or 0)
    if added > 0:
        patch["max_rounds"] = max(
            int(values.get("max_rounds", 3)), int(values.get("round", 0))
        ) + added
    print(
        f"continuing from {previous}"
        + (f" with {added} more rounds" if added else "")
    )
    with SlotLimiter(
        cfg.state_dir, thread, limit=cfg.max_parallel, command="continue"
    ):
        app.update_state(config, patch, as_node=previous)
        result = _stream(app, None, config)
    _print_result(result)
    return _result_code(result)


def cmd_merge(args: argparse.Namespace) -> int:
    cfg = load()
    thread = args.thread
    if thread.startswith("http"):
        thread = thread_from_url(thread)
    app = build(_checkpointer(cfg))
    config = {"configurable": {"thread_id": thread}}
    state = app.get_state(config)
    if not state.values:
        print(f"no run found for {thread}")
        return 1
    values = state.values
    if values.get("status") == "merged":
        print("already merged")
        return 0
    if values.get("status") != "needs_human" or not report_mod.is_policy_stop(values):
        message = "factory merge only handles a policy stop (approved, CI green, gate passed or skipped, size limits only)"
        print(message)
        if values.get("status") == "needs_human":
            print(report_mod.render(report_mod.load_report(values)))
        return 1
    pr_number = int(values.get("pr_number", 0))
    if not pr_number:
        print("run has no pull request")
        return 1
    worktree = Path(values.get("gate_worktree") or values.get("worktree") or ".")
    with SlotLimiter(
        cfg.state_dir, thread, limit=cfg.max_parallel, command="merge"
    ):
        sync_state, detail = nodes_mod._sync_branch(
            worktree, values["base"], values["branch"]
        )
        if sync_state == "conflict":
            # The branch cannot be caught up on its own. Leave the run in the
            # conflict shape `factory continue` knows, so the implementer merges
            # the base branch and resolves it.
            patch = {
                "status": "needs_human",
                "ci": "conflict",
                "ci_summary": detail,
                "error": f"PR conflicts with {values.get('base', 'main')}: merge it into the branch, resolve and push",
                "needs_human": None,
            }
            app.update_state(config, patch, as_node="decide")
            nodes_mod._save(Path(values["run_dir"]), {**values, **patch})
            print(detail)
            print(f"run left on the conflict; continue it with `factory continue {thread}`")
            return 1
        if sync_state == "failed":
            print(detail)
            return 1
        if sync_state == "merged":
            head = wt.git(["rev-parse", "HEAD"], cwd=worktree)
            ci_ok, items = github.wait_for_checks(
                values["repo"],
                pr_number,
                int(cfg.get("merge", "ci_timeout_minutes", default=30)),
                head=head,
            )
            if not ci_ok:
                names = ", ".join(
                    f"{item.get('name')}={item.get('bucket')}" for item in items
                ) or "no checks reported"
                print(f"CI is not green after merging {values['base']}: {names}")
                return 1
        try:
            github.merge_pr(values["repo"], pr_number)
        except github.GhError as exc:
            print(f"merge failed: {exc}")
            return 1
        try:
            workspace = wt.RepoWorkspace(
                cfg.workspaces, values["repo"], github.clone_url(values["repo"])
            )
            workspace.remove(Path(values["worktree"]))
            if values.get("gate_worktree"):
                workspace.remove(Path(values["gate_worktree"]))
        except wt.WorktreeError:
            pass
        deploy_cfg = load(project=values.get("repo"))
        deploy = post_merge.run(
            deploy_cfg, values["repo"], values.get("base", "main")
        )
        patch = {
            "status": "merged",
            "merged": True,
            "error": "",
            "needs_human": None,
            "merge_reasons": [],
            "merge_override": True,
            "post_merge": deploy.get("status", "skipped"),
            "post_merge_commit": deploy.get("commit", ""),
            "post_merge_error": deploy.get("error", ""),
        }
        failed = deploy.get("status") == "failed"
        if failed:
            patch["error"] = f"post-merge failed: {deploy.get('error', 'unknown error')}"
        app.update_state(config, patch, as_node="decide")
        nodes_mod._save(Path(values["run_dir"]), {**values, **patch})
        print(f"merged {values.get('pr_url') or pr_number}")
        if patch.get("post_merge") and patch.get("post_merge") != "skipped":
            print(
                f"post-merge: {patch['post_merge']} "
                f"{patch.get('post_merge_commit', '')}"
            )
        if failed:
            print(f"post-merge failed: {patch['post_merge_error']}")
            return 1
    return 0


def _dbus_env() -> dict[str, str]:
    env = dict(os.environ)
    if env.get("DBUS_SESSION_BUS_ADDRESS") and env.get("XDG_RUNTIME_DIR"):
        return env
    uid = os.getuid()
    runtime = env.get("XDG_RUNTIME_DIR") or f"/run/user/{uid}"
    env.setdefault("XDG_RUNTIME_DIR", runtime)
    env.setdefault("DBUS_SESSION_BUS_ADDRESS", f"unix:path={runtime}/bus")
    return env


def _detach_batch(args: argparse.Namespace) -> int:
    if shutil.which("systemd-run") is None:
        print("systemd-run is not installed; run `factory batch` without --detach")
        return 1
    cfg = load()
    log_dir = cfg.state_dir / "batches"
    log_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    log = log_dir / f"{stamp}.log"
    unit = f"factory-batch-{stamp}"
    child = [str(PACKAGE_ROOT / "bin" / "factory"), "batch"]
    if getattr(args, "rounds", None):
        child += ["--rounds", str(args.rounds)]
    child += list(args.issues)
    command = [
        "systemd-run",
        "--user",
        "--unit",
        unit,
        "--collect",
        f"--property=StandardOutput=append:{log}",
        f"--property=StandardError=append:{log}",
        f"--property=WorkingDirectory={PACKAGE_ROOT}",
        *child,
    ]
    proc = subprocess.run(command, capture_output=True, text=True, env=_dbus_env())
    if proc.returncode != 0:
        print((proc.stderr or proc.stdout or "systemd-run failed").strip())
        return 1
    print(f"started {unit}")
    print(f"log: {log}")
    print(f"status: systemctl --user is-active {unit}; tail -f {log}")
    return 0


def cmd_batch(args: argparse.Namespace) -> int:
    if getattr(args, "detach", False):
        return _detach_batch(args)
    failures = 0
    for url in args.issues:
        print(f"=== {url} start {time.strftime('%H:%M:%S')}", flush=True)
        code = cmd_run(
            argparse.Namespace(
                issue=url, restart=False, rounds=getattr(args, "rounds", None)
            )
        )
        print(f"=== {url} exit {code} {time.strftime('%H:%M:%S')}", flush=True)
        if code:
            failures += 1
    return 1 if failures else 0


def cmd_resume(args: argparse.Namespace) -> int:
    cfg = load()
    thread = args.thread
    if thread.startswith("http"):
        thread = thread_from_url(thread)
    app = build(_checkpointer(cfg))
    config = {"configurable": {"thread_id": thread}}
    state = app.get_state(config)
    if not state.next:
        if state.values.get("status") in {"ready", "issue_loaded"} and state.values.get("issue_url"):
            print(f"restarting stuck {thread} (status {state.values.get('status')}, no checkpoint)")
            payload = {"issue_url": state.values["issue_url"]}
            with SlotLimiter(
                cfg.state_dir, thread, limit=cfg.max_parallel, command="resume"
            ):
                result = _stream(app, payload, config)
            _print_result(result)
            return _result_code(result)
        _print_result(state.values)
        if state.values.get("status") == "failed":
            print(f"run stopped at a failed node; try `factory retry {thread}`")
        return 0
    with SlotLimiter(
        cfg.state_dir, thread, limit=cfg.max_parallel, command="resume"
    ):
        result = _stream(app, None, config)
    _print_result(result)
    return 0


def cmd_retry(args: argparse.Namespace) -> int:
    cfg = load()
    thread = args.thread
    if thread.startswith("http"):
        thread = thread_from_url(thread)
    app = build(_checkpointer(cfg))
    config = {"configurable": {"thread_id": thread}}
    state = app.get_state(config)
    if not state.values:
        print(f"no run found for {thread}")
        return 1
    if state.values.get("status") != "failed":
        _print_result(state.values)
        print(f"only a failed run can be retried; use `factory resume {thread}`")
        return 1
    plan = retry_plan(state.values)
    if plan is None:
        print(f"cannot retry failed node {state.values.get('failed_node') or state.values.get('error', '')!r}")
        return 1
    previous, patch = plan
    print(f"retrying failed node from {previous}")
    with SlotLimiter(
        cfg.state_dir, thread, limit=cfg.max_parallel, command="retry"
    ):
        app.update_state(config, patch, as_node=previous)
        result = _stream(app, None, config)
    _print_result(result)
    return _result_code(result)


def cmd_status(_: argparse.Namespace) -> int:
    cfg = load()
    runs = cfg.state_dir / "runs"
    if not runs.exists():
        print("no runs yet")
        return 0
    rows = []
    for path in sorted(runs.glob("*/run.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        rows.append(
            (
                path.parent.name,
                data.get("status", "?"),
                data.get("round", 0),
                data.get("pr_url", ""),
                "; ".join(report_mod.reasons_from_state(data)),
            )
        )
    if not rows:
        print("no runs yet")
        return 0
    width = max(len(row[0]) for row in rows)
    for name, status, round_number, url, error in rows:
        line = f"{name:<{width}}  {status:<14} round {round_number}"
        if url:
            line += f"  {url}"
        if error:
            line += f"  ({error})"
        print(line)
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    cfg = load()
    states = doctor.checkpoint_states(cfg)
    repaired = doctor.sync_run_files(cfg, states, dry_run=bool(getattr(args, "dry_run", False)))
    for thread in repaired:
        prefix = "would repair" if getattr(args, "dry_run", False) else "repaired"
        print(f"{prefix} {thread}/run.json from the checkpoint")
    problems = doctor.model_problems(cfg)
    for line in problems:
        print(line)
    if not repaired and not problems:
        print("ok: run files match the checkpoints, every role model is listed or has a free fallback")
    return 1 if problems else 0


def cmd_why(args: argparse.Namespace) -> int:
    cfg = load()
    thread = args.thread
    if thread.startswith("http"):
        thread = thread_from_url(thread)
    path = cfg.state_dir / "runs" / thread / "run.json"
    if not path.exists():
        print(f"no run found for {thread}")
        return 1
    values = json.loads(path.read_text(encoding="utf-8"))
    status = values.get("status", "?")
    if status != "needs_human":
        print(f"{thread}: {status}")
        return 0 if status in {"merged", "pr_open"} else 1
    report = report_mod.load_report(values)
    print(report_mod.render(report))
    return 0


def cmd_kb(args: argparse.Namespace) -> int:
    from .kb import registry
    from .kb.embedder import Embedder
    from .kb.index import KnowledgeBase

    cfg = load()
    knowledge = cfg.get("knowledge", default={}) or {}
    if args.kb_command == "projects":
        print(json.dumps(registry.load()["projects"], indent=2, sort_keys=True))
        return 0

    checkout = registry.resolve(args.project)
    if checkout is None:
        raise SystemExit(f"project {args.project!r} is not registered")
    base = KnowledgeBase(checkout, knowledge, Embedder(knowledge))

    if args.kb_command == "ingest":
        print(json.dumps(base.sync(force=args.force), indent=2))
    elif args.kb_command == "search":
        hits = base.search(args.query, limit=args.limit)
        print(
            json.dumps(
                [
                    {
                        "path": hit.path,
                        "start_line": hit.start_line,
                        "end_line": hit.end_line,
                        "score": round(hit.score, 4),
                        "text": hit.text[:400],
                    }
                    for hit in hits
                ],
                indent=2,
                ensure_ascii=False,
            )
        )
    elif args.kb_command == "status":
        print(json.dumps(base.status(), indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="factory", description="Software Factory")
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="work one GitHub issue")
    run.add_argument("issue", help="GitHub issue URL")
    run.add_argument("--restart", action="store_true", help="ignore an existing checkpoint")
    run.add_argument("--rounds", type=int, help="override run.max_rounds for this run")
    run.set_defaults(func=cmd_run)

    batch = sub.add_parser("batch", help="run several issues in order")
    batch.add_argument("issues", nargs="+", help="GitHub issue URLs")
    batch.add_argument("--rounds", type=int, help="override run.max_rounds for each run")
    batch.add_argument(
        "--detach",
        action="store_true",
        help="start the batch in a systemd user unit so a server restart cannot kill it",
    )
    batch.set_defaults(func=cmd_batch)

    resume = sub.add_parser("resume", help="continue a run by thread id or issue URL")
    resume.add_argument("thread")
    resume.set_defaults(func=cmd_resume)

    retry = sub.add_parser("retry", help="rerun the node where a run failed")
    retry.add_argument("thread")
    retry.set_defaults(func=cmd_retry)

    cont = sub.add_parser("continue", help="give a stopped run more rounds and go on")
    cont.add_argument("thread")
    cont.add_argument(
        "--rounds", type=int, default=3, help="additional rounds to allow (default 3)"
    )
    cont.set_defaults(func=cmd_continue)

    merge = sub.add_parser(
        "merge", help="merge a policy-stopped run after a human looked at the diff"
    )
    merge.add_argument("thread")
    merge.set_defaults(func=cmd_merge)

    status = sub.add_parser("status", help="list runs")
    status.set_defaults(func=cmd_status)

    check = sub.add_parser("check", help="sync run files with the checkpoints and check the models")
    check.add_argument("--dry-run", action="store_true", help="only report, repair nothing")
    check.set_defaults(func=cmd_check)

    why = sub.add_parser("why", help="show why a run stopped for a human")
    why.add_argument("thread")
    why.set_defaults(func=cmd_why)

    kb = sub.add_parser("kb", help="inspect a project knowledge base")
    kb_sub = kb.add_subparsers(dest="kb_command", required=True)
    kb_sub.add_parser("projects", help="list registered projects")
    ingest = kb_sub.add_parser("ingest", help="rebuild the index")
    ingest.add_argument("project")
    ingest.add_argument("--force", action="store_true")
    search = kb_sub.add_parser("search", help="search the index")
    search.add_argument("project")
    search.add_argument("query")
    search.add_argument("--limit", type=int, default=5)
    kb_status = kb_sub.add_parser("status", help="show index size")
    kb_status.add_argument("project")
    kb.set_defaults(func=cmd_kb)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except KeyboardInterrupt:
        print("interrupted; the checkpoint is kept, resume with `factory resume <thread>`")
        return 130


if __name__ == "__main__":
    sys.exit(main())
