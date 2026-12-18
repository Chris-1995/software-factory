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
            "details_url": "https://github.com/o/r/actions/runs/50338202236/job/155283474759",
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
