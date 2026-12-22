# The no-mistakes gate runs only for larger, ready pull requests

The factory skips `no-mistakes` when the pull request is a draft or has no PR number, and
when the change is small: at or below both `gate.min_lines = 200` and `gate.min_files = 5`
changed lines/files. Such a run records `gate = skipped` and relies on the review verdict
and green CI. Above either threshold the full gate runs as before.

Reason: `no-mistakes` starts its own managed OpenCode server and MCP processes. On the
4 GB Pi, running it for every small factory PR kept several servers and embedding models
in memory. Larger changes still get the full review/test/document/lint pass. ADR 0004
still holds: the gate runs once on the final commit, not on every round.
