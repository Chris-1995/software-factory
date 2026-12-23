import json

import pytest

from software_factory import github
from software_factory.github import GhError, _bucket, parse_issue_url


def test_buckets_from_check_runs():
    assert _bucket({"conclusion": "SUCCESS", "status": "COMPLETED"}) == "pass"
    assert _bucket({"conclusion": "FAILURE", "status": "COMPLETED"}) == "fail"
    assert _bucket({"conclusion": "CANCELLED", "status": "COMPLETED"}) == "cancel"
    assert _bucket({"conclusion": "", "status": "IN_PROGRESS"}) == "pending"
    assert _bucket({"state": "SUCCESS"}) == "pass"
    assert _bucket({"state": "FAILURE"}) == "fail"
    assert _bucket({"state": "PENDING"}) == "pending"


def test_issue_url_is_split():
    repo, number = parse_issue_url("https://github.com/Chris-1995/software-factory/issues/42")
    assert repo == "Chris-1995/software-factory"
    assert number == 42


def test_non_issue_url_is_rejected():
    with pytest.raises(GhError):
        parse_issue_url("https://github.com/Chris-1995/software-factory/pull/42")


def test_checks_carry_run_id_from_details_url(monkeypatch):
    payload = {
        "statusCheckRollup": [
            {
                "name": "debug",
                "status": "COMPLETED",
                "conclusion": "FAILURE",
                "detailsUrl": "https://github.com/o/r/actions/runs/50338202236/job/155283474759",
            }
        ]
    }
    monkeypatch.setattr(github, "_run", lambda args, **kwargs: json.dumps(payload))
    items = github.checks("o/r", 1)
    assert items == [
        {
            "name": "debug",
            "state": "COMPLETED",
            "bucket": "fail",
            "run_id": "50338202236",
        }
    ]


def test_failure_logs_reads_failed_runs_and_truncates(monkeypatch):
    calls = []

    def fake_run(args, **kwargs):
        calls.append(args)
        return "x" * 100 + "TAIL"

    monkeypatch.setattr(github, "_run", fake_run)
    text = github.failure_logs(
        "o/r",
        [
            {"name": "debug", "bucket": "fail", "run_id": "123"},
            {"name": "python", "bucket": "pass", "run_id": "456"},
        ],
        limit=20,
    )
    assert calls == [["gh", "run", "view", "123", "--repo", "o/r", "--log-failed"]]
    assert text == "x" * 16 + "TAIL"


def test_set_issue_status_finds_the_status_by_name(monkeypatch):
    calls = []
    responses = [
        {
            "data": {
                "repository": {
                    "issue": {"id": "I_1", "status": {"name": "Backlog"}},
                    "planningStatuses": {
                        "nodes": [
                            {"id": "IS_1", "name": "Backlog"},
                            {"id": "IS_2", "name": "In progress"},
                        ]
                    },
                }
            }
        },
        {"data": {"setIssueStatus": {"issue": {"number": 7, "status": {"name": "In progress"}}}}},
    ]

    def fake_run(args, **kwargs):
        calls.append(args)
        return json.dumps(responses.pop(0))

    monkeypatch.setattr(github, "_run", fake_run)
    assert github.set_issue_status("o/r", 7, "In progress") is True
    assert calls[0][:3] == ["gh", "api", "graphql"]
    assert any("IS_2" in arg for arg in calls[1])
    assert any("I_1" in arg for arg in calls[1])


def test_set_issue_status_skips_an_unknown_status(monkeypatch):
    calls = []
    payload = {
        "data": {
            "repository": {
                "issue": {"id": "I_1", "status": {"name": "Backlog"}},
                "planningStatuses": {"nodes": [{"id": "IS_1", "name": "Backlog"}]},
            }
        }
    }

    def fake_run(args, **kwargs):
        calls.append(args)
        return json.dumps(payload)

    monkeypatch.setattr(github, "_run", fake_run)
    assert github.set_issue_status("o/r", 7, "In progress") is False
    assert len(calls) == 1


def test_add_label_creates_the_label_and_adds_it(monkeypatch):
    calls = []

    def fake_run(args, **kwargs):
        calls.append(args)
        return ""

    monkeypatch.setattr(github, "_run", fake_run)
    github.add_label("o/r", 7, "factory:needs-human")

    assert calls[0][:5] == ["gh", "api", "-X", "POST", "repos/o/r/labels"]
    assert "name=factory:needs-human" in calls[0]
    assert calls[1][:5] == ["gh", "api", "-X", "POST", "repos/o/r/issues/7/labels"]
    assert "labels[]=factory:needs-human" in calls[1]


def test_wait_for_merge_state_waits_for_a_definite_answer(monkeypatch):
    answers = iter(
        [("UNKNOWN", "UNKNOWN"), ("UNKNOWN", "UNKNOWN"), ("MERGEABLE", "CLEAN")]
    )
    calls = []

    def fake_state(repo, number):
        calls.append((repo, number))
        return next(answers)

    monkeypatch.setattr(github, "pr_merge_state", fake_state)
    monkeypatch.setattr(github.time, "sleep", lambda seconds: None)

    assert github.wait_for_merge_state("o/r", 7, timeout_seconds=10) == (
        "MERGEABLE",
        "CLEAN",
    )
    assert calls == [("o/r", 7)] * 3


def test_wait_for_merge_state_returns_unknown_after_timeout(monkeypatch):
    monkeypatch.setattr(github, "pr_merge_state", lambda repo, number: ("UNKNOWN", "UNKNOWN"))
    monkeypatch.setattr(github.time, "sleep", lambda seconds: None)

    assert github.wait_for_merge_state("o/r", 7, timeout_seconds=0) == (
        "UNKNOWN",
        "UNKNOWN",
    )
