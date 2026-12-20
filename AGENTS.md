# Working Rules

## Language

English for everything that is committed or pushed: code, identifiers, comments, commit
messages, PR titles and bodies, documentation, prompts the factory sends to agents.
Conversations with the user stay German.

## Learnings

Real runs leave notes in `docs/learnings.md`: pitfalls, CI behaviours and fixes that the
next run should not rediscover. Read it before changing the factory and add to it when a
run teaches something durable. The implementer and reviewer prompts point agents at the
same file. When a batch of runs is finished, add a short batch retrospective there as a
`Problem | What happened | Lesson / fix` table before reporting the result.

## Before changing code

Read `GLOSSARY.md` for the project's terms and `docs/adr/` for decisions that are already
settled. Do not re-litigate an ADR in a pull request; write a new one if a decision
changes.

## Shape of a change

One issue, one branch, one worktree. Three review rounds at most. The full flow is in
`README.md`.
