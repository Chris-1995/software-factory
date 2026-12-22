import subprocess
from pathlib import Path

from software_factory import nodes, opencode
from software_factory.config import Config


def _git(cwd: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True
    )
    return proc.stdout.strip()


def _repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.name", "Test")
    _git(repo, "config", "user.email", "test@example.com")
    (repo / "a.txt").write_text("one\n")
    _git(repo, "add", "a.txt")
    _git(repo, "commit", "-m", "base")
    _git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    return repo


def _state(tmp_path: Path, repo: Path) -> dict:
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    return {
        "repo": "owner/repo",
        "issue_number": 7,
        "title": "Fix the thing",
        "branch": "factory/7-fix-the-thing",
        "base": "main",
        "max_rounds": 3,
        "round": 0,
        "run_dir": str(run_dir),
        "contract": {"goal": "fix it", "acceptance": ["it is fixed"]},
        "body": "body",
        "worktree": str(repo),
    }


def _fake_agent(monkeypatch, change):
    def run(role, prompt, cwd, model, run_dir, timeout_minutes, **kwargs):
        change(Path(cwd))
        return opencode.AgentResult(
            role=role, ok=True, exit_code=0, output="", error="", log_path=Path("log"), seconds=0.0
        )

    monkeypatch.setattr(opencode, "run", run)


def test_agent_commit_counts_as_a_change(monkeypatch, tmp_path):
    repo = _repo(tmp_path)

    def change(worktree: Path):
        (worktree / "a.txt").write_text("two\n")
        _git(worktree, "add", "-A")
        _git(worktree, "commit", "-m", "agent commit")

    _fake_agent(monkeypatch, change)
    result = nodes.implement(_state(tmp_path, repo))
    assert result["status"] == "implemented"


def test_dirty_tree_gets_committed(monkeypatch, tmp_path):
    repo = _repo(tmp_path)

    def change(worktree: Path):
        (worktree / "a.txt").write_text("two\n")

    _fake_agent(monkeypatch, change)
    result = nodes.implement(_state(tmp_path, repo))
    assert result["status"] == "implemented"
    assert _git(repo, "log", "-1", "--format=%s") == "Implement #7: Fix the thing"


def test_no_change_fails(monkeypatch, tmp_path):
    repo = _repo(tmp_path)
    _fake_agent(monkeypatch, lambda worktree: None)
    result = nodes.implement(_state(tmp_path, repo))
    assert result["status"] == "failed"
    assert "changed nothing" in result["error"]


def test_build_note_follows_local_build_flag():
    buildable = Config(raw={"run": {"local_build": True}})
    not_buildable = Config(raw={"run": {"local_build": False}})
    assert "Run the fast checks" in nodes._build_note(buildable)
    assert "cannot build" in nodes._build_note(not_buildable)
    assert "CI owns the build" in nodes._build_note(not_buildable)


def _ci_state(tmp_path: Path) -> dict:
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    return {
        "repo": "owner/repo",
        "pr_number": 7,
        "run_dir": str(run_dir),
        "findings": [],
        "worktree": str(tmp_path),
    }


def test_check_ci_passes(monkeypatch, tmp_path):
    state = _ci_state(tmp_path)
    monkeypatch.setattr(
        nodes.github,
        "wait_for_checks",
        lambda repo, number, timeout, head=None: (True, [{"name": "python", "bucket": "pass"}]),
    )
    result = nodes.check_ci(state)
    assert result["status"] == "checks_passed"
    assert result["ci"] == "passed"


def test_check_ci_failure_adds_finding_with_logs(monkeypatch, tmp_path):
    state = _ci_state(tmp_path)
    monkeypatch.setattr(
        nodes.github,
        "wait_for_checks",
        lambda repo, number, timeout, head=None: (
            False,
            [{"name": "debug", "bucket": "fail", "run_id": "123"}],
        ),
    )
    monkeypatch.setattr(
        nodes.github,
        "failure_logs",
        lambda repo, items: "e: unresolved reference Closed",
    )
    result = nodes.check_ci(state)
    assert result["status"] == "checks_failed"
    assert result["ci"] == "failed"
    assert result["findings"][-1]["title"] == "CI is not green: debug=fail"
    assert "unresolved reference Closed" in result["findings"][-1]["detail"]


