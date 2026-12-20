# Policy stops, continue, base sync, gate recovery and detached batches

Needs-human stops have two kinds. A policy stop has review approval, green CI, a passed
gate and a ready pull request; only `changed_lines` or `files` exceed the auto-merge
thresholds. `factory why` labels it and `factory merge <thread>` merges it, after a human
looked at the diff, with `merge_override: true` in `run.json`. Every other stop is a
blocker and cannot be merged by that command.

`factory continue <thread> --rounds N` continues a blocker stop by rewinding to the node
that fits the recorded reason: a draft or a non-approving verdict goes back to
implementation, failed CI goes to another implementation round, missing or conflicting
checks and a failed merge go through `open_pr`, a failed or parked gate cannot be
continued blindly. It adds N rounds to `max_rounds` (default 3) instead of editing the
checkpoint by hand; `factory run --rounds N` does the same for one run.

Strict branch protection rejects a merge while the branch is behind the base branch.
Before merging, `decide` (and `factory merge`) merges `origin/<base>` into the branch,
pushes and waits for checks on the merge commit. A real conflict stops with a reason that
names the files and the base branch. In `check_ci`, a pull request with no checks whose
merge state is `CONFLICTING` reports `PR conflicts with <base>` instead of a blank
`no checks`.

A `no-mistakes` gate that ends with `blocked_recover_manual_reconciliation` is recovered
with `no-mistakes axi sync --recover --keep-local` and the gate run is retried once. A
parked gate (`run: parked`) is its own gate status and needs an answer through
`no-mistakes`; the factory does not loop on it.

`bin/factory batch URL...` runs issues one after another, which keeps overlapping phone
tickets from conflicting with each other, and `--detach` starts the batch in a
`systemd-run --user` unit under `<state>/batches/` so an OpenCode server restart does not
kill it. Node start lines (`[implement] start`) are printed before each node runs.
