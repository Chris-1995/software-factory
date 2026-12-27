from software_factory import cli


def test_retry_plan_review_goes_through_implement():
    previous, patch = cli.retry_plan(
        {"failed_node": "review", "status": "failed", "error": "review failed: x"}
    )
    assert previous == "implement"
    assert patch["status"] == "implemented"
    assert patch["error"] == ""


def test_retry_plan_falls_back_to_error_prefix():
    previous, patch = cli.retry_plan(
        {"status": "failed", "error": "implementation failed: 1"}
    )
    assert previous == "prepare"
    assert patch["status"] == "ready"


def test_retry_plan_gate_goes_through_checks():
    previous, patch = cli.retry_plan({"failed_node": "gate", "status": "failed"})
    assert previous == "checks"
    assert patch["ci"] == "passed"


def test_retry_plan_unknown_node_is_none():
    assert cli.retry_plan({"status": "failed", "error": "something else"}) is None


def test_continue_plan_draft_goes_back_to_implement():
    previous, patch = cli.continue_plan(
        {
            "status": "needs_human",
            "draft": True,
            "verdict": "changes_requested",
            "round": 3,
            "max_rounds": 3,
            "error": "round limit reached after 3 rounds; the pull request is a draft",
        }
    )
    assert previous == "prepare"
    assert patch["status"] == "ready"


def test_continue_plan_merge_failed_goes_through_open_pr():
    previous, patch = cli.continue_plan(
        {
            "status": "needs_human",
            "verdict": "approve",
            "ci": "passed",
            "gate": "passed",
            "error": "merge failed: head branch is not up to date with the base branch",
        }
    )
    assert previous == "open_pr"
    assert patch["status"] == "pr_open"


def test_continue_plan_conflict_goes_back_to_implement():
    previous, patch = cli.continue_plan(
        {
            "status": "needs_human",
            "verdict": "approve",
            "ci": "conflict",
            "base": "main",
            "error": "PR conflicts with main: merge it into the branch, resolve and push",
        }
    )
    assert previous == "prepare"
    assert patch["status"] == "ready"
    assert "conflicts with main" in patch["findings"][0]["detail"]


def test_continue_plan_missing_checks_goes_through_open_pr():
    previous, patch = cli.continue_plan(
        {
            "status": "needs_human",
            "verdict": "approve",
            "ci": "missing",
            "error": "CI has no checks",
        }
    )
    assert previous == "open_pr"
    assert patch["status"] == "pr_open"


def test_continue_plan_policy_stop_is_left_to_merge():
    values = {
        "status": "needs_human",
        "verdict": "approve",
        "ci": "passed",
        "gate": "passed",
        "error": "261 changed lines exceed 200",
    }
    assert cli.continue_plan(values) is None


def test_continue_plan_parked_gate_is_not_continued():
    values = {
        "status": "needs_human",
        "verdict": "approve",
        "ci": "passed",
        "gate": "parked",
        "error": "gate is parked; inspect with `no-mistakes axi status` and answer it",
    }
    assert cli.continue_plan(values) is None


from types import SimpleNamespace


class _FakeApp:
    def __init__(self, values):
        self.values = values
        self.updates = []

    def get_state(self, config):
        return SimpleNamespace(values=self.values, next=())

    def update_state(self, config, patch, as_node=None):
        self.updates.append((patch, as_node))


class _Cfg:
    def __init__(self, tmp_path):
        self.state_dir = tmp_path
        self.max_parallel = 1
        self.workspaces = tmp_path / "ws"

    def get(self, *keys, default=None):
        return default


def _policy_values(tmp_path):
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    return {
        "repo": "owner/repo",
        "base": "main",
        "branch": "factory/1-x",
        "worktree": str(tmp_path / "wt"),
        "run_dir": str(run_dir),
        "status": "needs_human",
        "verdict": "approve",
        "draft": False,
        "ci": "passed",
        "gate": "passed",
        "round": 1,
        "max_rounds": 3,
        "error": "261 changed lines exceed 200",
        "pr_number": 7,
        "pr_url": "https://example.test/pull/7",
        "findings": [],
    }


