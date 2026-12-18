from software_factory import graph as graph_mod


def make_graph(monkeypatch, review_verdicts, ci_results=None):
    ci_results = ci_results or ["passed"]
    calls = {
        "implement": 0,
        "review": 0,
        "open_pr": 0,
        "checks": 0,
        "gate": 0,
        "decide": 0,
        "draft": None,
        "rounds": [],
    }

    def load_issue(state):
        return {"status": "issue_loaded", "max_rounds": 3, "round": 0, "verdict": ""}

    def prepare(state):
        return {"status": "ready"}

    def implement(state):
        calls["implement"] += 1
        return {"status": "implemented"}

    def review(state):
        index = calls["review"]
        calls["review"] += 1
        verdict = review_verdicts[min(index, len(review_verdicts) - 1)]
        calls["rounds"].append(state.get("round", 0) + 1)
        return {
            "status": "reviewed",
            "round": state.get("round", 0) + 1,
            "verdict": verdict,
            "findings": [] if verdict == "approve" else [{"title": "fix it"}],
            "summary": "summary",
        }

    def open_pr(state):
        calls["open_pr"] += 1
        calls["draft"] = state.get("verdict") != "approve"
        return {"status": "pr_open", "pr_number": 1, "draft": calls["draft"]}

    def check_ci(state):
        index = calls["checks"]
        calls["checks"] += 1
        outcome = ci_results[min(index, len(ci_results) - 1)]
        if outcome == "passed":
            return {"status": "checks_passed", "ci": "passed", "ci_summary": ""}
        if outcome == "failed":
            return {
                "status": "checks_failed",
                "ci": "failed",
                "ci_summary": "CI is not green",
                "findings": [{"title": "CI is not green"}],
            }
        return {"status": "checks_missing", "ci": "missing", "ci_summary": "CI has no checks"}

    def gate(state):
        calls["gate"] += 1
        return {"status": "gated", "gate": "passed"}

    def decide(state):
        calls["decide"] += 1
        if state.get("draft") or state.get("ci") in {"failed", "missing", "timeout"}:
            return {"status": "needs_human", "merged": False}
        if state.get("gate") != "passed":
            return {"status": "needs_human", "merged": False}
        return {"status": "merged", "merged": True}

    monkeypatch.setattr(graph_mod.nodes, "load_issue", load_issue)
    monkeypatch.setattr(graph_mod.nodes, "prepare", prepare)
    monkeypatch.setattr(graph_mod.nodes, "implement", implement)
    monkeypatch.setattr(graph_mod.nodes, "review", review)
    monkeypatch.setattr(graph_mod.nodes, "open_pr", open_pr)
    monkeypatch.setattr(graph_mod.nodes, "check_ci", check_ci)
    monkeypatch.setattr(graph_mod.nodes, "gate", gate)
    monkeypatch.setattr(graph_mod.nodes, "decide", decide)
    return graph_mod.build(), calls


def test_three_failed_rounds_end_in_draft(monkeypatch):
    app, calls = make_graph(monkeypatch, ["changes_requested"] * 5)
    result = app.invoke({"issue_url": "x"}, {"configurable": {"thread_id": "draft"}})
    assert calls["review"] == 3
    assert calls["open_pr"] == 1
    assert calls["draft"] is True
    assert calls["checks"] == 0
    assert calls["gate"] == 0
    assert result["status"] == "needs_human"


def test_approval_stops_after_one_round(monkeypatch):
    app, calls = make_graph(monkeypatch, ["approve"])
    app.invoke({"issue_url": "x"}, {"configurable": {"thread_id": "approve"}})
    assert calls["review"] == 1
    assert calls["open_pr"] == 1
    assert calls["checks"] == 1
    assert calls["gate"] == 1
    assert calls["draft"] is False


def test_second_round_approval(monkeypatch):
    app, calls = make_graph(monkeypatch, ["changes_requested", "approve"])
    app.invoke({"issue_url": "x"}, {"configurable": {"thread_id": "second"}})
    assert calls["review"] == 2
    assert calls["draft"] is False


def test_failed_ci_starts_another_round_then_gate(monkeypatch):
    app, calls = make_graph(
        monkeypatch, ["approve", "approve"], ci_results=["failed", "passed"]
    )
    result = app.invoke({"issue_url": "x"}, {"configurable": {"thread_id": "ci-fix"}})
    assert calls["review"] == 2
    assert calls["implement"] == 2
    assert calls["open_pr"] == 2
    assert calls["checks"] == 2
    assert calls["gate"] == 1
    assert result["status"] == "merged"


def test_ci_failure_after_round_limit_skips_gate(monkeypatch):
    app, calls = make_graph(
        monkeypatch, ["approve"], ci_results=["failed"]
    )
    result = app.invoke({"issue_url": "x"}, {"configurable": {"thread_id": "ci-stop"}})
    assert calls["checks"] == 3
    assert calls["gate"] == 0
    assert result["status"] == "needs_human"


def test_missing_checks_skips_gate(monkeypatch):
    app, calls = make_graph(monkeypatch, ["approve"], ci_results=["missing"])
    result = app.invoke({"issue_url": "x"}, {"configurable": {"thread_id": "ci-missing"}})
    assert calls["checks"] == 1
    assert calls["gate"] == 0
    assert result["status"] == "needs_human"
