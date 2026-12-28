"""Clones and worktrees.

One bare clone per target repo, one worktree per issue, both on the SSD. A file
lock serialises the git operations that touch the shared clone.
"""
from __future__ import annotations

import contextlib
import fcntl
import re
import subprocess
from pathlib import Path


class WorktreeError(RuntimeError):
    pass


def slugify(text: str, limit: int = 40) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return (slug[:limit].rstrip("-") or "issue")


def _git(args: list[str], cwd: Path | None = None, timeout: int = 300) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=str(cwd) if cwd else None,
        capture_output=True,
        text=True,
        timeout=timeout,
        env={"GIT_TERMINAL_PROMPT": "0", **__import__("os").environ},
    )
    if proc.returncode != 0:
        raise WorktreeError((proc.stderr or proc.stdout).strip())
    return proc.stdout.strip()


git = _git


class RepoWorkspace:
    def __init__(self, root: Path, repo: str, clone_url: str):
        self.root = Path(root)
        self.repo = repo
        self.clone_url = clone_url
        self.name = repo.split("/")[-1]
        self.dir = self.root / self.name
        self.bare = self.dir / "repo.git"
        self.lock_path = self.dir / ".lock"

    @contextlib.contextmanager
    def _locked(self):
        self.dir.mkdir(parents=True, exist_ok=True)
        with open(self.lock_path, "w") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(handle, fcntl.LOCK_UN)

    def ensure(self) -> Path:
        with self._locked():
            if not self.bare.exists():
                _git(["clone", "--bare", self.clone_url, str(self.bare)])
            # A bare clone has no fetch refspec; without it `push --force-with-lease`
            # cannot map the branch to its remote-tracking ref and rejects with "stale info".
            _git(
                [
                    "--git-dir",
                    str(self.bare),
                    "config",
                    "remote.origin.fetch",
                    "+refs/heads/*:refs/remotes/origin/*",
                ]
            )
            _git(
                [
                    "--git-dir",
                    str(self.bare),
                    "fetch",
                    "--prune",
                    "origin",
                    "+refs/heads/*:refs/remotes/origin/*",
                ]
            )
        return self.bare

    def add(self, issue_number: int, slug: str, branch: str, base: str) -> Path:
        path = self.dir / f"{issue_number}-{slug}"
        with self._locked():
            if path.exists():
                return path
            remote_ref = f"refs/remotes/origin/{base}"
            refs = _git(["--git-dir", str(self.bare), "show-ref"]).splitlines()
            if not any(remote_ref in line for line in refs):
                raise WorktreeError(f"base branch {base!r} not found in {self.bare}")
            local_branch = f"refs/heads/{branch}"
            if any(local_branch in line for line in refs):
                _git(
                    ["--git-dir", str(self.bare), "worktree", "add", str(path), branch]
                )
            else:
                _git(
                    [
                        "--git-dir",
                        str(self.bare),
                        "worktree",
                        "add",
                        "-b",
                        branch,
                        str(path),
                        f"origin/{base}",
                    ]
                )
        return path

    def main_checkout(self, base: str) -> Path:
        """A detached checkout of the default branch, kept for the knowledge server."""
        path = self.dir / "main"
        with self._locked():
            if not path.exists():
                _git(
                    [
                        "--git-dir",
                        str(self.bare),
                        "worktree",
                        "add",
                        "--detach",
                        str(path),
                        f"origin/{base}",
                    ]
                )
            else:
                _git(["fetch", "origin", base], cwd=path)
                _git(["reset", "--hard", f"origin/{base}"], cwd=path)
        return path

    def gate_checkout(self, branch: str, base: str) -> Path:
        """A per-branch checkout used only by the gate.

        Each run gets its own path. A shared path let two concurrent runs
        overwrite each other's branch while the gate or the merge decision was
        still reading it.
        """
        name = "gate-" + re.sub(r"[^A-Za-z0-9._-]+", "-", branch).strip("-")
        path = self.dir / name
        with self._locked():
            if not path.exists():
                _git(
                    [
                        "--git-dir",
                        str(self.bare),
                        "worktree",
                        "add",
                        "--detach",
                        str(path),
                        f"origin/{base}",
                    ]
                )
            _git(["fetch", "origin", base], cwd=path)
            try:
                _git(
                    [
                        "fetch",
                        "origin",
                        f"+refs/heads/{branch}:refs/remotes/origin/{branch}",
                    ],
                    cwd=path,
                )
                # The gate refuses a detached HEAD, so check out a local branch.
                _git(["checkout", "-B", f"gate/{branch}", f"origin/{branch}"], cwd=path)
            except WorktreeError:
                _git(
                    ["checkout", "-B", f"gate/fallback-{name}", f"origin/{base}"],
                    cwd=path,
                )
        return path

    def remove(self, path: Path) -> None:
        with self._locked():
            if not path.exists():
                return
            try:
                _git(["--git-dir", str(self.bare), "worktree", "remove", "--force", str(path)])
            except WorktreeError:
                _git(["--git-dir", str(self.bare), "worktree", "prune"])