def test_cmd_merge_merges_a_policy_stop(tmp_path, monkeypatch, capsys):
    values = _policy_values(tmp_path)
    app = _FakeApp(values)
    saved = []
    merged = []

    class Workspace:
        def __init__(self, *args, **kwargs):
            pass

        def remove(self, path):
            saved.append(("removed", str(path)))

    monkeypatch.setattr(cli, "load", lambda **kwargs: _Cfg(tmp_path))
    monkeypatch.setattr(cli, "build", lambda checkpoint: app)
    monkeypatch.setattr(cli, "_checkpointer", lambda cfg: None)
    monkeypatch.setattr(cli.nodes_mod, "_sync_branch", lambda worktree, base, branch: ("current", ""))
    monkeypatch.setattr(cli.github, "merge_pr", lambda repo, number: merged.append((repo, number)))
    monkeypatch.setattr(cli.wt, "RepoWorkspace", Workspace)
    monkeypatch.setattr(cli.nodes_mod, "_save", lambda run_dir, state: saved.append(state["status"]))

    code = cli.cmd_merge(SimpleNamespace(thread="owner__repo-1"))

    assert code == 0
    assert merged == [("owner/repo", 7)]
    assert app.updates and app.updates[0][0]["status"] == "merged"
    assert app.updates[0][0]["merge_override"] is True
    assert app.updates[0][0]["post_merge"] == "skipped"
    assert "merged" in capsys.readouterr().out


def test_cmd_merge_leaves_a_conflict_for_continue(tmp_path, monkeypatch, capsys):
    values = _policy_values(tmp_path)
    app = _FakeApp(values)
    saved = []

    monkeypatch.setattr(cli, "load", lambda **kwargs: _Cfg(tmp_path))
    monkeypatch.setattr(cli, "build", lambda checkpoint: app)
    monkeypatch.setattr(cli, "_checkpointer", lambda cfg: None)
    monkeypatch.setattr(
        cli.nodes_mod,
        "_sync_branch",
        lambda worktree, base, branch: (
            "conflict",
            "branch conflicts with origin/main: merge main into the branch, resolve the conflicts and push",
        ),
    )
    monkeypatch.setattr(cli.nodes_mod, "_save", lambda run_dir, state: saved.append(state))

    code = cli.cmd_merge(SimpleNamespace(thread="owner__repo-1"))

    assert code == 1
    patch, node = app.updates[0]
    assert node == "decide"
    assert patch["status"] == "needs_human"
    assert patch["ci"] == "conflict"
    assert patch["needs_human"] is None
    assert saved and saved[0]["ci"] == "conflict"
    previous, plan = cli.continue_plan({**values, **patch})
    assert previous == "prepare"
    assert plan["status"] == "ready"
    assert "conflicts with main" in plan["findings"][0]["detail"]


def test_cmd_merge_refuses_a_blocker_stop(tmp_path, monkeypatch, capsys):
    values = _policy_values(tmp_path)
    values["error"] = "gate is parked"
    values["gate"] = "parked"
    app = _FakeApp(values)
    monkeypatch.setattr(cli, "load", lambda: _Cfg(tmp_path))
    monkeypatch.setattr(cli, "build", lambda checkpoint: app)
    monkeypatch.setattr(cli, "_checkpointer", lambda cfg: None)

    code = cli.cmd_merge(SimpleNamespace(thread="owner__repo-1"))

    assert code == 1
    assert "policy stop" in capsys.readouterr().out


def test_cmd_continue_adds_rounds_and_rewinds(tmp_path, monkeypatch, capsys):
    values = {
        "status": "needs_human",
        "draft": True,
        "verdict": "changes_requested",
        "round": 3,
        "max_rounds": 3,
        "error": "round limit reached after 3 rounds; the pull request is a draft",
        "findings": [],
    }
    app = _FakeApp(values)
    streamed = []

    def fake_stream(app_, payload, config):
        streamed.append(payload)
        return {"status": "needs_human"}

    monkeypatch.setattr(cli, "load", lambda: _Cfg(tmp_path))
    monkeypatch.setattr(cli, "build", lambda checkpoint: app)
    monkeypatch.setattr(cli, "_checkpointer", lambda cfg: None)
    monkeypatch.setattr(cli, "_stream", fake_stream)

    code = cli.cmd_continue(SimpleNamespace(thread="owner__repo-1", rounds=3))

    assert code == 0
    patch, as_node = app.updates[0]
    assert as_node == "prepare"
    assert patch["max_rounds"] == 6
    assert streamed == [None]
    assert "3 more rounds" in capsys.readouterr().out


