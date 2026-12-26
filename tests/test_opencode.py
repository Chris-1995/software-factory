from pathlib import Path

from software_factory import opencode


def _script(tmp_path: Path, first: str, models: str = "model") -> tuple[Path, Path]:
    counter = tmp_path / "count"
    script = tmp_path / "fake-opencode"
    script.write_text(
        "#!/bin/sh\n"
        'if [ "$1" = "models" ]; then\n'
        f"  printf '%s\\n' {models}\n"
        "  exit 0\n"
        "fi\n"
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


def _models_binary(tmp_path: Path, listing: str) -> Path:
    script = tmp_path / "models-opencode"
    script.write_text(
        "#!/bin/sh\n"
        'if [ "$1" = "models" ]; then\n'
        f"  printf '%s\\n' {listing}\n"
        "  exit 0\n"
        "fi\n"
        "exit 0\n",
        encoding="utf-8",
    )
    script.chmod(0o755)
    return script


def test_resolve_model_keeps_configured_model_when_listed(tmp_path):
    binary = _models_binary(tmp_path, "opencode-go/deepseek-v4.1-flash opencode/x-free")
    assert opencode.resolve_model("opencode-go/deepseek-v4.1-flash", str(binary)) == (
        "opencode-go/deepseek-v4.1-flash"
    )


def test_resolve_model_prefers_free_model_from_same_provider(tmp_path):
    binary = _models_binary(
        tmp_path,
        "opencode/x-free opencode-go/iceman-contributor-free anthropic/claude",
    )
    assert opencode.resolve_model("opencode-go/gone", str(binary)) == (
        "opencode-go/iceman-contributor-free"
    )


def test_resolve_model_falls_back_to_any_free_model(tmp_path):
    binary = _models_binary(tmp_path, "anthropic/claude opencode/flint-v1.1-free")
    assert opencode.resolve_model("opencode-go/gone", str(binary)) == (
        "opencode/flint-v1.1-free"
    )


def test_resolve_model_keeps_preferred_when_nothing_is_available(tmp_path):
    binary = _models_binary(tmp_path, "anthropic/claude")
    assert opencode.resolve_model("opencode-go/gone", str(binary)) == "opencode-go/gone"


def test_agent_run_uses_the_free_fallback_model(tmp_path):
    calls = tmp_path / "args"
    script = tmp_path / "fake-opencode"
    script.write_text(
        "#!/bin/sh\n"
        'if [ "$1" = "models" ]; then\n'
        "  echo opencode-go/iceman-contributor-free\n"
        "  exit 0\n"
        "fi\n"
        f'printf "%s\\n" "$@" > "{calls}"\n'
        "exit 0\n",
        encoding="utf-8",
    )
    script.chmod(0o755)
    result = opencode.run(
        role="review",
        prompt="prompt",
        cwd=tmp_path,
        model="opencode-go/gone",
        run_dir=tmp_path / "run",
        timeout_minutes=1,
        binary=str(script),
    )
    assert result.ok
    argv = calls.read_text().splitlines()
    assert argv[argv.index("--model") + 1] == "opencode-go/iceman-contributor-free"
