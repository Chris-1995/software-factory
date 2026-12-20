import json
import subprocess
from pathlib import Path

from software_factory import post_merge
from software_factory.config import Config

REPO = "Chris-1995/agent-everywhere"


def _git(cwd: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True
    )
    return proc.stdout.strip()


def _commit(repo: Path, path: str, text: str, message: str) -> str:
    target = repo / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    _git(repo, "add", path)
    _git(repo, "commit", "-m", message)
    return _git(repo, "rev-parse", "HEAD")


def _setup(tmp_path: Path):
    remote = tmp_path / "remote.git"
    _git(tmp_path, "init", "--bare", "-b", "main", str(remote))
    seed = tmp_path / "seed"
    _git(tmp_path, "clone", str(remote), str(seed))
    _git(seed, "config", "user.name", "Test")
    _git(seed, "config", "user.email", "test@example.com")
    _commit(seed, "bridge.py", "print('v1')\n", "base")
    _commit(seed, "README.md", "readme\n", "readme")
    _git(seed, "push", "-u", "origin", "main")
    checkout = tmp_path / "checkout"
    _git(tmp_path, "clone", str(remote), str(checkout))
    return remote, seed, checkout


def _config(tmp_path: Path, checkout: Path) -> Config:
    return Config(
        raw={
            "paths": {"state": str(tmp_path / "state")},
            "projects": {
                REPO: {
                    "post_merge": {
                        "checkout": str(checkout),
                        "service": "agent-everywhere.service",
                        "watch_paths": ["bridge.py", "deploy/"],
                        "health_host": "127.0.0.1",
                        "health_port": 8787,
                        "health_path": "/health",
                    }
                }
            },
        }
    )


def _fake_service(monkeypatch, restarts: list[str], failures: list[str] | None = None):
    def restart(service: str):
        restarts.append(service)
        if failures:
            raise post_merge.DeployError(failures.pop(0))

    monkeypatch.setattr(post_merge, "_restart_service", restart)
    monkeypatch.setattr(post_merge, "_wait_healthy", lambda raw, service: None)


def test_first_run_fast_forwards_and_restarts(tmp_path, monkeypatch):
    _, seed, checkout = _setup(tmp_path)
    restarts: list[str] = []
    _fake_service(monkeypatch, restarts)

    result = post_merge.run(_config(tmp_path, checkout), REPO, "main")

    assert result["status"] == "restarted"
    assert result["restarted"] is True
    assert restarts == ["agent-everywhere.service"]
    assert _git(checkout, "rev-parse", "HEAD") == _git(seed, "rev-parse", "HEAD")
    marker = json.loads(
        (tmp_path / "state" / "post_merge" / "Chris-1995__agent-everywhere.json").read_text()
    )
    assert marker["commit"] == _git(seed, "rev-parse", "HEAD")


def test_unchanged_and_unwatched_merges_do_not_restart(tmp_path, monkeypatch):
    _, seed, checkout = _setup(tmp_path)
    restarts: list[str] = []
    _fake_service(monkeypatch, restarts)
    cfg = _config(tmp_path, checkout)

    post_merge.run(cfg, REPO, "main")
    restarts.clear()

    result = post_merge.run(cfg, REPO, "main")
    assert result["status"] == "unchanged"
    assert result["restarted"] is False
    assert restarts == []

    _commit(seed, "README.md", "readme v2\n", "docs")
    _git(seed, "push", "origin", "main")
    result = post_merge.run(cfg, REPO, "main")
    assert result["status"] == "unchanged"
    assert result["changed"] == []
    assert restarts == []
    assert _git(checkout, "rev-parse", "HEAD") == _git(seed, "rev-parse", "HEAD")


def test_bridge_change_restarts_once_after_fast_forward(tmp_path, monkeypatch):
    _, seed, checkout = _setup(tmp_path)
    restarts: list[str] = []
    _fake_service(monkeypatch, restarts)
    cfg = _config(tmp_path, checkout)

    post_merge.run(cfg, REPO, "main")
    restarts.clear()
    _commit(seed, "bridge.py", "print('v2')\n", "bridge fix")
    _git(seed, "push", "origin", "main")

    result = post_merge.run(cfg, REPO, "main")

    assert result["status"] == "restarted"
    assert result["changed"] == ["bridge.py"]
    assert restarts == ["agent-everywhere.service"]
    assert "v2" in (checkout / "bridge.py").read_text()


def test_deploy_directory_is_watched(tmp_path, monkeypatch):
    _, seed, checkout = _setup(tmp_path)
    restarts: list[str] = []
    _fake_service(monkeypatch, restarts)
    cfg = _config(tmp_path, checkout)

    post_merge.run(cfg, REPO, "main")
    restarts.clear()
    _commit(seed, "deploy/agent-everywhere.service", "[Service]\n", "unit")
    _git(seed, "push", "origin", "main")

    result = post_merge.run(cfg, REPO, "main")
    assert result["status"] == "restarted"
    assert restarts == ["agent-everywhere.service"]


def test_dirty_checkout_fails_without_restart(tmp_path, monkeypatch):
    _, _, checkout = _setup(tmp_path)
    restarts: list[str] = []
    _fake_service(monkeypatch, restarts)
    (checkout / "bridge.py").write_text("dirty\n")

    result = post_merge.run(_config(tmp_path, checkout), REPO, "main")

    assert result["status"] == "failed"
    assert "uncommitted changes" in result["error"]
    assert restarts == []


def test_failed_restart_keeps_marker_for_retry(tmp_path, monkeypatch):
    _, seed, checkout = _setup(tmp_path)
    restarts: list[str] = []
    _fake_service(monkeypatch, restarts)
    cfg = _config(tmp_path, checkout)
    post_merge.run(cfg, REPO, "main")
    restarts.clear()

    def fail(service: str):
        restarts.append(service)
        raise post_merge.DeployError("restart failed")

    monkeypatch.setattr(post_merge, "_restart_service", fail)
    _commit(seed, "bridge.py", "print('v2')\n", "bridge fix")
    _git(seed, "push", "origin", "main")

    failed = post_merge.run(cfg, REPO, "main")
    assert failed["status"] == "failed"
    assert "restart failed" in failed["error"]
    assert restarts == ["agent-everywhere.service"]

    _fake_service(monkeypatch, restarts)
    retry = post_merge.run(cfg, REPO, "main")
    assert retry["status"] == "restarted"
    assert restarts == ["agent-everywhere.service", "agent-everywhere.service"]


def test_unhealthy_service_fails_deploy(tmp_path, monkeypatch):
    _, _, checkout = _setup(tmp_path)
    restarts: list[str] = []
    _fake_service(monkeypatch, restarts)
    monkeypatch.setattr(
        post_merge,
        "_wait_healthy",
        lambda raw, service: (_ for _ in ()).throw(post_merge.DeployError("not healthy")),
    )

    result = post_merge.run(_config(tmp_path, checkout), REPO, "main")

    assert result["status"] == "failed"
    assert "not healthy" in result["error"]


def test_unconfigured_project_is_skipped(tmp_path):
    cfg = Config(raw={"paths": {"state": str(tmp_path / "state")}})
    assert post_merge.run(cfg, REPO, "main") == {
        "status": "skipped",
        "restarted": False,
    }


def test_health_check_accepts_ok_json(monkeypatch):
    class Response:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self, _limit):
            return b'{"ok": true}'

    monkeypatch.setattr(post_merge.urllib.request, "urlopen", lambda url, timeout=2: Response())
    raw = {"health_host": "127.0.0.1", "health_port": 8787, "health_path": "/health"}
    assert post_merge._health_ok(raw) is True
