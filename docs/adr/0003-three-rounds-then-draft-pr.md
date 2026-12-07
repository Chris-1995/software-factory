# Three rounds, then a draft PR

Implementation and review alternate at most three times. If the reviewer has not
approved by then, a draft PR is still opened with the open findings in the body, and the
run ends as `needs_human`. The work is not lost, and the decision sits where the diff
sits.

## Considered options

Abort without a PR: the branch with the work stays local and has to be found.

A fourth round: the limit would stop being a limit, and the cost keeps running.
