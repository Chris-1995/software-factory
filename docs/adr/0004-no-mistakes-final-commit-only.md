# no-mistakes checks only the final commit

`no-mistakes` runs once at the end, on the commit that is pushed and opened as a PR, not
after every round and not on intermediate states. The factory opens the PR itself; the
gate checks the finished state and may fix it.

Reason: a full pass with review, test, docs and CI is expensive. Running it three times
per run costs more time than it finds on intermediate states.
