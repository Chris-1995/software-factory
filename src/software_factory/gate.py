"""The no-mistakes gate.

The factory has already pushed the branch and opened the pull request. The gate
validates that final commit in a persistent checkout; push, PR and CI are skipped
because the factory owns them. The result decides whether auto-merge may run.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

WAIT = "20m"


@dataclass
class GateResult:
    status: str  # "passed", "failed", "uninitialized", "missing"
    ok: bool
    output: str = ""

    @property
    def missing(self) -> bool:
        return self.status == "missing"


def _call(args: list[str], cwd: Path, timeout: int) -> tuple[int, str]:
    try:
        proc = subprocess.run(
            args,
            cwd=str(cwd),
            capture_output=True,
            text=True,
            timeout=timeout,
            env={"GIT_TERMINAL_PROMPT": "0", **os.environ},
        )
        return proc.returncode, (proc.stdout or "") + (proc.stderr or "")
    except subprocess.TimeoutExpired:
        return 124, f"timed out after {max(1, timeout // 60)} minutes"
    except OSError as exc:
        return 127, str(exc)


def _uninitialized(text: str) -> bool:
    lowered = text.lower()
    return "not initialized" in lowered or "no gate" in lowered


def _bounded_wait_elapsed(text: str) -> bool:
    """True when `axi run --wait` ended while the daemon run keeps going."""
    lowered = text.lower()
    return (
        "elapsed while driving the run" in lowered
        or "run: running" in lowered
        or lowered.startswith("run: running")
    )


def run_gate(
    worktree: Path,
    intent_path: Path,
    config,
    log_path: Path,
) -> GateResult:
    binary = str(config.get("gate", "binary", default="no-mistakes"))
    if shutil.which(binary) is None:
        return GateResult(status="missing", ok=False, output=f"{binary} is not installed")

    skip = str(config.get("gate", "skip_steps", default="push,pr,ci"))
    timeout = int(config.get("run", "timeout_minutes", default=90)) * 60
    deadline = time.monotonic() + timeout
    args = [
        binary,
        "axi",
        "run",
        "--intent-file",
        str(intent_path),
        "--skip",
        skip,
        "--yes",
        "--wait",
        WAIT,
    ]
    init_args = [binary, "init", "--skip-user-skill"]

    def remaining() -> int:
        return max(1, int(deadline - time.monotonic()))

    parts: list[str] = []

    code, output = _call(args, worktree, remaining())
    parts.append(output)

    if code != 0 and _uninitialized(output):
        init_code, init_output = _call(init_args, worktree, min(300, remaining()))
        parts.append(f"--- no-mistakes init ({init_code}) ---\n{init_output}")
        if init_code == 0:
            code, output = _call(args, worktree, remaining())
            parts.append(f"--- gate retry ({code}) ---\n{output}")
        else:
            code, output = init_code, init_output

    # A bounded `--wait` hold ending is not a failed run. Reattach while the
    # daemon run is still going; only the overall timeout ends the loop.
    while code != 0 and _bounded_wait_elapsed(output) and time.monotonic() < deadline:
        code, output = _call(args, worktree, remaining())
        parts.append(f"--- gate reattach ({code}) ---\n{output}")

    log = "\n\n".join(parts)
    log_path.write_text(log, encoding="utf-8")
    if code == 0:
        return GateResult(status="passed", ok=True, output=log)
    if _uninitialized(output):
        return GateResult(status="uninitialized", ok=False, output=log)
    return GateResult(status="failed", ok=False, output=log)
