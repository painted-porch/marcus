# Git Worktree Isolation

## Status

| Field | Value |
|-------|-------|
| Status | Implemented |
| Version | 2.0 |
| Date | 2026-12-22 |

## Problem

Marcus runs multiple worker agents in parallel during experiments. All agents produce code that ultimately lives in a single `implementation/` directory on the `main` branch. Without isolation, parallel agents overwrite each other's files — a failure mode we call **Type A failure**.

A naive fix would be to let agents work in isolation and merge everything at the end. But Marcus decomposes projects into a DAG of tasks with fan-in dependencies. For example, "Test Time Widget" depends on "Implement Time Widget" and needs to see its code before it can run. Integration-only-at-the-end does not work because dependent tasks need to see completed work mid-experiment.

The system needs a mechanism that provides:

1. **Isolation** — agents never interfere with each other's in-progress work
2. **Visibility** — when a task passes its check, its code becomes visible to dependent tasks immediately
3. **Attribution** — every line of code is traceable to the agent that wrote it

## Solution

Three mechanisms work together to solve this:

### 1. Per-agent git worktrees

Each worker agent gets its own git worktree checked out on a dedicated branch named `marcus/{agent_id}`. The worktree is a separate directory with its own working tree but shares the same `.git` object store as the main repository.

### 2. Per-worktree git identity

Each worktree has `git config user.name` set to the agent's ID. This ensures `git blame` and `git log` attribute commits to the correct agent without relying on global git configuration.

### 3. Landing after a check

