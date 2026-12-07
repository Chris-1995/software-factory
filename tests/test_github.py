import pytest

from software_factory.github import GhError, parse_issue_url


def test_issue_url_is_split():
    repo, number = parse_issue_url("https://github.com/Chris-1995/software-factory/issues/42")
    assert repo == "Chris-1995/software-factory"
    assert number == 42


def test_non_issue_url_is_rejected():
    with pytest.raises(GhError):
        parse_issue_url("https://github.com/Chris-1995/software-factory/pull/42")
