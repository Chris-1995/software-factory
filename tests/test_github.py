import pytest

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
