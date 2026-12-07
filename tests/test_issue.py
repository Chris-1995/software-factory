from software_factory.issue import ContractError, parse_issue

import pytest

SPEC = """
## Problem Statement

The export button does nothing on Safari.

## Solution

Make the export work in Safari by using the native download API.

## User Stories

1. As a user, I want to export a report, so that I can share it.
2. As a user, I want the file name to include the date.

## Implementation Decisions

Touch the export module only. No new dependency.

## Testing Decisions

- A browser test covers the Safari path.
"""

TICKET = """
**What to build:** Add a `--json` flag to the status command.

**Blocked by:** None

**Status:** ready-for-agent

- [ ] `status --json` prints valid JSON
- [ ] The plain output is unchanged
"""


def test_spec_is_mapped():
    contract = parse_issue(SPEC)
    assert contract.shape == "spec"
    assert "native download API" in contract.goal
    assert len(contract.acceptance) == 3
    assert "export module" in contract.areas
    assert contract.non_goals == "none given"


def test_ticket_is_mapped():
    contract = parse_issue(TICKET)
    assert contract.shape == "ticket"
    assert "--json" in contract.goal
    assert contract.acceptance[0].startswith("`status --json`")
    assert len(contract.acceptance) == 2


def test_free_form_with_checklist_still_runs():
    contract = parse_issue("Please fix the login redirect.\n\n- [ ] redirect keeps the query string")
    assert contract.shape == "free"
    assert "login redirect" in contract.goal
    assert contract.acceptance == ["redirect keeps the query string"]


def test_empty_body_fails():
    with pytest.raises(ContractError):
        parse_issue("   ")


def test_body_without_goal_or_acceptance_fails():
    with pytest.raises(ContractError):
        parse_issue("## Notes\n\nNothing useful here.")
