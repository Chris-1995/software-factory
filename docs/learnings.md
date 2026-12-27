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

## 2026-12-20, agent-everywhere batch #73 #75 #76 #79 #80 (multi-issue run)

Batch retrospective. Format: problem, what happened, fix or proposed fix.

| Problem | What happened | Lesson / fix |
|---|---|---|
| Factory CLI looked stuck during implement | The CLI prints a node only after it finishes, so `[implement]` stayed invisible for 10+ minutes while the agent was editing the worktree | Check the worktree and the `opencode run` process; run the factory in a `systemd-run --user` unit and add node-start logging to the CLI |
| Server restart killed the runner | The shell and factory died mid-node; systemd units and the LangGraph checkpoints survived | Start long runs with `systemd-run --user --unit=sf-...`; use `factory resume` from the checkpoint |
| Wrong `update_state` routing for extra rounds | `as_node="implement"` skipped implement and ran review again; three more rounds needed `max_rounds` changed in the checkpoint | To rerun implement, route from `review` with `verdict="changes_requested"`; add a `factory continue` command instead of editing sqlite |
| Stopping a run during the gate left stale no-mistakes state | The cancelled gate run blocked the next gate; `sync --recover`, `--keep-local` and `--adopt-published` were tried, then a fresh run completed | Do not stop a factory run while it is in the gate; let the gate finish or clean its worktree deliberately |
| Conflict made CI report "no checks" | PR #90 was CONFLICTING, GitHub Actions did not start, and the factory stopped as `checks_missing` | Check mergeability before treating missing checks as a CI failure; merge `origin/main`, resolve conflicts, push |
| Semantic merge conflicts without text conflicts | #73 vs #80 (sync turn lock vs async turn polling) and #73 vs #92/#95 (previews in `GET /sessions` vs progressive client history) merged cleanly but conflicted in behavior; tests and E2E caught it | After every `main` merge, read both sides' behavior, run the repo's tests, keep the newer architecture and remove superseded code, tests and docs |
| Emulator E2E races and duplicate helper | `waitForText("Send failed")` passed before the coroutine restored the draft; the merge left `waitForWindowFocus` twice in `PhoneE2ETest.kt` | Test helpers must wait for the specific node state (`waitForInputText`); scan merged Kotlin test files for duplicate helper names before pushing |
| Gate parked on review warnings | `auto_fix.review: 0` parked the gate with two warnings; responding with `axi respond --action fix --findings review-1,review-2 --yes` fixed them | Expect the gate can park; inspect with `axi status --run <id>`; the factory should surface parked gates |
| Manual merges after limits | Four of five PRs exceeded 200 lines/5 files or touched a blocked path and ended as `needs_human`; merged with `gh pr merge --squash` after explicit human approval | Split large issues before a run; override limits only with explicit approval; the factory record stays `needs_human` |
| Parallel factory runs on the 4 GB Pi | Other sessions ran factory jobs at the same time; available memory dropped below 400 MB and the Pi slowed down | Limit concurrent factory runs per machine to one or two, check `free -m`, use `nice` and systemd units |
| Interrupted review had no `.head` marker | `review-1.json` existed from older code but `review-1.head` was missing, so verdict reuse needed the marker | Rerun review, or write the marker only after confirming the verdict belongs to the clean HEAD |

## 2026-12-20, agent-everywhere #78 #81 #83 (second batch)

- A gate left with `branch_sync: blocked_recover_manual_reconciliation` is recovered with
  `no-mistakes axi sync --recover --keep-local` in the gate worktree; after that
  `axi run` works again. The gate node now does that recovery itself and retries once.
- Strict branch protection rejects merging a branch that is behind `main`, even when CI
  and the gate passed. Merge `origin/main` into the worktree, push, wait for CI, then
  merge; `factory merge` and `decide` do this automatically.
- When a PR is `CONFLICTING`, GitHub starts no checks and the old factory said
  `CI has no checks`. `check_ci` now reads `mergeable` and reports the conflict.
- Parallel phone tickets touching `PhoneE2ETest.kt`, `AeSessionsScreen.kt` and the
  knowledge files conflict on every merge. Run overlapping tickets sequentially with
  `bin/factory batch --detach`; after each merge the remaining PRs need another
  `main` merge.
- A size-only `needs_human` stop (approved, CI green, gate passed) is a policy stop;
  `bin/factory why` names it and `bin/factory merge <thread>` merges it after review.
  Other stops use `bin/factory continue <thread> --rounds N`.
- Compile errors in the Android test source used to surface only in the emulator job;
  run `gradle :app:compileDebugAndroidTestKotlin` in the debug job so they fail before
  the emulator boots.
