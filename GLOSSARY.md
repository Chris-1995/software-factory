# Software Factory

The factory takes one GitHub issue link and works it until the pull request. It is not a
chat agent but a fixed sequence with bounded loops.

## Language

**Run**:
One execution of the factory for exactly one **issue link**, from intake to the open or
merged **pull request**.
_Avoid_: job, task, pipeline

**Issue link**:
The URL of a GitHub issue. It is the only entry point of a **run**.
_Avoid_: ticket link, task

**Contract**:
The fields an issue must provide before a **run** starts: goal, context, acceptance
criteria, affected areas, non-goals.
_Avoid_: format, schema

**Role**:
One job inside a **run**, done by its own agent call. There is the **implementer** and
the **reviewer**.
_Avoid_: agent, bot

**Round**:
One pass of **implementation** and **review** inside a **run**. A run has at most three
rounds.
_Avoid_: iteration, cycle

**Worktree**:
The private working directory of a **run**. Several worktrees hang off one shared clone
of the same repo and run in parallel.
_Avoid_: checkout, working copy

**Gate**:
The check of the final commit by `no-mistakes` before a merge.
_Avoid_: check, validation

**Local build**:
Whether the machine that runs the **factory** can build the target repo (`run.local_build`).
When false, CI owns the build and failing checks become implementation rounds.
_Avoid_: local CI, offline build

**Approval**:
A human decision a **run** needs when **reversibility** is uncertain or the **rounds**
are used up.
_Avoid_: sign-off, OK

**Auto-merge**:
A merge without **approval**, allowed only when the change is small, unimportant and
**reversible**, and the **gate** passed.
_Avoid_: auto-approve

**Reversible**:
A change that can be rolled back without data loss and without a broken in-between state
(two-way door).
_Avoid_: rollbackable, safe

**Project knowledge base**:
The knowledge scope of a target repo in the machine's knowledge base. The **reviewer**
reads what the project has recorded about itself.
_Avoid_: context, memory
