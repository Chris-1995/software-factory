import json
import sqlite3
from types import SimpleNamespace

from langgraph.checkpoint.sqlite import SqliteSaver

from software_factory import cli, doctor
from software_factory.config import Config


def _checkpoint(tmp_path, thread, values):
    conn = sqlite3.connect(tmp_path / "checkpoints.sqlite", check_same_thread=False)
    saver = SqliteSaver(conn)
    saver.setup()
    checkpoint = {
        "v": 1,
        "id": "0001",
        "ts": "2026-12-26T20:00:00+00:00",
        "channel_values": values,
        "channel_versions": {},
        "versions_seen": {},
        "pending_sends": [],
    }
    saver.put(
        {"configurable": {"thread_id": thread, "checkpoint_ns": ""}},
        checkpoint,
        {"source": "loop", "step": 1, "parents": {}},
        {},
    )
    conn.commit()
    conn.close()


def _cfg(tmp_path, models=None):
    raw = {"paths": {"state": str(tmp_path)}}
    if models:
        raw["models"] = models
    return Config(raw=raw)


def _failed_state(tmp_path, thread="t-168"):
    return {
        "status": "failed",
        "error": "implementation failed: Model unavailable: opencode-go/gone",
        "failed_node": "implement",
        "round": 0,
        "run_dir": str(tmp_path / "runs" / thread),
    }


def test_checkpoint_states_reads_channel_values(tmp_path):
    _checkpoint(tmp_path, "t-168", _failed_state(tmp_path))
    states = doctor.checkpoint_states(_cfg(tmp_path))
    assert states["t-168"]["status"] == "failed"
    assert states["t-168"]["failed_node"] == "implement"


def test_sync_run_files_repairs_a_failed_run_without_run_file(tmp_path):
    _checkpoint(tmp_path, "t-168", _failed_state(tmp_path))
    states = doctor.checkpoint_states(_cfg(tmp_path))
    assert doctor.sync_run_files(_cfg(tmp_path), states) == ["t-168"]
    data = json.loads((tmp_path / "runs" / "t-168" / "run.json").read_text())
    assert data["status"] == "failed"
    assert data["failed_node"] == "implement"


def test_sync_run_files_keeps_a_merged_run_over_an_old_checkpoint(tmp_path):
    _checkpoint(tmp_path, "t-6", {"status": "needs_human", "error": "size", "round": 1})
    run_dir = tmp_path / "runs" / "t-6"
    run_dir.mkdir(parents=True)
    (run_dir / "run.json").write_text(json.dumps({"status": "merged", "round": 1}))
    states = doctor.checkpoint_states(_cfg(tmp_path))
    assert doctor.sync_run_files(_cfg(tmp_path), states) == []
    assert json.loads((run_dir / "run.json").read_text())["status"] == "merged"


def test_sync_run_files_dry_run_writes_nothing(tmp_path):
    _checkpoint(tmp_path, "t-168", _failed_state(tmp_path))
    states = doctor.checkpoint_states(_cfg(tmp_path))
    assert doctor.sync_run_files(_cfg(tmp_path), states, dry_run=True) == ["t-168"]
    assert not (tmp_path / "runs" / "t-168" / "run.json").exists()


def test_model_problems_names_a_missing_model_without_free_fallback(tmp_path, monkeypatch):
    cfg = _cfg(tmp_path, {"implementer": "opencode-go/x", "reviewer": "opencode-go/x", "gate": "opencode-go/x"})
    monkeypatch.setattr(doctor.opencode, "list_models", lambda binary: ["anthropic/claude"])
    problems = doctor.model_problems(cfg)
    assert len(problems) == 3
    assert "opencode-go/x" in problems[0]


def test_model_problems_accepts_a_free_fallback(tmp_path, monkeypatch):
    cfg = _cfg(tmp_path, {"implementer": "opencode-go/x", "reviewer": "opencode-go/x", "gate": "opencode-go/x"})
    monkeypatch.setattr(
        doctor.opencode, "list_models", lambda binary: ["opencode-go/iceman-contributor-free"]
    )
    assert doctor.model_problems(cfg) == []


def test_cmd_check_repairs_and_exits_zero(tmp_path, monkeypatch, capsys):
    _checkpoint(tmp_path, "t-168", _failed_state(tmp_path))
    cfg = _cfg(tmp_path, {"implementer": "opencode-go/x", "reviewer": "opencode-go/x", "gate": "opencode-go/x"})
    monkeypatch.setattr(cli, "load", lambda: cfg)
    monkeypatch.setattr(doctor.opencode, "list_models", lambda binary: ["opencode-go/x"])
    code = cli.cmd_check(SimpleNamespace(dry_run=False))
    assert code == 0
    assert "repaired t-168/run.json" in capsys.readouterr().out
    assert (tmp_path / "runs" / "t-168" / "run.json").exists()


def test_cmd_check_exits_one_when_no_model_is_usable(tmp_path, monkeypatch, capsys):
    cfg = _cfg(tmp_path, {"implementer": "opencode-go/x", "reviewer": "opencode-go/x", "gate": "opencode-go/x"})
    monkeypatch.setattr(cli, "load", lambda: cfg)
    monkeypatch.setattr(doctor.opencode, "list_models", lambda binary: ["anthropic/claude"])
    code = cli.cmd_check(SimpleNamespace(dry_run=False))
    assert code == 1
    assert "no free model" in capsys.readouterr().out
