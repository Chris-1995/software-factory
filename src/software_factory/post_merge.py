"""Deterministic post-merge deployment for a configured checkout and service.

The factory merges on GitHub, but a long-running service on the machine keeps
the code it loaded at startup. When a project configures a ``post_merge``
section, a successful merge fast-forwards its checkout to the merged base
branch and restarts the service when a watched path changed. The service must
be active and its optional health endpoint must answer before the deploy is
recorded as done. A failed deploy leaves the marker at the old commit so the
next merge tries again.
"""
from __future__ import annotations

import fcntl
import json
import os
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

from . import worktree as wt


class DeployError(RuntimeError):
    pass


def _safe_repo(repo: str) -> str:
    return repo.replace("/", "__")


def _config(cfg, repo: str) -> dict:
    raw = cfg.get("projects", repo, "post_merge")
    if not isinstance(raw, dict):
        return {}
    return raw


def _load_marker(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_marker(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    tmp.replace(path)


def _git(args: list[str], cwd: Path, timeout: int = 120) -> str:
    try:
        return wt.git(args, cwd=cwd, timeout=timeout)
    except wt.WorktreeError as exc:
        raise DeployError(str(exc)) from exc


def _command(args: list[str], timeout: int = 60) -> str:
    try:
        proc = subprocess.run(
            args,
            capture_output=True,
            text=True,
            timeout=timeout,
            env={"GIT_TERMINAL_PROMPT": "0", **os.environ},
        )
    except FileNotFoundError as exc:
        raise DeployError(f"{args[0]} is not installed") from exc
    except subprocess.TimeoutExpired as exc:
        raise DeployError(f"{args[0]} timed out after {timeout}s") from exc
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or f"{' '.join(args)} failed").strip()
        raise DeployError(detail)
    return proc.stdout.strip()


def _systemctl(*args: str) -> str:
    command = ["systemctl", *args]
    if os.geteuid() != 0:
        command = ["sudo", "-n", *command]
    return _command(command)


def _restart_service(service: str) -> None:
    _systemctl("restart", service)


def _service_active(service: str) -> bool:
    try:
        _systemctl("is-active", "--quiet", service)
        return True
    except DeployError:
        return False


def _health_ok(raw: dict) -> bool:
    host = raw.get("health_host")
    port = raw.get("health_port")
    if not host or not port:
        return True
    path = str(raw.get("health_path") or "/health")
    if not path.startswith("/"):
        path = "/" + path
    url = f"http://{host}:{port}{path}"
    try:
        with urllib.request.urlopen(url, timeout=2) as response:
            if response.status != 200:
                return False
            body = response.read(4096).decode("utf-8", "replace")
        try:
            data = json.loads(body)
        except json.JSONDecodeError:
            return True
        return not isinstance(data, dict) or data.get("ok", True) is not False
    except (OSError, urllib.error.URLError, ValueError):
        return False


def _wait_healthy(raw: dict, service: str, timeout: int = 20) -> None:
    deadline = time.monotonic() + timeout
    while True:
        if _service_active(service) and _health_ok(raw):
            return
        if time.monotonic() >= deadline:
            raise DeployError(
                f"service {service} did not become active and healthy within {timeout}s"
            )
        time.sleep(0.5)


def _commit_exists(checkout: Path, commit: str) -> bool:
    try:
        wt.git(["cat-file", "-e", f"{commit}^{{commit}}"], cwd=checkout, timeout=30)
        return True
    except wt.WorktreeError:
        return False


def _changed_files(checkout: Path, before: str, after: str) -> list[str]:
    output = _git(["diff", "--name-only", before, after], cwd=checkout)
    return [line.strip() for line in output.splitlines() if line.strip()]


def _watched(path: str, patterns: list[str]) -> bool:
    normalized = path.replace("\\", "/")
    for pattern in patterns:
        entry = str(pattern).strip().replace("\\", "/").strip("/")
        if not entry:
            continue
        if normalized == entry or normalized.startswith(entry + "/"):
            return True
    return False


def _deploy(cfg, repo: str, base: str) -> dict:
    raw = _config(cfg, repo)
    if not raw:
        return {"status": "skipped", "restarted": False}
    checkout_raw = raw.get("checkout")
    service = raw.get("service")
    if not checkout_raw or not service:
        return {
            "status": "failed",
            "restarted": False,
            "error": "post_merge needs both checkout and service",
        }
    checkout = Path(str(checkout_raw)).expanduser()
    watch_paths = raw.get("watch_paths") or []
    if not isinstance(watch_paths, list):
        watch_paths = [watch_paths]

    state_dir = Path(cfg.state_dir) / "post_merge"
    state_dir.mkdir(parents=True, exist_ok=True)
    name = _safe_repo(repo)
    marker_path = state_dir / f"{name}.json"
    lock_path = state_dir / f"{name}.lock"
    with open(lock_path, "w", encoding="utf-8") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            if not checkout.exists():
                raise DeployError(f"checkout does not exist: {checkout}")
            if _git(["status", "--porcelain"], cwd=checkout):
                raise DeployError(f"checkout has uncommitted changes: {checkout}")
            marker = _load_marker(marker_path)
            current = _git(["rev-parse", "HEAD"], cwd=checkout)
            _git(
                ["fetch", "origin", f"+refs/heads/{base}:refs/remotes/origin/{base}"],
                cwd=checkout,
                timeout=600,
            )
            target = _git(["rev-parse", f"origin/{base}"], cwd=checkout)
            if current != target:
                try:
                    wt.git(
                        ["merge-base", "--is-ancestor", current, target],
                        cwd=checkout,
                    )
                except wt.WorktreeError as exc:
                    raise DeployError(
                        f"checkout cannot fast-forward from {current[:12]} to {target[:12]}"
                    ) from exc
                _git(["merge", "--ff-only", target], cwd=checkout, timeout=600)

            marker_commit = marker.get("commit")
            force_restart = not isinstance(marker_commit, str) or not marker_commit
            before = marker_commit if isinstance(marker_commit, str) else current
            if before and not _commit_exists(checkout, before):
                before = current
                force_restart = True
            changed = _changed_files(checkout, before, target) if before != target else []
            watched = [path for path in changed if _watched(path, watch_paths)]
            restart = force_restart or bool(watched)
            if restart:
                _restart_service(str(service))
                _wait_healthy(raw, str(service))
            _write_marker(
                marker_path,
                {
                    "repo": repo,
                    "commit": target,
                    "service": str(service),
                    "restarted": restart,
                    "updated": int(time.time()),
                },
            )
            return {
                "status": "restarted" if restart else "unchanged",
                "restarted": restart,
                "commit": target,
                "changed": watched,
            }
        except (DeployError, OSError) as exc:
            return {"status": "failed", "restarted": False, "error": str(exc)}
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


def run(cfg, repo: str, base: str = "main") -> dict:
    """Deploy a merged base revision according to the project's post_merge config."""
    try:
        return _deploy(cfg, repo, base)
    except Exception as exc:  # noqa: BLE001 - a deploy failure becomes state, not a crash
        return {"status": "failed", "restarted": False, "error": str(exc)}
