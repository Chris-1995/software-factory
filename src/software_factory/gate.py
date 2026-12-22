"""The no-mistakes gate.

The factory has already pushed the branch and opened the pull request. The gate
validates that final commit in a persistent checkout; push, PR and CI are skipped
because the factory owns them. The result decides whether auto-merge may run.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

WAIT = "20m"


def skip_reason(stats, config) -> str | None:
    """Return a reason when the change is too small for a no-mistakes pass.

    no-mistakes starts its own managed opencode server and runs review, test,
    docs and lint with an agent. Small reversible changes do not need that;
    review and CI already ran. The gate runs only when the change is larger
    than the configured thresholds (same shape as the auto-merge limit).
    """
    min_lines = int(config.get("gate", "min_lines", default=200))
    min_files = int(config.get("gate", "min_files", default=5))
    if stats.lines <= min_lines and len(stats.files) <= min_files:
        return (
            f"change is small ({stats.lines} changed lines in {len(stats.files)} files; "
            f"gate runs only above {min_lines} lines or {min_files} files)"
        )
    return None


def _skip_steps(config) -> str:
    skip = str(config.get("gate", "skip_steps", default="push,pr,ci"))
    steps = [part.strip() for part in skip.split(",") if part.strip()]
    if not config.local_build and "test" not in steps:
        steps.append("test")
    return ",".join(steps)


def _head(cwd: Path) -> str:
    code, out = _call(["git", "rev-parse", "HEAD"], cwd, 30)
    return out.strip() if code == 0 else ""


def _running_head(cwd: Path, binary: str) -> str:
    code, out = _call([binary, "axi", "status"], cwd, 60)
    if code != 0:
        return ""
    if not re.search(r"^\s*status:\s*running\s*$", out, re.MULTILINE):
        return ""
    match = re.search(r"^\s*head_sha:\s*([0-9a-fA-F]+)\s*$", out, re.MULTILINE) or re.search(
        r"^\s*head:\s*([0-9a-fA-F]+)\s*$", out, re.MULTILINE
    )
    return match.group(1) if match else ""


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


def _blocked_sync(text: str) -> bool:
    lowered = text.lower()
    return (
        "blocked_recover_manual_reconciliation" in lowered
        or "inspect_and_reconcile_manually" in lowered
    )


def _parked(text: str) -> bool:
    return bool(re.search(r"\bparked\b", text or "", re.IGNORECASE))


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

    skip = _skip_steps(config)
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

    head = _head(worktree)
    running = _running_head(worktree, binary)
    if running and head and not (head.startswith(running) or running.startswith(head)):
        abort_code, abort_output = _call([binary, "axi", "abort"], worktree, 60)
        parts.append(
            f"--- aborted stale gate run for {running[:8]} ({abort_code}) ---\n{abort_output}"
        )
        if abort_code != 0:
            log = "\n\n".join(parts)
            log_path.write_text(log, encoding="utf-8")
            return GateResult(status="failed", ok=False, output=log)

    code, output = _call(args, worktree, remaining())
    parts.append(output)

    if code != 0 and _blocked_sync(output):
        recover_code, recover_output = _call(
            [binary, "axi", "sync", "--recover", "--keep-local"], worktree, 120
        )
        parts.append(f"--- sync recovery ({recover_code}) ---\n{recover_output}")
        if recover_code == 0:
            code, output = _call(args, worktree, remaining())
            parts.append(f"--- gate retry after sync recovery ({code}) ---\n{output}")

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
    if _parked(output):
        return GateResult(status="parked", ok=False, output=log)
    return GateResult(status="failed", ok=False, output=log)
