import subprocess
from pathlib import Path

from software_factory import nodes, opencode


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