- Review findings from later features (blank-title serial history calls in #78) appear
  only after merging a newer `main` into the branch. Include blank-title and other
  merged-feature cases in timing tests.

## 2026-12-20, post-merge bridge deploy

- Merging a fix does not change the running bridge process, and a deployment checkout can
  stay behind GitHub `main`. Factory merges now run the configured `post_merge` step:
  fast-forward the checkout, restart the service when watched paths changed, and check
  systemd plus the health endpoint. After a merge, verify `git rev-parse HEAD` in the
  deployment checkout and the service's `ActiveEnterTimestamp`.
- The release AAB artifact is uploaded as soon as the debug job's compile and unit tests
  pass, even while the emulator E2E job is still running or later fails. A download can
  also predate the merge commit by minutes; check the artifact's run/commit before
  treating a fix as missing. Comparing dex strings (`Bridge connected`, `statusIndicators`)
  between two AABs shows which build contains the change.

## 2026-12-20, agent-everywhere batch #105 #106 #107

| Problem | What happened | Lesson / fix |
|---|---|---|
| Parallel chat tickets conflicted on merge | #105, #106 and #107 all touched `ChatState.kt`, `PhoneE2ETest.kt` and `bridge.py`; each branch passed its own CI before the next merge moved `main` | Resolve by keeping all feature semantics: #105 visible window and blank filtering, #106 partial preview, #107 persistent cache and hash endpoints. Expect an extra CI cycle after every merge |
| Reopened long cached chat failed in E2E | A forward `LazyColumn` scrolled to the last item before the IME animation shrank the viewport; the newest message ended below the visible list and was never composed | Use `reverseLayout = true` with reversed items so the newest message stays at the bottom across viewport and keyboard changes; `scrollToItem(0)` when messages grow |
| Factory stopped with `checks_missing` right after opening a PR | GitHub had not registered checks yet when `check_ci` looked once; PR #102 needed a manual wait and merge | Treat an empty check list right after PR creation as pending once (short wait/retry) before declaring `checks_missing` |
| Review approved a branch that then conflicted with `main` | #107 was based on pre-#105 main; GitHub reported conflicts and ran no CI; the factory stopped at `needs_human` with `PR conflicts with main` | Merge `origin/main` into the worktree, resolve semantics/tests/knowledge, push, wait for green CI, then merge |

## 2026-12-26, model unavailable and failed checkpoints

| Problem | What happened | Lesson / fix |
|---|---|---|
| Implementer model vanished from the subscription | Runs #167, #168, #184, #202, #203 failed on 2026-12-23 with `Model unavailable: opencode-go/subq-savant-1.4-free`; `factory-watch` kept starting them every 15 minutes, `factory run` only did `resume` on the failed checkpoint (`status: unknown`, exit 1), so nothing was implemented for days | `opencode.run` checks `opencode models` before every agent call: the configured model when listed, else the first free model from the same provider (else any `-free` one). `factory run` now rewinds a `failed` checkpoint with `retry_plan` instead of resuming it, and `factory-watch` retries a fresh `failed` run once and resumes stale runs once, then reports them |
| Failed checkpoint without a run directory | A retry of a failed node skips `prepare`, so `runs/<thread>` was missing and `_save` would fail | `_save` creates the run directory; `factory run` on a failed checkpoint rewinds to the failed node's predecessor |
| Failed runs were invisible to `factory status` and factory-watch | After the model failure of 2026-12-23 runs #168, #184 and #202 had a failed checkpoint but no `run.json`; `factory check` now rewrites such files from the checkpoint (only in that direction: a merged run with an old needs_human checkpoint stays merged) and reports role models without a free fallback. factory-watch calls it at the start of every tick | Run files follow the checkpoint for failures, never backwards for merges |
| The same run started twice | `factory-watch` could start an issue again while its retry waited in the slot queue; the slot limiter only counted busy slots, not threads | `SlotLimiter` holds a `flock` per thread in `slots/thread-<thread>.lock`, so a second process for the same run waits for the first |
| Config drifted from the chosen model | `factory.toml` moved to `iceman-contributor-free` on 2026-12-24 while the chosen model is `opencode-go/deepseek-v4.1-flash` | The model stays in config; the preflight makes a missing model visible in the log instead of failing every run |

## 2026-12-27, policy stop whose branch conflicts with main

| Problem | What happened | Lesson / fix |
|---|---|---|
| A policy-stopped run could not be merged because its branch conflicted with `origin/main` | `factory merge` printed the conflict and returned 1 without touching the run state; the run stayed a policy stop, so `factory continue` answered "merge it with `factory merge`" and the run stayed stuck. Runs #214 (PR #238) and #215 (PR #239) hit this | `cmd_merge` now writes the conflict shape on the run (`ci=conflict`, `needs_human=None`, `error=PR conflicts with main: ...`) and tells to `factory continue`, which sends the implementer to merge `origin/main` and resolve the conflicts |