def test_check_ci_without_checks_is_missing(monkeypatch, tmp_path):
    state = _ci_state(tmp_path)
    monkeypatch.setattr(
        nodes.github, "wait_for_checks", lambda repo, number, timeout, head=None: (False, [])
    )
    result = nodes.check_ci(state)
    assert result["status"] == "checks_missing"
    assert result["ci"] == "missing"


def test_check_ci_skips_when_not_required(monkeypatch, tmp_path):
    repo = tmp_path / "repo"
    (repo / ".factory").mkdir(parents=True)
    (repo / ".factory" / "config.toml").write_text(
        "[merge]\nrequire_ci = false\n", encoding="utf-8"
    )
    state = _ci_state(tmp_path)
    state["worktree"] = str(repo)

    def fail(*args, **kwargs):
        raise AssertionError("wait_for_checks should not run")

    monkeypatch.setattr(nodes.github, "wait_for_checks", fail)
    result = nodes.check_ci(state)
    assert result["status"] == "checks_skipped"
    assert result["ci"] == "skipped"


def test_check_ci_pending_is_timeout(monkeypatch, tmp_path):
    state = _ci_state(tmp_path)
    monkeypatch.setattr(
        nodes.github,
        "wait_for_checks",
        lambda repo, number, timeout, head=None: (
            False,
            [{"name": "debug", "bucket": "pending"}],
        ),
    )
    result = nodes.check_ci(state)
    assert result["status"] == "checks_pending"
    assert result["ci"] == "timeout"


def test_implement_stores_the_summary(monkeypatch, tmp_path):
    repo = _repo(tmp_path)

    def change(worktree: Path):
        (worktree / "a.txt").write_text("two\n")

    def run(role, prompt, cwd, model, run_dir, timeout_minutes, **kwargs):
        change(Path(cwd))
        return opencode.AgentResult(
            role=role,
            ok=True,
            exit_code=0,
            output="Changed a.txt and ran the checks.\n",
            error="",
            log_path=Path("log"),
            seconds=0.0,
        )

    monkeypatch.setattr(opencode, "run", run)
    result = nodes.implement(_state(tmp_path, repo))
    assert result["implement_summary"] == "Changed a.txt and ran the checks."


def test_pr_body_uses_implement_summary_and_lists_findings(tmp_path):
    repo = _repo(tmp_path)
    (repo / "a.txt").write_text("two\n")
    _git(repo, "add", "a.txt")
    _git(repo, "commit", "-m", "change")
    state = _state(tmp_path, repo)
    state["base"] = "main"
    state["summary"] = "Reviewer voice: the change meets the criteria and I would merge it."
    state["implement_summary"] = "Implements the chat screen."
    state["findings"] = [{"title": "knowledge still lists the old client"}]

    body = nodes._pr_body(state, None).read_text(encoding="utf-8")

    assert "Implements the chat screen." in body
    assert "I would merge it" not in body
    assert "## Open findings" in body
    assert "- knowledge still lists the old client" in body


def test_prompt_references_learnings_file():
    for name in ("implement", "review"):
        text = nodes._render(name, {"learnings_path": "/tmp/learnings.md"})
        assert "/tmp/learnings.md" in text
        assert "{{learnings_path}}" not in text


def test_decide_stops_when_ci_failed(monkeypatch, tmp_path):
    repo = _repo(tmp_path)
    state = _state(tmp_path, repo)
    state["pr_number"] = 7
    state["ci"] = "failed"
    state["ci_summary"] = "CI is not green: debug=fail"
    comments = []
    labels = []
    monkeypatch.setattr(nodes.github, "comment", lambda *args: comments.append(args))
    monkeypatch.setattr(nodes.github, "add_label", lambda *args: labels.append(args))
    result = nodes.decide(state)
    assert result["status"] == "needs_human"
    assert "CI is not green" in result["error"]
    assert comments and labels


