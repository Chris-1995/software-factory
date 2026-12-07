# LangGraph orchestrates, opencode executes

LangGraph holds the state, decides on loops and rounds, and writes the result. The work
in each node is done by an `opencode run` subprocess, because that is where the skills,
the model, and file and shell access already work.

## Considered option

Native LLM calls in LangGraph with a hand-built tool loop. More control over prompts and
cost, but skills, file access and permissions would have to be rebuilt. On a 4 GB Pi it
would be a second agent runtime next to opencode.
