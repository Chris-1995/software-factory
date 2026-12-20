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
