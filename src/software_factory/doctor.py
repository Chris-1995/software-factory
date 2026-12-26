"""Deterministic checks: the checkpoint is the truth, run.json must say the same.

A run that failed or was killed before its node wrote run.json is invisible to
`factory status` and to factory-watch. `factory check` compares every checkpoint
with its run file, repairs the file, and checks that each configured role model is
listed by opencode or has a free fallback. No model call, no network.
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from . import nodes, opencode


def checkpoint_states(cfg) -> dict[str, dict]:
    """Latest checkpoint state per thread; {} when there is no checkpoint database."""
    path = cfg.state_dir / "checkpoints.sqlite"
    if not path.exists():
        return {}
    from langgraph.checkpoint.sqlite import SqliteSaver

    conn = sqlite3.connect(path, check_same_thread=False)
    try:
        saver = SqliteSaver(conn)
        threads = [
            row[0]
            for row in conn.execute("select distinct thread_id from checkpoints order by thread_id")
        ]
        states: dict[str, dict] = {}
        for thread in threads:
            try:
                tup = saver.get_tuple({"configurable": {"thread_id": thread}})
            except Exception:  # noqa: BLE001 - one broken checkpoint must not hide the rest
                continue
            values = dict(tup.checkpoint.get("channel_values") or {}) if tup else {}
            if values:
                states[thread] = values
        return states
    finally:
        conn.close()


def needs_sync(current: dict, values: dict) -> bool:
    """Only a failed checkpoint without a failed run file is repaired.

    A run merged by hand leaves its checkpoint behind at needs_human; syncing that
    would turn the merged run back into an open stop. A missing run file is always
    written, so no thread stays invisible to status and factory-watch.
    """
    if not current:
        return True
    return values.get("status") == "failed" and current.get("status") != "failed"


def sync_run_files(cfg, states: dict[str, dict], dry_run: bool = False) -> list[str]:
    """Repair run.json where the checkpoint knows a failure the file does not."""
    repaired = []
    for thread, values in sorted(states.items()):
        run_dir = Path(values.get("run_dir") or (cfg.state_dir / "runs" / thread))
        path = run_dir / "run.json"
        try:
            current = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            current = {}
        if not needs_sync(current, values):
            continue
        if not dry_run:
            nodes._save(run_dir, values)
        repaired.append(thread)
    return repaired


def model_problems(cfg) -> list[str]:
    """Role models that opencode does not list and that no free model would replace."""
    binary = str(cfg.get("opencode", "binary", default="opencode"))
    models = opencode.list_models(binary)
    if not models:
        return []
    problems = []
    for role in ("implementer", "reviewer", "gate"):
        preferred = str(cfg.get("models", role, default=""))
        if not preferred or preferred in models:
            continue
        if opencode.pick_free_model(models, preferred) is None:
            problems.append(f"{role}: {preferred} is not listed and no free model is available")
    return problems
