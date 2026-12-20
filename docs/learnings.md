# Learnings from factory runs

Short notes from real runs on target repositories. Add to this file when a run
teaches something the next run would otherwise repeat.

## 2026-12-20, agent-everywhere #68 (phone Markdown, emulator E2E)

- The Android emulator job in `agent-everywhere` takes about 7 minutes per CI round
  (`debug` about 2 minutes, `emulator-e2e` about 4.5 minutes after it). One round
  does not fit in a short wait; budget several rounds.
- The Pi cannot run Gradle or the Android SDK. Kotlin and Compose changes are only
  verified by GitHub Actions, so plan for several fix-and-push cycles.
- Download the `phone-e2e-results` artifact from the failed run
  (`gh run download <run-id> -R <owner>/<repo> -n phone-e2e-results -D <dir>`). It
  contains the JUnit XML with the full stack trace, `logcat.txt` and screenshots.
  The tail of the log shows the failure name, the XML shows the test line.
- Compose E2E flake seen in #68: `IllegalStateException: No compose hierarchies found
  in the app` from `fetchSemanticsNodes()`. It fires when an activity start or an
  `onNewIntent` delivery briefly pauses the activity and no Compose root is
  attached. Wait helpers must catch that exception and return "not there yet" so
  `waitUntil` retries until the timeout. Do not call `fetchSemanticsNodes()` outside
  such a helper.
- After a failed test, `ActivityScenario.close()` in `@After` starts
  `InstrumentationActivityInvoker$EmptyActivity` and destroys the activity. If the
  log shows that activity, the test has already failed and teardown is running; the
  real failure is earlier.
- When the factory stops at `needs_human` because CI is red, the branch and pull
  request stay. Fix on the same worktree/branch and push; GitHub Actions reruns on
  the PR. Do not start a new factory run for the same issue.
- The three factory rounds are a limit on the factory loop, not on manual fix
  iterations after the factory stops.
- A server restart can kill the running factory process. The LangGraph checkpoint
  in `~/.local/state/software-factory/checkpoints.sqlite` keeps finished nodes, so
  `bin/factory resume <thread>` continues. If a node failed, the factory records
  `failed_node` and `bin/factory retry <thread>` puts the graph back on that node and
  runs it again. Without `failed_node` (older checkpoints) the error prefix maps to
  the node.
- opencode tool failures (`Failed to execute statement`, `tool Unknown failed`) are
  repeated automatically (`opencode.retries`, default 1). The review and implement
  prompts name `docs/learnings.md`; keep their `{{learnings_path}}` variable working
  when editing the prompts.
- The auto-merge threshold is 200 changed lines and 5 files. A change above it
  (like #68 with about 300 lines and 10 files) ends as `needs_human` even with green
  CI; the merge is the human's.
- After manual commits on a factory PR, update the PR body so it names every commit
  and the current test state. `gh pr edit` can fail on repositories with the
  deprecated Projects classic field; `gh api -X PATCH repos/<owner>/<repo>/pulls/<n>
  --input body.json` works.

## 2026-12-20, agent-everywhere #77 (composer paste, emulator E2E)

- Compose `assertTextContains` compares against the whole text unless `substring = true`
  is passed. A multi-line composer test that asserted a single line failed even though
  the field held the full text. The JUnit XML in `phone-e2e-results` prints the node's
  `EditableText` and `TextSelectionRange`; read that before assuming the app is wrong.
- Review verdicts are not deterministic: the same commit got `changes_requested` and
  later `approve` on a re-run. A server restart between the agent writing
  `review-<n>.json` and the node saving state caused exactly that. The review node now
  reuses an existing verdict when `review-<n>.head` matches HEAD, so an interrupted
  review is not repeated.
- `gh pr edit --add-label` silently failed on agent-everywhere (the label did not exist
  and `gh pr edit` fails there). `github.add_label` now creates the label and adds it
  through the issues labels API; check the label after a `needs_human` stop.
- When `main` moved while a factory PR waited (here PR #85 touched the same files), merge
  `origin/main` into the factory worktree, keep both sides' tests and knowledge counts,
  push, wait for green CI, then merge with `gh pr merge --squash --delete-branch`.
- The CI failure after the last round was a three-line test fix. The factory stops at
  `needs_human` after `max_rounds`; continuing in the same worktree is cheaper than
  another run.
