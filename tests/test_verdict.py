import json

import pytest

from software_factory.verdict import VerdictError, extract_json, load


def test_extract_from_fence():
    text = 'Here is the result:\n```json\n{"verdict": "approve", "findings": []}\n```\n'
    assert extract_json(text)["verdict"] == "approve"


def test_load_approve(tmp_path):
    path = tmp_path / "review.json"
    path.write_text(
        json.dumps({"verdict": "approve", "summary": "looks good", "findings": []}),
        encoding="utf-8",
    )
    verdict = load(path)
    assert verdict.approved
    assert verdict.summary == "looks good"


def test_approve_with_findings_is_rejected(tmp_path):
    path = tmp_path / "review.json"
    path.write_text(
        json.dumps(
            {
                "verdict": "approve",
                "findings": [{"severity": "must_fix", "title": "nope"}],
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(VerdictError):
        load(path)


def test_approve_with_non_blocking_findings(tmp_path):
    path = tmp_path / "review.json"
    path.write_text(
        json.dumps(
            {
                "verdict": "approve",
                "findings": [{"severity": "should_fix", "title": "optional cleanup"}],
            }
        ),
        encoding="utf-8",
    )
    verdict = load(path)
    assert verdict.approved
    assert [finding.title for finding in verdict.findings] == ["optional cleanup"]


def test_missing_file_is_rejected(tmp_path):
    with pytest.raises(VerdictError):
        load(tmp_path / "missing.json")
