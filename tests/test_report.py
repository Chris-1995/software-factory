import json
from types import SimpleNamespace

from software_factory import cli, nodes, report


def _stats():
    return SimpleNamespace(lines=894, files=["a", "b"], added=800, deleted=94)


def test_build_and_render_lists_reasons_work_and_findings():
    state = {
        "round": 3,
        "max_rounds": 3,
        "verdict": "changes_requested",
        "ci": "not run",
        "gate": "not run",
        "branch": "factory/1-demo",
        "findings": [
            {"severity": "must_fix", "title": "Timings missing", "file": "docs/testing.md", "line": 150}
        ],
    }
    built = report.build(state, ["round limit reached after 3 rounds"], _stats())
    text = report.render(built)
    assert "round limit reached after 3 rounds" in text
    assert "rounds: 3/3" in text
    assert "review verdict: changes_requested" in text
    assert "894 changed lines" in text
    assert "[must_fix] Timings missing (docs/testing.md:150)" in text


def test_reasons_from_state_derives_old_draft_runs():
    values = {
        "status": "needs_human",
        "draft": True,
        "round": 3,
        "max_rounds": 3,
        "verdict": "changes_requested",
        "findings": [{"severity": "must_fix", "title": "x"}],
    }
    reasons = report.reasons_from_state(values)
    assert "round limit reached after 3 rounds" in reasons
    assert "review verdict is changes_requested" in reasons
    assert "the pull request is a draft" in reasons
    assert "1 must_fix finding(s) open" in reasons


def test_decide_draft_stores_report_and_posts_it(monkeypatch, tmp_path):
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    state = {
        "repo": "owner/repo",
        "base": "main",
        "branch": "factory/7-x",
        "run_dir": str(run_dir),
        "worktree": str(tmp_path),
        "round": 3,
        "max_rounds": 3,
        "draft": True,
        "verdict": "changes_requested",
        "findings": [{"severity": "must_fix", "title": "Timings missing"}],
        "pr_number": 7,
        "pr_url": "https://example.test/pull/7",
    }
    comments = []
    labels = []
    monkeypatch.setattr(nodes.github, "comment", lambda repo, pr, text: comments.append(text))
    monkeypatch.setattr(nodes.github, "add_label", lambda repo, pr, label: labels.append(label))
    monkeypatch.setattr(nodes.merge, "diff_stats", lambda worktree, ref: _stats())

    result = nodes.decide(state)

    assert result["status"] == "needs_human"
    assert "round limit reached after 3 rounds" in result["error"]
    assert result["needs_human"]["reasons"]
    assert comments and "Reasons:" in comments[0]
    assert "What was done:" in comments[0]
    assert "Timings missing" in comments[0]
    assert labels == ["factory:needs-human"]
    saved = json.loads((run_dir / "run.json").read_text())
    assert saved["needs_human"]["what_was_done"]["verdict"] == "changes_requested"


def test_cmd_status_prints_the_reason(tmp_path, monkeypatch, capsys):
    run_dir = tmp_path / "runs" / "owner__repo-7"
    run_dir.mkdir(parents=True)
    (run_dir / "run.json").write_text(
        json.dumps(
            {
                "status": "needs_human",
                "round": 3,
                "draft": True,
                "max_rounds": 3,
                "verdict": "changes_requested",
                "findings": [],
            }
        )
    )
    cfg = SimpleNamespace(state_dir=tmp_path)
    monkeypatch.setattr(cli, "load", lambda: cfg)
    assert cli.cmd_status(SimpleNamespace()) == 0
    out = capsys.readouterr().out
    assert "needs_human" in out
    assert "round limit reached after 3 rounds" in out


def test_cmd_why_prints_the_report(tmp_path, monkeypatch, capsys):
    run_dir = tmp_path / "runs" / "owner__repo-7"
    run_dir.mkdir(parents=True)
    (run_dir / "run.json").write_text(
        json.dumps(
            {
                "status": "needs_human",
                "round": 2,
                "max_rounds": 3,
                "error": "gate is failed",
            }
        )
    )
    cfg = SimpleNamespace(state_dir=tmp_path)
    monkeypatch.setattr(cli, "load", lambda: cfg)
    assert cli.cmd_why(SimpleNamespace(thread="owner__repo-7")) == 0
    out = capsys.readouterr().out
    assert "gate is failed" in out
    assert "What was done:" in out


def test_policy_stop_is_classified_and_gets_a_hint():
    values = {
        "status": "needs_human",
        "verdict": "approve",
        "draft": False,
        "ci": "passed",
        "gate": "passed",
        "round": 1,
        "max_rounds": 6,
        "error": "261 changed lines exceed 200; 8 files exceed 5",
    }
    assert report.is_policy_stop(values)
    assert report.render(report.load_report(values)).find("factory merge") != -1


def test_blocker_stop_is_not_a_policy_stop():
    values = {
        "status": "needs_human",
        "verdict": "approve",
        "draft": False,
        "ci": "passed",
        "gate": "passed",
        "error": "gate is parked",
    }
    assert not report.is_policy_stop(values)