Marcus itself never merges code (issue #969).
Every builder's card is followed by a check card, taken by the **verifier**, a separate agent from [marcus-software](https://github.com/painted-porch/marcus-software).
The verifier first looks for work of the builder's own since the card was claimed, and rejects the card when there is none (issue #970): Marcus itself accepts a completion without looking at git.
It then runs the run's check commands at the commit the builder reported.
When they pass, it puts that card's own changes on `main` and closes the check card, and only then can a dependent task start.
When they fail, or when the changes conflict with `main`, nothing reaches `main` and the builder's card goes back to the board with the reason.

## Responsibility Matrix

| Actor | Responsibility |
|-------|---------------|
| `session_launcher.py` | `git init`, create `implementation/` on `main`, commit the scaffold. Between two cards its session script keeps files left uncommitted under `refs/marcus/leftover/<agent_id>/`, and starts the next card on what `main` holds |
| `worker_host.py` | Creates one worktree per session via `WorkerHost.create_worktree()` at `worktrees/<agent_id>`. Git identity is set in the session script. |
| Marcus (the kernel) | Records the commit each claim started from, writes the check cards, and hands the builder's commit to the check. Puts nothing on `main`. |
| Verifier (`marcus_software/verifier.py`, `landing.py`) | Checks each card at the builder's commit, then puts its changes on `main` or sends the card back |
| Worker agent | Works in its worktree, commits to its branch, redoes a card that is sent back |
| Integration agent | Works in its own worktree like any worker, with everything already on `main` merged in |
| Epictetus | Uses `git blame` to attribute code per agent for contribution analysis |

## Directory Structure

```
experiment_dir/
├── config.yaml                              <- NOT in git
├── project_info.json                        <- NOT in git
├── prompts/                                 <- NOT in git
├── logs/                                    <- NOT in git
├── implementation/                          <- .git HERE, main branch
│   ├── .git/
│   ├── CLAUDE.md
│   ├── docs/architecture/...               <- design artifacts
│   ├── package.json                        <- scaffold
│   └── src/                                <- scaffold + merged code
└── worktrees/                               <- dedicated worktree directory
    ├── agent_unicorn_1/                     <- worktree, branch marcus/agent_unicorn_1
    │   ├── .git -> ../../implementation/.git
    │   └── (agent 1's isolated work)
    └── agent_unicorn_2/                     <- worktree, branch marcus/agent_unicorn_2
        ├── .git -> ../../implementation/.git
        └── (agent 2's isolated work)
```

The `worktrees/` directory is outside `implementation/` to avoid nested
tracking issues, and separate from experiment infrastructure so agents
only see code files. Each worktree's `.git` is a symlink to the shared
object store — landing is a local operation with no network overhead.

**Stale .git protection:** `run_experiment.py` removes any `.git` at the
experiment root on startup. Only `implementation/.git` should exist. A
stale root `.git` (from `rm -rf *` not removing hidden files) would cause
worktrees to branch from the wrong repo.

## Branch Structure

```
main ─────●──────●──────────────────●────●────●────────->
          |      |                  |    |    |
          |  design artifacts   card1 card2  |
          |  (Marcus)                         integration
          |
          ├── marcus/agent_unicorn_1
          |   ●──●──●──●
          |
          └── marcus/agent_unicorn_2
              ●──●──●──●
```

The `main` branch accumulates completed work. An agent keeps one branch for its whole session, and takes `main` in before each task.
Only the changes of the card that passed its check are put on `main`, never the whole branch, which may hold other cards' work (issue #730).

## Task Lifecycle with Worktrees

```
┌─────────────────────────────────────────────────────────────────┐
│                        TASK LIFECYCLE                            │
├─────────────────────────────────────────────────────────────────┤
│                                                                 │
│  1. Agent gets task                                             │
│     └──> Works in worktree, commits to marcus/{agent_id}        │
│                                                                 │
│  2. Agent reports 100%                                          │
│     └──> Validation gate runs                                   │
│                                                                 │
│  3. Validation fails?                                           │
│     └──> Agent fixes and reports again                          │
│                                                                 │
│  4. Validation passes?                                          │
│     └──> Task DONE; its check card can be taken                 │
│                                                                 │
│  5. Nothing committed, a check fails, or main conflicts?        │
│     └──> Nothing reaches main                                   │
│     └──> The task goes back to the board with the reason        │
│                                                                 │
│  6. Check passes?                                               │
│     └──> Verifier puts the changes on main, closes the check    │
│     └──> Dependent tasks can now start                          │
│                                                                 │
│  7. Agent gets next task                                        │
│     └──> Runs `git merge main --no-edit` in worktree            │
│     └──> Sees all previously completed work                     │
│                                                                 │
└─────────────────────────────────────────────────────────────────┘
```

### Per-Task Visibility (GH-302)

Worktrees are created once at spawn time, not per-task. When an agent
picks up a new task, it runs `git merge main --no-edit` to incorporate
all work already on `main`. This is enforced in two places:

1. **Shell script** (belt): before Claude starts, the worker script
   merges main into the worktree
2. **Worker prompt** (suspenders): step 5 of the task workflow says
   "FIRST: run `git merge main --no-edit` to get latest completed work"

This ensures that when Agent 2 picks up a task that depends on Agent 1's
completed work, it sees that code — because Agent 1's work was put on
main before the check closed, and Agent 2 merges main before starting.

## Interface Comparison

Marcus has three interfaces. Each handles worktree creation differently:

| Interface | Who creates worktrees? | Where? |
|-----------|----------------------|--------|
| `/marcus` skill | `session_launcher.py` via `run_experiment.py` (automatic) | In experiment runner |
| Posidonius | `session_launcher.py` via `run_experiment.py` (automatic) | Same code path |
| MCP direct | User (manual `git worktree add`) | User's responsibility |

For the `/marcus` skill and Posidonius interfaces, worktree creation is fully automated. When using the MCP server directly (without the experiment runner), the user is responsible for setting up git worktrees manually, and for bringing each branch back to `main`: without a verifier, nothing does it for them.

## What's NOT Handled (Deferred)

- **Feature branches** — There is no Feature entity. Tasks branch directly from `main`. A feature branch abstraction may be added later if experiments grow to need it.
- **Worktree cleanup** — Worktrees are not cleaned up after experiments. The entire experiment directory is disposable, so cleanup is unnecessary.

## Implementation Files

- `dev-tools/experiments/runners/worker_host.py` — `WorkerHost.create_worktree()`
- `dev-tools/experiments/runners/session_launcher.py` — `SessionLauncher.launch_session()`
- `src/integrations/verification_cards.py` — the check card after each builder's card
- `marcus_software/landing.py` in marcus-software — puts one card's checked changes on `main`

## Prerequisite: Project Scaffolding

Worktree isolation requires project scaffolding (Phase A.5) to be effective.
Without scaffolding on main before worktrees branch, each agent independently
scaffolds the same project — duplicating work and creating merge conflicts on
every shared file. See [16-project-scaffolding.md](16-project-scaffolding.md).

## See Also

- [Project Scaffolding](16-project-scaffolding.md) — shared infrastructure prerequisite for worktrees
- [Design Autocomplete](../coordination/52-design-autocomplete.md) — Phase A, produces architecture doc that scaffolding reads
- [Workspace Isolation and Feature Context](https://github.com/painted-porch/marcus/blob/main/docs/design/workspace-isolation-and-feature-context.md) — earlier design notes on isolation
- GitHub Issues: [#250](https://github.com/painted-porch/marcus/issues/250), [#249](https://github.com/painted-porch/marcus/issues/249), [#300](https://github.com/painted-porch/marcus/issues/300)
