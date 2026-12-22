from software_factory import gate
from software_factory.config import Config

CONFIG = Config(
    raw={
        "gate": {"binary": "no-mistakes", "skip_steps": "push,pr,ci"},
        "run": {"timeout_minutes": 90},
    }
)


def _stub(monkeypatch, script, calls, status="run:\n  status: completed\n  head_sha: aaaaaaaaaaaa\n", head="aaaaaaaaaaaa"):
    def fake_call(args, cwd, timeout):
        if args[:2] == ["git", "rev-parse"]:
            return 0, head + "\n"
        if args[1:3] == ["axi", "status"]:
            return 0, status
        calls.append(list(args))
        return script(len(calls), args)

    monkeypatch.setattr(gate, "_call", fake_call)
    monkeypatch.setattr(gate.shutil, "which", lambda binary: "/usr/bin/no-mistakes")


def _run(tmp_path, monkeypatch, script, status="run:\n  status: completed\n  head_sha: aaaaaaaaaaaa\n", head="aaaaaaaaaaaa"):
    calls = []
    _stub(monkeypatch, script, calls, status=status, head=head)
    log_path = tmp_path / "gate.log"
    result = gate.run_gate(tmp_path, tmp_path / "intent.md", CONFIG, log_path)
    return result, calls, log_path.read_text()


def test_bounded_wait_reattaches_until_finished(tmp_path, monkeypatch):
    def script(call, args):
        if call == 1:
            return 1, "error: repo not initialized (run 'no-mistakes init' first)"
        if args[1] == "init":
            return 0, "Gate already initialized (refreshed)"
        if call == 3:
            return 1, (
                "error: wait of 20m0s elapsed while driving the run\n"
                "help[3]: This bounded hold ended; it is not a pipeline failure.\n"
                "run: running\n  review: completed\n  test: running\n"
            )
        return 0, "run: completed\n  test: completed\n"

    result, calls, log = _run(tmp_path, monkeypatch, script)
    assert result.status == "passed"
    assert result.ok
    assert len(calls) == 4
    assert calls[1][1] == "init"
    assert calls[2][1:3] == ["axi", "run"]
    assert calls[3][1:3] == ["axi", "run"]
    assert "gate reattach" in log
    assert "run: completed" in log


def test_earlier_not_initialized_text_does_not_mark_later_failure(tmp_path, monkeypatch):
    def script(call, args):
        if call == 1:
            return 1, "error: repo not initialized (run 'no-mistakes init' first)"
        if args[1] == "init":
            return 0, "Gate already initialized"
        return 1, "error: review rejected the change\nrun: failed\n"

    result, calls, _ = _run(tmp_path, monkeypatch, script)
    assert result.status == "failed"
    assert not result.ok
    assert len(calls) == 3


def test_bounded_wait_stops_at_overall_timeout(tmp_path, monkeypatch):
    config = Config(
        raw={
            "gate": {"binary": "no-mistakes", "skip_steps": "push,pr,ci"},
            "run": {"timeout_minutes": 0},
        }
    )

    def script(call, args):
        return 1, (
            "error: wait of 20m0s elapsed while driving the run\n"
            "run: running\n"
        )

    calls = []
    _stub(monkeypatch, script, calls)
    result = gate.run_gate(tmp_path, tmp_path / "intent.md", config, tmp_path / "gate.log")
    assert result.status == "failed"
    assert len(calls) == 1


def test_local_build_false_skips_test_step(tmp_path, monkeypatch):
    config = Config(
        raw={
            "gate": {"binary": "no-mistakes", "skip_steps": "push,pr,ci"},
            "run": {"timeout_minutes": 90, "local_build": False},
        }
    )

    def script(call, args):
        return 0, "run: completed\n"

    calls = []
    _stub(monkeypatch, script, calls)
    result = gate.run_gate(tmp_path, tmp_path / "intent.md", config, tmp_path / "gate.log")
    assert result.status == "passed"
    skip = calls[0][calls[0].index("--skip") + 1]
    assert skip == "push,pr,ci,test"


def test_stale_running_gate_is_aborted(tmp_path, monkeypatch):
    def script(call, args):
        if args[1:3] == ["axi", "abort"]:
            return 0, "run aborted"
        return 0, "run: completed\n"

    status = "run:\n  status: running\n  head_sha: bbbbbbbbbbbb\n"
    result, calls, log = _run(tmp_path, monkeypatch, script, status=status)
    assert result.status == "passed"
    assert calls[0][1:3] == ["axi", "abort"]
    assert calls[1][1:3] == ["axi", "run"]
    assert "aborted stale gate run" in log


def test_failed_abort_stops_before_starting_new_run(tmp_path, monkeypatch):
    def script(call, args):
        if args[1:3] == ["axi", "abort"]:
            return 1, "could not abort"
        return 0, "run: completed\n"

    status = "run:\n  status: running\n  head_sha: bbbbbbbbbbbb\n"
    result, calls, log = _run(tmp_path, monkeypatch, script, status=status)
    assert result.status == "failed"
    assert len(calls) == 1
    assert calls[0][1:3] == ["axi", "abort"]
    assert "could not abort" in log


def test_running_gate_at_same_head_is_not_aborted(tmp_path, monkeypatch):
    def script(call, args):
        return 0, "run: completed\n"

    status = "run:\n  status: running\n  head_sha: aaaaaaaaaaaa\n"
    result, calls, _ = _run(tmp_path, monkeypatch, script, status=status)
    assert result.status == "passed"
    assert calls[0][1:3] == ["axi", "run"]


def test_blocked_branch_sync_is_recovered_before_retrying(tmp_path, monkeypatch):
    def script(call, args):
        if args[1:3] == ["axi", "sync"]:
            return 0, "branch_sync:\n  safety: gate_ready\n"
        if call == 1:
            return 1, (
                "branch_sync:\n  safety: blocked_recover_manual_reconciliation\n"
                "error: the run finished completed but its preserved recovery evidence "
                "cannot be used safely\n"
            )
        return 0, "run: completed\n"

    result, calls, log = _run(tmp_path, monkeypatch, script)
    assert result.status == "passed"
    assert calls[0][1:3] == ["axi", "run"]
    assert calls[1][1:5] == ["axi", "sync", "--recover", "--keep-local"]
    assert calls[2][1:3] == ["axi", "run"]
    assert "sync recovery" in log


def test_parked_gate_has_its_own_status(tmp_path, monkeypatch):
    def script(call, args):
        return 1, "run: parked\nreason: review warnings need an answer\n"

    result, calls, _ = _run(tmp_path, monkeypatch, script)
    assert result.status == "parked"
    assert not result.ok


def test_small_change_skips_gate():
    from software_factory.merge import DiffStats

    config = Config(raw={"gate": {"min_lines": 200, "min_files": 5}})
    small = DiffStats(files=["src/a.ts", "src/b.ts"], added=80, deleted=20)
    assert gate.skip_reason(small, config)
    assert "100 changed lines in 2 files" in gate.skip_reason(small, config)

    many_lines = DiffStats(files=["src/a.ts"], added=201, deleted=0)
    assert gate.skip_reason(many_lines, config) is None

    many_files = DiffStats(files=[f"src/{i}.ts" for i in range(6)], added=10, deleted=0)
    assert gate.skip_reason(many_files, config) is None

    exact_limit = DiffStats(files=[f"src/{i}.ts" for i in range(5)], added=200, deleted=0)
    assert gate.skip_reason(exact_limit, config)
