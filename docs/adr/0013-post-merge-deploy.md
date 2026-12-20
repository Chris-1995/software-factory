# Post-merge deploy restarts changed services

A merge on GitHub changes code but not a running process. When a project configures
`[projects."<repo>".post_merge]`, a successful merge (auto-merge or `factory merge`)
fast-forwards the configured deployment checkout to the merged base branch, then restarts
the configured systemd service when a watched path changed between the last recorded
commit and the newest base commit. The command waits until the service is active and its
optional health endpoint answers before recording the new commit.

The rule is deterministic and path-based, not a model decision. With no watched change,
the checkout and marker advance without a restart. A deploy failure leaves the marker on
the old commit, sets `post_merge_error` on the run, prints it, and returns a non-zero exit
code; the merge itself stays merged because the GitHub merge already happened.
