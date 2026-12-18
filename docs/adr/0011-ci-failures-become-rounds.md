# CI failures become rounds, and local build is a property of the machine

CI runs before the gate and failing checks are fed back into implementation as findings.
The run waits for the pull request checks after opening it; if a check fails, the failing
logs go into another implementation round and the run pushes and checks again. When the
round limit is reached without green CI, the run stops as `needs_human`. A repo without
checks or checks that do not finish in time stops immediately. The gate runs only after
CI is green, so `no-mistakes` is not spent on code that does not compile, and a gate fix
that is pushed still goes through the final CI wait in `decide`.

Whether this machine can build the target repo is `run.local_build`, true by default and
overridable per project or in the target repo's `.factory/config.toml`. When it is false
(for example Android on the Pi without the SDK), the implementer does not attempt the
build and the gate skips its local test step; GitHub CI owns the build. This replaces
the earlier rule that a red CI stopped the run immediately (ADR 0009) and keeps
`no-mistakes` on the final commit only (ADR 0004).

The gate also aborts a stale `no-mistakes` run whose head differs from the checked-out
head before starting, so a run resumed after an interruption does not attach to an old
commit.
