"""Run one role as an opencode subprocess."""
from __future__ import annotations

import os
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path


@dataclass
class AgentResult:
    role: str
    ok: bool
    exit_code: int
    output: str
    error: str
    log_path: Path
    seconds: float


# opencode occasionally exits nonzero after a tool call broke while the server restarted
# or the sandbox hiccuped. Those runs leave no useful work and are safe to repeat once.
TRANSIENT_ERRORS = (
    "Failed to execute statement",
    "tool Unknown failed",
)


def is_transient(result: AgentResult) -> bool:
    text = f"{result.output}\n{result.error}"
    return not result.ok and any(marker in text for marker in TRANSIENT_ERRORS)


def available(binary: str = "opencode") -> bool:
    return shutil.which(binary) is not None


def list_models(binary: str = "opencode", timeout: float = 30.0) -> list[str]:
    """The models opencode offers right now; [] when the listing fails."""
    try:
        proc = subprocess.run(
            [binary, "models"], capture_output=True, text=True, timeout=timeout
        )
    except (OSError, subprocess.TimeoutExpired):
        return []
    if proc.returncode != 0:
        return []
    return [line.strip() for line in proc.stdout.splitlines() if line.strip()]


def pick_free_model(models: list[str], preferred: str) -> str | None:
    """First free model from the preferred provider, else the first free one."""
    provider = preferred.split("/", 1)[0] if "/" in preferred else ""
    free = [name for name in models if name.endswith("-free")]
    same = [name for name in free if name.split("/", 1)[0] == provider]
    return (same or free or [None])[0]


def resolve_model(preferred: str, binary: str = "opencode") -> str:
    """Preferred model when opencode lists it, else a free model it does list.

    A model that vanished from the subscription (\"Model unavailable\") would fail
    every run at the first agent call; checking the listing first turns that into a
    working free model, or leaves the configured name so the error still names it.
    """
    models = list_models(binary)
    if not models or preferred in models:
        return preferred
    free = pick_free_model(models, preferred)
    if free is None:
        return preferred
    print(f"model {preferred} is not listed; using free model {free}", flush=True)
    return free


def run(
    role: str,
    prompt: str,
    cwd: Path,
    model: str,
    run_dir: Path,
    timeout_minutes: int,
    binary: str = "opencode",
    standalone: bool = True,
    retries: int = 1,
    retry_delay: float = 2.0,
) -> AgentResult:
    """Write the prompt to disk and let opencode work on it inside `cwd`."""
    model = resolve_model(model, binary)
    result = _run_once(role, prompt, cwd, model, run_dir, timeout_minutes, binary, standalone)
    attempts = 0
    while is_transient(result) and attempts < retries:
        attempts += 1
        if retry_delay:
            time.sleep(retry_delay)
        result = _run_once(role, prompt, cwd, model, run_dir, timeout_minutes, binary, standalone)
    return result


def _run_once(
    role: str,
    prompt: str,
    cwd: Path,
    model: str,
    run_dir: Path,
    timeout_minutes: int,
    binary: str,
    standalone: bool,
) -> AgentResult:
    prompt_dir = run_dir / "prompts"
    prompt_dir.mkdir(parents=True, exist_ok=True)
    prompt_path = prompt_dir / f"{role}-{int(time.time())}.md"
    prompt_path.write_text(prompt, encoding="utf-8")

    log_path = run_dir / f"{role}.log"
    args = [binary, "run", "--auto", "--archived", "--model", model, "--file", str(prompt_path)]
    if standalone:
        args.append("--standalone")
    args.append(
        "Run the task in the attached prompt. Work only inside the current "
        "repository. Do not push and do not open a pull request."
    )

    started = time.monotonic()
    env = dict(os.environ)
    env.setdefault("GIT_TERMINAL_PROMPT", "0")
    env.setdefault("NO_COLOR", "1")
    try:
        proc = subprocess.run(
            args,
            cwd=str(cwd),
            capture_output=True,
            text=True,
            timeout=timeout_minutes * 60,
            env=env,
        )
        output, error, code = proc.stdout, proc.stderr, proc.returncode
    except FileNotFoundError:
        output, error, code = "", f"{binary} not found", 127
    except subprocess.TimeoutExpired as exc:
        output = (exc.stdout or "") if isinstance(exc.stdout, str) else ""
        error = f"timed out after {timeout_minutes} minutes"
        code = 124

    seconds = time.monotonic() - started
    log_path.write_text(
        f"$ {' '.join(args)}\n\n--- stdout ---\n{output}\n\n--- stderr ---\n{error}\n",
        encoding="utf-8",
    )
    return AgentResult(
        role=role,
        ok=code == 0,
        exit_code=code,
        output=output,
        error=error,
        log_path=log_path,
        seconds=seconds,
    )
