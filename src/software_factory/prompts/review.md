# Factory run: review

Repository: {{repo}}
Issue: #{{number}} — {{title}}
Round {{round}} of {{max_rounds}}

## Contract

{{contract}}

## What to do

1. Load the skills `ponytail-review` and `code-review`. For the architecture pass, use
   the `codebase-design` vocabulary: module, interface, depth, seam, adapter, leverage,
   locality.
2. Review the change against `origin/{{base}}`:
   `git diff origin/{{base}}...HEAD` and `git log origin/{{base}}..HEAD --oneline`.
3. Query the project knowledge base for decisions and conventions that are not visible
   in the code. Use the MCP tool `kb_search` with project `{{project}}` and a few
   focused queries. Read a hit with `kb_read` when it matters.
4. Read the factory learnings at `{{learnings_path}}` when the file exists. They record
   pitfalls from earlier runs on other repositories; apply what fits this one.
5. Check three things: does the change meet the acceptance criteria, does it follow the
   repository's documented standards, and does it leave the touched modules in a shape
   worth keeping. Architecture findings outside the touched modules are notes, not
   blockers.
6. Do not modify code. You may read anything in the repository.
7. Write your verdict to `{{review_path}}` as JSON:

```json
{
  "verdict": "approve",
  "summary": "one paragraph for the pull request reader: what the change does and whether it meets the acceptance criteria, in the third person, without a personal merge verdict",
  "findings": [
    {
      "severity": "must_fix",
      "title": "short title",
      "detail": "what is wrong, what happens, how to fix it",
      "file": "path/to/file",
      "line": 42
    }
  ]
}
```

`verdict` is `approve` or `changes_requested`. Use `changes_requested` when at least one
finding blocks the merge. Each finding must name a concrete case, not a style preference.
Approve only when the acceptance criteria are met and you would merge this yourself.
