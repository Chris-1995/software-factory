# The project knowledge base lives in the repository

Each target repository carries its knowledge in `.factory/knowledge/` as Markdown,
committed with the code. The vector index sits next to it in `.factory/knowledge/.index/`
and is ignored; a fresh clone rebuilds it on first use.

One small MCP server, `factory-kb-mcp`, serves every registered project and stays in the
global opencode config, so the knowledge is available in any session, not only during a
factory run. Every tool takes the project name. A registry at
`~/.config/software-factory/projects.json` maps the name to a checkout.

## Considered options

Reuse the machine knowledge base (wdb): less code, but it mixes machine knowledge with
project knowledge and its roots are global.

Inject search hits into the reviewer prompt: less code, but the reviewer cannot follow up
on a hit.

Per-run opencode config: keeps secrets out of the repo but makes the knowledge
unavailable outside a run. The user wants to ask a project what it already decided.
