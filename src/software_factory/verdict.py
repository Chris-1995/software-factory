"""Read and validate the reviewer's verdict file."""
from __future__ import annotations

import json
import re
from pathlib import Path

from .models import Finding, Verdict

VALID = {"approve", "changes_requested"}


class VerdictError(ValueError):
    pass


def extract_json(text: str) -> dict:
    """Accept a bare object or one inside a Markdown fence."""
    text = text.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    if fence:
        text = fence.group(1)
    else:
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end > start:
            text = text[start : end + 1]
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise VerdictError(f"review is not valid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise VerdictError("review JSON must be an object")
    return data


def load(path: Path) -> Verdict:
    if not path.exists():
        raise VerdictError(f"reviewer wrote no verdict at {path}")
    data = extract_json(path.read_text(encoding="utf-8"))
    raw_verdict = str(data.get("verdict", "")).strip().lower()
    if raw_verdict not in VALID:
        raise VerdictError(f"verdict must be one of {sorted(VALID)}, got {raw_verdict!r}")

    findings: list[Finding] = []
    for item in data.get("findings") or []:
        if not isinstance(item, dict):
            continue
        findings.append(
            Finding(
                severity=str(item.get("severity", "should_fix")),
                title=str(item.get("title", "untitled finding")),
                detail=str(item.get("detail", "")),
                file=item.get("file"),
                line=item.get("line"),
            )
        )
    if raw_verdict == "approve" and any(f.severity == "must_fix" for f in findings):
        raise VerdictError("verdict is approve but a must_fix finding is present")
    return Verdict(
        verdict=raw_verdict,
        summary=str(data.get("summary", "")),
        findings=findings,
    )
