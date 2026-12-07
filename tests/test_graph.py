from software_factory import graph as graph_mod


def make_graph(monkeypatch, review_verdicts):
    calls = {"review": 0, "open_pr": 0, "draft": None, "rounds": []}

    def load_issue(state):
        return {"status": "issue_loaded", "max_rounds": 3, "round": 0, "verdict": ""}

    def prepare(state):
        return {"status": "ready"}

    def implement(state):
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

    def gate(state):
        return {"status": "gated", "gate": "passed"}

    def decide(state):
        return {"status": "merged", "merged": True}

    monkeypatch.setattr(graph_mod.nodes, "load_issue", load_issue)
    monkeypatch.setattr(graph_mod.nodes, "prepare", prepare)
    monkeypatch.setattr(graph_mod.nodes, "implement", implement)
    monkeypatch.setattr(graph_mod.nodes, "review", review)
    monkeypatch.setattr(graph_mod.nodes, "open_pr", open_pr)
    monkeypatch.setattr(graph_mod.nodes, "gate", gate)
    monkeypatch.setattr(graph_mod.nodes, "decide", decide)
    return graph_mod.build(), calls


def test_three_failed_rounds_end_in_draft(monkeypatch):
    app, calls = make_graph(monkeypatch, ["changes_requested"] * 5)
    result = app.invoke({"issue_url": "x"}, {"configurable": {"thread_id": "draft"}})
    assert calls["review"] == 3
    assert calls["open_pr"] == 1
    assert calls["draft"] is True
    assert result["status"] == "merged"


def test_approval_stops_after_one_round(monkeypatch):
    app, calls = make_graph(monkeypatch, ["approve"])
    app.invoke({"issue_url": "x"}, {"configurable": {"thread_id": "approve"}})
    assert calls["review"] == 1
    assert calls["open_pr"] == 1
    assert calls["draft"] is False


def test_second_round_approval(monkeypatch):
    app, calls = make_graph(monkeypatch, ["changes_requested", "approve"])
    app.invoke({"issue_url": "x"}, {"configurable": {"thread_id": "second"}})
    assert calls["review"] == 2
    assert calls["draft"] is False
