from software_factory.config import Config
from software_factory.merge import DiffStats, evaluate


CONFIG = Config(
    raw={
        "merge": {
            "max_lines": 200,
            "max_files": 5,
            "blocked_paths": ["migrations/", ".github/", "auth/"],
            "blocked_files": ["Dockerfile", "package-lock.json"],
        }
    }
)


def stats(files, added=10, deleted=2):
    return DiffStats(files=files, added=added, deleted=deleted)


def test_small_reversible_change_is_allowed():
    decision = evaluate(
        stats(["src/export.ts"]),
        CONFIG,
        approved=True,
        draft=False,
        gate_ok=True,
        ci_ok=True,
    )
    assert decision.allowed, decision.reasons


def test_draft_blocks():
    decision = evaluate(
        stats(["src/export.ts"]), CONFIG, approved=True, draft=True, gate_ok=True, ci_ok=True
    )
    assert not decision.allowed
    assert any("draft" in reason for reason in decision.reasons)


def test_too_many_lines_blocks():
    decision = evaluate(
        stats(["src/export.ts"], added=400),
        CONFIG,
        approved=True,
        draft=False,
        gate_ok=True,
        ci_ok=True,
    )
    assert not decision.allowed


def test_migration_blocks():
    decision = evaluate(
        stats(["migrations/0007_add_column.sql"]),
        CONFIG,
        approved=True,
        draft=False,
        gate_ok=True,
        ci_ok=True,
    )
    assert not decision.allowed
    assert any("blocked path" in reason for reason in decision.reasons)


def test_lockfile_blocks():
    decision = evaluate(
        stats(["package-lock.json"]),
        CONFIG,
        approved=True,
        draft=False,
        gate_ok=True,
        ci_ok=True,
    )
    assert not decision.allowed


def test_failed_gate_blocks():
    decision = evaluate(
        stats(["src/export.ts"]), CONFIG, approved=True, draft=False, gate_ok=False, ci_ok=True
    )
    assert not decision.allowed


def test_empty_diff_blocks():
    decision = evaluate(
        DiffStats(), CONFIG, approved=True, draft=False, gate_ok=True, ci_ok=True
    )
    assert not decision.allowed