class _FakeWorkspace:
    def __init__(self, *args, **kwargs):
        pass

    def remove(self, path):
        pass


def _ready_to_merge_state(tmp_path, repo):
    state = _state(tmp_path, repo)
    state.update(
        pr_number=7,
        ci="passed",
        verdict="approve",
        gate="passed",
        draft=False,
    )
    return state


def test_decide_merges_and_runs_post_merge(monkeypatch, tmp_path):
    repo = _repo(tmp_path)
    state = _ready_to_merge_state(tmp_path, repo)
    merged = []
    deployed = []

    monkeypatch.setattr(nodes.github, "wait_for_checks", lambda *a, **k: (True, []))
    monkeypatch.setattr(
        nodes.github, "merge_pr", lambda repo_name, number: merged.append((repo_name, number))
    )
    monkeypatch.setattr(nodes, "_sync_branch", lambda *a: ("current", ""))
    monkeypatch.setattr(
        nodes.merge,
        "diff_stats",
        lambda *a: nodes.merge.DiffStats(files=["a.txt"], added=1, deleted=0),
    )
    monkeypatch.setattr(nodes.wt, "RepoWorkspace", _FakeWorkspace)
    monkeypatch.setattr(
        nodes.post_merge,
        "run",
        lambda cfg, repo_name, base: (
            deployed.append((repo_name, base)),
            {"status": "unchanged", "commit": "abc123", "restarted": False},
        )[1],
    )

    result = nodes.decide(state)

    assert result["status"] == "merged"
    assert merged == [("owner/repo", 7)]
    assert deployed == [("owner/repo", "main")]
    assert result["post_merge"] == "unchanged"
    assert result["post_merge_commit"] == "abc123"
    assert result["post_merge_error"] == ""


def test_decide_records_post_merge_failure(monkeypatch, tmp_path):
    repo = _repo(tmp_path)
    state = _ready_to_merge_state(tmp_path, repo)

    monkeypatch.setattr(nodes.github, "wait_for_checks", lambda *a, **k: (True, []))
    monkeypatch.setattr(nodes.github, "merge_pr", lambda *a: None)
    monkeypatch.setattr(nodes, "_sync_branch", lambda *a: ("current", ""))
    monkeypatch.setattr(
        nodes.merge,
        "diff_stats",
        lambda *a: nodes.merge.DiffStats(files=["a.txt"], added=1, deleted=0),
    )
    monkeypatch.setattr(nodes.wt, "RepoWorkspace", _FakeWorkspace)
    monkeypatch.setattr(
        nodes.post_merge,
        "run",
        lambda *a: {"status": "failed", "restarted": False, "error": "restart failed"},
    )

    result = nodes.decide(state)

    assert result["status"] == "merged"
    assert result["post_merge"] == "failed"
    assert result["post_merge_error"] == "restart failed"
    assert "post-merge failed" in result["error"]


def _write_verdict(run_dir: Path, name: str, verdict: str, summary: str) -> None:
    import json

    (run_dir / name).write_text(
        json.dumps({"verdict": verdict, "summary": summary, "findings": []}),
        encoding="utf-8",
    )


def test_review_reuses_a_verdict_left_for_the_same_head(monkeypatch, tmp_path):
    repo = _repo(tmp_path)
    state = _state(tmp_path, repo)
    run_dir = Path(state["run_dir"])
    (run_dir / "review-1.head").write_text(_git(repo, "rev-parse", "HEAD") + "\n")
    _write_verdict(run_dir, "review-1.json", "changes_requested", "from before the restart")

    def fail_run(*args, **kwargs):
        raise AssertionError("the reviewer agent must not run again")

    monkeypatch.setattr(opencode, "run", fail_run)
    result = nodes.review(state)

    assert result["status"] == "reviewed"
    assert result["verdict"] == "changes_requested"
    assert result["summary"] == "from before the restart"
    assert result["round"] == 1


