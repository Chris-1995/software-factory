"""The no-mistakes gate.

The factory has already pushed the branch and opened the pull request. The gate
validates that final commit locally; push, PR and CI are skipped because the
factory owns them. The result decides whether auto-merge may run.
"""
from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path


@dataclass
class GateResult:
    status: str  # "passed", "failed", "missing"
    ok: bool
    output: str = ""

    @property
    def missing(self) -> bool:
        return self.status == "missing"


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
    try:
        proc = subprocess.run(
            args,
            cwd=str(worktree),
            capture_output=True,
            text=True,
            timeout=timeout,
            env={"GIT_TERMINAL_PROMPT": "0", **__import__("os").environ},
        )
        output = (proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")
        code = proc.returncode
    except subprocess.TimeoutExpired as exc:
        output = f"gate timed out after {timeout // 60} minutes\n{exc}"
        code = 124

    log_path.write_text(output, encoding="utf-8")
    lowered = output.lower()
    if code != 0 and ("not initialized" in lowered or "no gate" in lowered):
        return GateResult(status="uninitialized", ok=False, output=output)
    return GateResult(status="passed" if code == 0 else "failed", ok=code == 0, output=output)
