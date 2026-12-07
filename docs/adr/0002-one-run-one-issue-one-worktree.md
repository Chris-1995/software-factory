# One run, one issue link, one worktree

Each run handles exactly one issue from any target repo. It gets its own git worktree
under `/mnt/oc-storage/factory/<repo>/<issue-number>-<slug>/`, attached to one shared
bare clone of the repo. Several runs on the same repo can then work in parallel without
sharing files.

Worktrees live on the SSD, not the SD card. After a merge the worktree is deleted; the
branch stays on GitHub.