def test_review_reruns_when_the_old_verdict_is_for_another_commit(monkeypatch, tmp_path):
    repo = _repo(tmp_path)
    state = _state(tmp_path, repo)
    run_dir = Path(state["run_dir"])
    (run_dir / "review-1.head").write_text("0000000000000000000000000000000000000000\n")
    _write_verdict(run_dir, "review-1.json", "approve", "stale")

    def change(worktree: Path):
        _write_verdict(run_dir, "review-1.json", "approve", "fresh")

    _fake_agent(monkeypatch, change)
    result = nodes.review(state)

    assert result["summary"] == "fresh"
    assert (run_dir / "review-1.head").read_text().strip() == _git(repo, "rev-parse", "HEAD")


def test_check_ci_conflict_says_to_merge_main(monkeypatch, tmp_path):
    state = _ci_state(tmp_path)
    monkeypatch.setattr(nodes.github, "wait_for_checks", lambda *a, **k: (False, []))
    monkeypatch.setattr(nodes.github, "pr_merge_state", lambda repo, number: ("CONFLICTING", "DIRTY"))
    result = nodes.check_ci(state)
    assert result["status"] == "checks_conflict"
    assert result["ci"] == "conflict"
    assert "conflicts with main" in result["ci_summary"]


def test_sync_branch_merges_when_behind(monkeypatch, tmp_path):
    calls = []

    def fake_git(args, cwd=None, timeout=0):
        calls.append(list(args))
        if args[0] == "merge-base":
            raise nodes.wt.WorktreeError("behind")
        if args[0] == "rev-parse":
            return "abc123"
        return ""

    monkeypatch.setattr(nodes.wt, "git", fake_git)
    state, detail = nodes._sync_branch(tmp_path, "main", "factory/1-x")
    assert state == "merged"
    assert detail == "abc123"
    assert any("merge" in call and "--no-edit" in call for call in calls)
    assert any(call[0] == "push" for call in calls)


def test_sync_branch_reports_conflict_and_aborts(monkeypatch, tmp_path):
    calls = []

    def fake_git(args, cwd=None, timeout=0):
        calls.append(list(args))
        if args[0] == "merge-base":
            raise nodes.wt.WorktreeError("behind")
        if "-c" in args:
            raise nodes.wt.WorktreeError("CONFLICT")
        return ""

    monkeypatch.setattr(nodes.wt, "git", fake_git)
    state, detail = nodes._sync_branch(tmp_path, "main", "factory/1-x")
    assert state == "conflict"
    assert "conflicts with origin/main" in detail
    assert any("--abort" in call for call in calls)


def test_sync_branch_current_does_nothing(monkeypatch, tmp_path):
    monkeypatch.setattr(nodes.wt, "git", lambda args, cwd=None, timeout=0: "")
    assert nodes._sync_branch(tmp_path, "main", "factory/1-x") == ("current", "")


def test_decide_accepts_skipped_gate(monkeypatch, tmp_path):
    repo = _repo(tmp_path)
    state = _ready_to_merge_state(tmp_path, repo)
    state["gate"] = "skipped"

    monkeypatch.setattr(nodes.github, "wait_for_checks", lambda *a, **k: (True, []))
    merged = []
    monkeypatch.setattr(
        nodes.github, "merge_pr", lambda repo_name, number: merged.append((repo_name, number))
    )
    monkeypatch.setattr(nodes, "_sync_branch", lambda *a: ("current", ""))
    monkeypatch.setattr(
        nodes.merge,
        "diff_stats",
        lambda *a: nodes.merge.DiffStats(files=["a.txt"], added=1, deleted=0),
    )
    monkeypatch.setattr(nodes.wt, "RepoWorkspace", _FakeWorkspace)
    monkeypatch.setattr(
        nodes.post_merge,
        "run",
        lambda *a: {"status": "unchanged", "commit": "abc123", "restarted": False},
    )

    result = nodes.decide(state)
    assert result["status"] == "merged"
    assert merged == [("owner/repo", 7)]
