# CI owns the build, the Pi owns the flow

Builds and the full test suite run in the target repository's GitHub pipeline. The
implementer may run fast checks locally (formatter, linter, type check, the tests that
cover the change) and may run a full build when the machine can take it, but nothing
local decides the merge. CI does.

The factory waits for the pull request checks before an auto-merge and stops as
`needs_human` when they stay red. ADR 0011 adds the repair rounds: failing checks first
become implementation rounds, and the run stops only when CI stays red after the round
limit.

## Consequence

Parallel runs are not limited by the factory. They are limited by local checks and by the
4 GB of the Pi; if that becomes a problem, the run limit is lowered in config, not in
code.
