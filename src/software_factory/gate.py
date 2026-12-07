"""The no-mistakes gate.

The factory has already pushed the branch and opened the pull request. The gate
validates that final commit in a persistent checkout; push, PR and CI are skipped
because the factory owns them. The result decides whether auto-merge may run.
"""
from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path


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
        return 124, f"timed out after {timeout // 60} minutes"
    except OSError as exc:
        return 127, str(exc)


def _uninitialized(text: str) -> bool:
    lowered = text.lower()
    return "not initialized" in lowered or "no gate" in lowered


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
        "20m",
    ]

    code, output = _call(args, worktree, timeout)
    if code != 0 and _uninitialized(output):
        init_code, init_output = _call(
            [binary, "init", "--skip-user-skill"], worktree, 300
        )
        output += f"\n\n--- no-mistakes init ({init_code}) ---\n{init_output}"
        code, second = _call(args, worktree, timeout)
        output += f"\n\n--- gate retry ({code}) ---\n{second}"

    log_path.write_text(output, encoding="utf-8")
    if code == 0:
        return GateResult(status="passed", ok=True, output=output)
    if _uninitialized(output):
        return GateResult(status="uninitialized", ok=False, output=output)
    return GateResult(status="failed", ok=False, output=output)
