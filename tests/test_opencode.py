from pathlib import Path

from software_factory import opencode


def _script(tmp_path: Path, first: str) -> tuple[Path, Path]:
    counter = tmp_path / "count"
    script = tmp_path / "fake-opencode"
    script.write_text(
        "#!/bin/sh\n"
        f'echo x >> "{counter}"\n'
        f'if [ "$(wc -l < "{counter}")" -eq 1 ]; then\n'
        f"  {first}\n"
        "fi\n"
        "echo done\n"
        "exit 0\n",
        encoding="utf-8",
    )
    script.chmod(0o755)
    return script, counter


def test_transient_tool_failure_is_retried(tmp_path):
    script, counter = _script(
        tmp_path, 'echo "Error: Failed to execute statement" >&2; exit 1;'
    )
    result = opencode.run(
        role="review",
        prompt="prompt",
        cwd=tmp_path,
        model="model",
        run_dir=tmp_path / "run",
        timeout_minutes=1,
        binary=str(script),
        retries=1,
        retry_delay=0,
    )
    assert result.ok
    assert len(counter.read_text().splitlines()) == 2


def test_ordinary_failure_is_not_retried(tmp_path):
    script, counter = _script(tmp_path, 'echo "Error: build failed" >&2; exit 1;')
    result = opencode.run(
        role="review",
        prompt="prompt",
        cwd=tmp_path,
        model="model",
        run_dir=tmp_path / "run",
        timeout_minutes=1,
        binary=str(script),
        retries=1,
        retry_delay=0,
    )
    assert not result.ok
    assert len(counter.read_text().splitlines()) == 1


def test_is_transient_matches_tool_unknown():
    result = opencode.AgentResult(
        role="review",
        ok=False,
        exit_code=1,
        output="",
        error="tool Unknown failed",
        log_path=Path("log"),
        seconds=0.0,
    )
    assert opencode.is_transient(result)
