# Software Factory

A factory that turns a GitHub issue into a pull request: read the requirements,
implement, review, open the PR, check it, and merge small reversible changes
automatically.

Status: in use on `Chris-1995/agent-everywhere`. The graph, the issue parser, the
worktree manager, the merge rule and the project knowledge base are in place; notes from
real runs live in `docs/learnings.md`.

## Requirements

- Python 3.12 or newer
- `opencode`, authenticated
- `gh`, authenticated with `gh auth login`
- Optional: `no-mistakes`. Without it every run ends as `needs_human`; nothing merges
  automatically.

## Setup

```sh
python3 -m venv .venv
.venv/bin/pip install -e .
gh auth login
```

`bin/factory` runs from the checkout without installing the package.

## Commands

```sh
bin/factory run https://github.com/owner/repo/issues/42
bin/factory run https://github.com/owner/repo/issues/42 --rounds 6
bin/factory batch --detach https://github.com/owner/repo/issues/42 https://github.com/owner/repo/issues/43
bin/factory status
bin/factory check
bin/factory why owner__repo-42
bin/factory resume owner__repo-42
bin/factory retry owner__repo-42
bin/factory continue owner__repo-42 --rounds 3
bin/factory merge owner__repo-42
bin/factory kb projects
bin/factory kb search my-project "how are migrations run"
```

## What a run does

1. Reads the issue and maps it onto the contract. If neither a goal nor acceptance
   criteria can be found, the run stops before touching a repository.
2. Clones the repo once into `/mnt/oc-storage/factory/<repo>/repo.git` and creates a
   worktree for the issue, on a `factory/<number>-<slug>` branch. The issue's planning
   status moves to `In progress` when the worktree is ready.
3. Runs the implementer: `unslop` and `ponytail`, the smallest complete change, fast
   local checks when the machine can build the repo (`run.local_build`). The change is
   committed by the factory.
4. Runs the reviewer: `ponytail-review`, `code-review`, an architecture pass over the
   touched modules, and the project knowledge base. The verdict is a JSON file, not
   prose. At most three rounds.
5. Pushes the branch and opens the pull request, filled from `templates/pr.md`. The
   issue's planning status moves to `In review`. After the round limit the PR is a draft
   with the open findings.
6. Waits for CI on the pull request. Failing checks are fed back as findings into another
   implementation round, up to the round limit; a repo without checks or checks that do
   not finish in time stops for a human. A conflicting pull request reports `PR conflicts
   with <base>` instead of a blank `no checks`; the factory then waits for a human to
   merge the base branch.
7. Runs the gate on the final commit after CI is green (`no-mistakes axi run --skip
   push,pr,ci`). The gate runs only for a ready pull request and only when the change is
   larger than the gate thresholds (`gate.min_lines`, `gate.min_files`, defaults 200 lines
   or 5 files). A small change skips no-mistakes and relies on the review and CI; its
   state records `gate = skipped`. When the machine cannot build the repo
   (`local_build = false`), the gate also skips its local test step.
8. Catches the branch up with `origin/<base>` (merge, push, wait for CI) when strict branch
   protection requires an up-to-date branch, then applies the merge rule. Small,
   reversible changes merge; everything else gets a deterministic report and the
   `factory:needs-human` label.
9. After a successful merge, a configured `[projects."<repo>".post_merge]` step
   fast-forwards the deployment checkout to the merged base and restarts the configured
   service when a watched path changed. It waits for systemd to report the service active
   and for the optional health endpoint to answer, then records the commit. A failed
   deploy is stored as `post_merge_error`, printed, and makes the command exit non-zero;
   the marker stays on the old commit so the next merge retries.

Before every agent call the factory checks `opencode models`: the configured model is
used when the subscription lists it, otherwise the first free model from the same
provider (else any `-free` model) and the switch is printed. A run that stopped as
`failed` is retried by `factory run` or `factory retry` from the failed node; a failed
node's predecessor runs again, so the reason is visible in `run.json`.

A small change at or below both gate thresholds (the same default shape as the
auto-merge limits, 200 lines and 5 files) skips the expensive no-mistakes gate. no-mistakes
starts its own managed opencode server and MCP processes; keeping it off small changes
saves memory on the 4 GB Pi. A change above either threshold gets the full gate.

A `needs_human` stop whose only reasons are the size thresholds (review approved, CI
green, gate passed) is a policy stop. `factory why <thread>` names it and `factory merge
<thread>` merges it after the human has looked at the diff. Any other stop can be
given more rounds with `factory continue <thread> --rounds N`. `bin/factory batch` runs
several issues in order and `--detach` starts the batch in a `systemd-run --user` unit
so a server restart does not kill it; the log goes to `<state>/batches/`.

## State and logs

Every run writes to `~/.local/state/software-factory/runs/<thread>/`:

- `run.json`: current state
- `implement.log`, `review.log`, `gate.log`
- `prompts/`: the exact prompts sent to the agents
- `review-<n>.json`, `pr-body.md`

The LangGraph checkpoint is `~/.local/state/software-factory/checkpoints.sqlite`.
`factory resume` continues from it. `factory check` compares every checkpoint with its
`run.json`: a missing run file, or a run the checkpoint knows as `failed` while the file
says otherwise, is rewritten from the checkpoint, and role models that opencode does not
list without a free fallback are reported. `factory-watch` runs it at the start of every
tick and shows the report as `check`. A run can outlast a shell or session timeout; after
the process stops, `factory resume <thread>` picks up from the last finished node.

## Project knowledge

Each target repo carries `.factory/knowledge/` as Markdown, committed with the code. The
vector index lives in `.factory/knowledge/.index/` and is ignored. The
`software-factory-knowledge` MCP server serves every registered project and is available
in any opencode session; `~/.config/software-factory/projects.json` maps project names to
checkouts.

## Limits

- The Pi orchestrates; builds and full tests run in the target repository's GitHub
  pipeline. Local checks are fast checks only.
- At most `run.max_parallel` factory runs (default 2) start or resume agents at once on
  one machine. Additional `run`, `resume` and `retry` calls wait, print which runs hold
  the slots and start automatically when one frees; the lock is a `flock` under
  `<state>/slots`, so a killed process releases its slot without cleanup.
- `run.local_build` (default `true`) says whether this machine can build the target
  repo. Set it to `false` in a project override or the target repo's
  `.factory/config.toml` when the toolchain is missing (Android on the Pi, for example).
  The implementer then skips the build, failing CI checks become implementation rounds,
  and the gate skips its local test step.
- Auto-merge needs green CI. A repo without checks never auto-merges.
- The gate is mandatory in practice: without `no-mistakes` installed, no run merges.
  The factory keeps one persistent gate checkout per branch and runs `no-mistakes init`
  there the first time; if that fails, the run stops for a human. Before starting, the
  gate aborts a stale `no-mistakes` run whose commit differs from the checked-out head,
  and recovers a blocked branch sync with `no-mistakes axi sync --recover --keep-local`,
  so a resumed run does not hang on an old commit or stale gate state. A parked gate is
  reported as `gate is parked` and needs an answer through `no-mistakes`.
