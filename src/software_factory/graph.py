"""The LangGraph state machine.

One run per issue. Implementation and review alternate at most `max_rounds`
times; then a draft PR is opened. The gate runs on the final commit, and the
merge decision is a rule, not a model.
"""
from __future__ import annotations

from langgraph.graph import END, START, StateGraph

from . import nodes
from .models import RunState


def after_load(state: RunState) -> str:
    return "prepare" if state.get("status") != "failed" else "end"


def after_implement(state: RunState) -> str:
    return "review" if state.get("status") != "failed" else "end"


def after_review(state: RunState) -> str:
    if state.get("status") == "failed":
        return "end"
    if state.get("verdict") == "approve":
        return "open_pr"
    if int(state.get("round", 0)) >= int(state.get("max_rounds", 3)):
        return "open_pr"
    return "implement"


def after_open_pr(state: RunState) -> str:
    if state.get("status") == "failed":
        return "end"
    if state.get("draft"):
        return "decide"
    return "checks"


def after_checks(state: RunState) -> str:
    if state.get("status") == "failed":
        return "end"
    if state.get("ci") in {"passed", "skipped"}:
        return "gate"
    if state.get("ci") == "failed":
        if int(state.get("round", 0)) < int(state.get("max_rounds", 3)):
            return "implement"
    return "decide"


def build(checkpointer=None):
    graph = StateGraph(RunState)
    graph.add_node("load_issue", nodes.load_issue)
    graph.add_node("prepare", nodes.prepare)
    graph.add_node("implement", nodes.implement)
    graph.add_node("review", nodes.review)
    graph.add_node("open_pr", nodes.open_pr)
    graph.add_node("checks", nodes.check_ci)
    graph.add_node("gate", nodes.gate)
    graph.add_node("decide", nodes.decide)

    graph.add_edge(START, "load_issue")
    graph.add_conditional_edges(
        "load_issue", after_load, {"prepare": "prepare", "end": END}
    )
    graph.add_edge("prepare", "implement")
    graph.add_conditional_edges(
        "implement", after_implement, {"review": "review", "end": END}
    )
    graph.add_conditional_edges(
        "review", after_review, {"implement": "implement", "open_pr": "open_pr", "end": END}
    )
    graph.add_conditional_edges(
        "open_pr",
        after_open_pr,
        {"checks": "checks", "decide": "decide", "end": END},
    )
    graph.add_conditional_edges(
        "checks",
        after_checks,
        {"implement": "implement", "gate": "gate", "decide": "decide", "end": END},
    )
    graph.add_edge("gate", "decide")
    graph.add_edge("decide", END)
    return graph.compile(checkpointer=checkpointer)
