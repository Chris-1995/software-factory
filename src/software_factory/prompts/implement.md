# Factory run: implementation

Repository: {{repo}}
Issue: #{{number}} — {{title}}
Branch: {{branch}}
Round {{round}} of {{max_rounds}}

## Contract

{{contract}}

## Issue body

{{body}}

{{findings}}

## What to do

1. Load the skills `unslop` and `ponytail` and follow them. `unslop` applies when the
   change touches a user interface; `ponytail` applies always.
2. Read the code the change touches before writing. Find the existing helpers, types and
   patterns and reuse them.
3. Implement the smallest complete change that satisfies the acceptance criteria.
4. Read the factory learnings at `{{learnings_path}}` when the file exists. They record
   pitfalls from earlier runs on other repositories; apply what fits this one.
5. {{build}}
6. Do not commit, push or open a pull request, and do not rewrite history. Leave the
   changes in the working tree.
7. Keep the project knowledge base current. If `.factory/knowledge/README.md` is still
   the stub, replace it with what you found: stack, build and test commands, conventions
   that are not obvious from the code. Later runs append only what is new and durable.
   Do not rewrite knowledge that is still true.

Finish with a short summary: what changed, which checks you ran, and what you could not
verify.
