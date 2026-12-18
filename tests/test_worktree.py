import subprocess
from pathlib import Path

from software_factory.worktree import RepoWorkspace


def _git(cwd: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True
    )
    return proc.stdout.strip()


def _source(tmp_path: Path) -> Path:
    repo = tmp_path / "source"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.name", "Test")
    _git(repo, "config", "user.email", "test@example.com")
    (repo / "shared.txt").write_text("base\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "base")
    for name in ("factory/1-first", "factory/2-second"):
        _git(repo, "checkout", "-b", name, "main")
        (repo / f"{name.split('/')[-1]}.txt").write_text(name + "\n")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-m", name)
    _git(repo, "checkout", "main")
    return repo


def _workspace(tmp_path: Path, source: Path) -> RepoWorkspace:
    workspace = RepoWorkspace(tmp_path / "workspaces", "owner/repo", str(source))
    workspace.ensure()
    return workspace


def test_gate_checkouts_of_two_branches_use_different_paths(tmp_path):
    source = _source(tmp_path)
    workspace = _workspace(tmp_path, source)

    first = workspace.gate_checkout("factory/1-first", "main")
    second = workspace.gate_checkout("factory/2-second", "main")

    assert first != second
    assert _git(first, "rev-parse", "--abbrev-ref", "HEAD") == "gate/factory/1-first"
    assert _git(second, "rev-parse", "--abbrev-ref", "HEAD") == "gate/factory/2-second"
    assert (first / "1-first.txt").exists()
    assert (second / "2-second.txt").exists()


def test_gate_checkout_does_not_move_the_other_run(tmp_path):
    source = _source(tmp_path)
    workspace = _workspace(tmp_path, source)

    first = workspace.gate_checkout("factory/1-first", "main")
    head_before = _git(first, "rev-parse", "HEAD")
    workspace.gate_checkout("factory/2-second", "main")

    assert _git(first, "rev-parse", "HEAD") == head_before
    assert (first / "1-first.txt").exists()
    assert not (first / "2-second.txt").exists()


def test_gate_checkout_reuses_its_own_path(tmp_path):
    source = _source(tmp_path)
    workspace = _workspace(tmp_path, source)

    first = workspace.gate_checkout("factory/1-first", "main")
    again = workspace.gate_checkout("factory/1-first", "main")

    assert first == again
    assert _git(again, "rev-parse", "--abbrev-ref", "HEAD") == "gate/factory/1-first"