def test_cmd_batch_runs_issues_in_order(monkeypatch):
    calls = []

    def fake_run(args):
        calls.append((args.issue, args.rounds))
        return 0 if "ok" in args.issue else 1

    monkeypatch.setattr(cli, "cmd_run", fake_run)
    code = cli.cmd_batch(
        SimpleNamespace(
            issues=["https://x/ok/1", "https://x/bad/2", "https://x/ok/3"],
            detach=False,
            rounds=5,
        )
    )
    assert code == 1
    assert [item[0] for item in calls] == [
        "https://x/ok/1",
        "https://x/bad/2",
        "https://x/ok/3",
    ]
    assert all(item[1] == 5 for item in calls)


def test_detach_batch_uses_systemd_run(tmp_path, monkeypatch):
    commands = []

    def fake_systemd(command, capture_output=True, text=True, env=None):
        commands.append((command, env))
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(cli.shutil, "which", lambda name: "/usr/bin/systemd-run")
    monkeypatch.setattr(cli, "load", lambda: _Cfg(tmp_path))
    monkeypatch.setattr(cli.subprocess, "run", fake_systemd)

    code = cli._detach_batch(
        SimpleNamespace(issues=["https://x/1"], rounds=6, detach=True)
    )

    assert code == 0
    command, env = commands[0]
    assert command[0] == "systemd-run"
    assert "--user" in command and "--collect" in command
    assert "batch" in command and "--rounds" in command and "6" in command
    assert any(part.startswith("--property=StandardOutput=append:") for part in command)
    assert env["XDG_RUNTIME_DIR"]
    assert env["DBUS_SESSION_BUS_ADDRESS"].startswith("unix:path=")


def test_cmd_run_retries_a_failed_checkpoint(tmp_path, monkeypatch, capsys):
    values = {
        "status": "failed",
        "failed_node": "implement",
        "error": "implementation failed: Model unavailable: opencode-go/gone",
        "issue_url": "https://github.com/owner/repo/issues/1",
    }
    app = _FakeApp(values)
    streamed = []

    def fake_stream(app_, payload, config):
        streamed.append(payload)
        return {"status": "pr_open"}

    monkeypatch.setattr(cli, "load", lambda: _Cfg(tmp_path))
    monkeypatch.setattr(cli, "build", lambda checkpoint: app)
    monkeypatch.setattr(cli, "_checkpointer", lambda cfg: None)
    monkeypatch.setattr(cli, "_stream", fake_stream)

    code = cli.cmd_run(
        SimpleNamespace(
            issue="https://github.com/owner/repo/issues/1",
            restart=False,
            rounds=None,
        )
    )

    assert code == 0
    patch, as_node = app.updates[0]
    assert as_node == "prepare"
    assert patch["status"] == "ready"
    assert streamed == [None]
    assert "retrying failed node from prepare" in capsys.readouterr().out


def test_cmd_run_gives_up_on_a_failure_without_a_retry_plan(tmp_path, monkeypatch, capsys):
    values = {
        "status": "failed",
        "failed_node": "",
        "error": "something unexpected",
        "issue_url": "https://github.com/owner/repo/issues/1",
    }
    app = _FakeApp(values)
    monkeypatch.setattr(cli, "load", lambda: _Cfg(tmp_path))
    monkeypatch.setattr(cli, "build", lambda checkpoint: app)
    monkeypatch.setattr(cli, "_checkpointer", lambda cfg: None)

    code = cli.cmd_run(
        SimpleNamespace(
            issue="https://github.com/owner/repo/issues/1",
            restart=False,
            rounds=None,
        )
    )

    assert code == 1
    assert app.updates == []
    assert "cannot be retried automatically" in capsys.readouterr().out
