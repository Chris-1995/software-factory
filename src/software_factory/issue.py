"""Turn a GitHub issue body into the factory contract.

The Pocock skills produce two shapes: a spec (Problem Statement, Solution, User
Stories, Implementation Decisions, Testing Decisions) and a ticket (What to build,
Blocked by, Status, acceptance checklist). Both are mapped onto the same fields.
A free-form body is accepted only when it still carries a goal or acceptance items.
"""
from __future__ import annotations

import re
from .models import Contract

HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*$", re.M)
LIST_ITEM = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+(.*)$")
CHECKBOX = re.compile(r"^\[[ xX]\]\s*")
BOLD_LABEL = re.compile(r"^\s*\*\*(.+?)\*\*\s*:?\s*(.*)$")


class ContractError(ValueError):
    """The issue does not carry enough to start a run."""


ALIASES = {
    "goal": [
        "solution",
        "what to build",
        "what it delivers",
        "goal",
        "summary",
    ],
    "context": [
        "problem statement",
        "blocked by",
        "context",
        "background",
        "why",
    ],
    "areas": [
        "implementation decisions",
        "affected areas",
        "areas",
        "implementation notes",
        "technical notes",
    ],
    "acceptance": [
        "user stories",
        "testing decisions",
        "acceptance criteria",
        "acceptance",
        "definition of done",
    ],
    "non_goals": [
        "non-goals",
        "non goals",
        "out of scope",
        "not in scope",
    ],
}


def _normalize(title: str) -> str:
    text = title.lower().strip()
    text = re.sub(r"[`*_]", "", text)
    text = text.rstrip(":")
    text = re.sub(r"\s+", " ", text)
    return text


def _normalize_labels(body: str) -> str:
    """Turn `**What to build:** ...` into a heading, as the ticket template writes it."""
    out: list[str] = []
    for line in body.splitlines():
        match = BOLD_LABEL.match(line)
        if match and len(match.group(1)) <= 60:
            title = match.group(1).strip().rstrip(":")
            out.append(f"## {title}")
            if match.group(2).strip():
                out.append(match.group(2).strip())
        else:
            out.append(line)
    return "\n".join(out)


def split_sections(body: str) -> list[tuple[str, str]]:
    """Return (normalized heading, content) pairs in document order."""
    matches = list(HEADING.finditer(body))
    sections: list[tuple[str, str]] = []
    for index, match in enumerate(matches):
        start = match.end()
        end = matches[index + 1].start() if index + 1 < len(matches) else len(body)
        sections.append((_normalize(match.group(2)), body[start:end].strip()))
    return sections


def _pick(sections: dict[str, str], keys: list[str]) -> str:
    for key in keys:
        if key in sections and sections[key].strip():
            return sections[key].strip()
    return ""


CHECKBOX_ITEM = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+\[[ xX]\]\s*(.+)$", re.M)


def _checkbox_items(text: str) -> list[str]:
    return [match.group(1).strip() for match in CHECKBOX_ITEM.finditer(text)]


def _collect_items(text: str) -> list[str]:
    items: list[str] = []
    for raw in text.splitlines():
        match = LIST_ITEM.match(raw)
        if not match:
            continue
        item = CHECKBOX.sub("", match.group(1).strip())
        if item:
            items.append(item)
    return items


def _lines(text: str) -> list[str]:
    return [line.strip() for line in text.splitlines() if line.strip()]


def _first_paragraph(body: str) -> str:
    for block in re.split(r"\n\s*\n", body):
        text = block.strip()
        if text and not HEADING.match(text):
            return text
    return ""


def parse_issue(body: str) -> Contract:
    text = _normalize_labels(body.replace("\r\n", "\n").strip())
    if not text:
        raise ContractError("The issue body is empty.")

    sections = dict(split_sections(text))
    shape = "free"

    if _pick(sections, ALIASES["goal"]) and (
        "problem statement" in sections or "solution" in sections
    ):
        shape = "spec"
    elif "what to build" in sections:
        shape = "ticket"

    goal = _pick(sections, ALIASES["goal"])
    context = _pick(sections, ALIASES["context"])
    areas = _pick(sections, ALIASES["areas"])
    non_goals = _pick(sections, ALIASES["non_goals"])

    acceptance: list[str] = []
    if shape == "spec":
        for key in ("user stories", "testing decisions"):
            acceptance.extend(_collect_items(sections.get(key, "")))
    elif shape == "ticket":
        acceptance.extend(_collect_items(_pick(sections, ["acceptance criteria", "acceptance"])))
        if not acceptance:
            acceptance.extend(_checkbox_items(text))
    else:
        acceptance = _checkbox_items(text) or _collect_items(text)

    if not goal and not HEADING.search(text):
        goal = _first_paragraph(text)
    if not context:
        context = text if len(text) <= 1200 else text[:1200].rstrip() + "…"
    if not areas:
        areas = "not specified"

    contract = Contract(
        goal=goal,
        context=context,
        acceptance=acceptance,
        areas=areas,
        non_goals=non_goals or "none given",
        shape=shape,
    )
    if not contract.is_usable():
        raise ContractError(
            "No goal and no acceptance criteria found. "
            "Expected a spec with Solution/User Stories or a ticket with "
            "'What to build' and an acceptance checklist."
        )
    return contract


def contract_from_dict(data: dict) -> Contract:
    return Contract(
        goal=data.get("goal", ""),
        context=data.get("context", ""),
        acceptance=list(data.get("acceptance", [])),
        areas=data.get("areas", ""),
        non_goals=data.get("non_goals", ""),
        shape=data.get("shape", "free"),
    )


def contract_to_dict(contract: Contract) -> dict:
    return {
        "goal": contract.goal,
        "context": contract.context,
        "acceptance": contract.acceptance,
        "areas": contract.areas,
        "non_goals": contract.non_goals,
        "shape": contract.shape,
    }


def render_contract(contract: Contract) -> str:
    lines = [
        f"## Goal\n{contract.goal or 'not specified'}",
        f"## Context\n{contract.context or 'not specified'}",
        "## Acceptance criteria",
    ]
    if contract.acceptance:
        lines.extend(f"- {item}" for item in contract.acceptance)
    else:
        lines.append("- not specified")
    lines.append(f"## Affected areas\n{contract.areas or 'not specified'}")
    lines.append(f"## Non-goals\n{contract.non_goals or 'none given'}")
    return "\n\n".join(lines)
