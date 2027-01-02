# When a board is stuck

This page helps you find out why work has stopped, and how many agents a board can use.
None of the diagnostic tools changes a card, so you can call them during a run.
Two forms of `ping` do change what the server remembers, and are described below.

## Your board is stuck: do this first

1. **Read the last reply an agent got from `request_next_task`.** Its `drain` part counts every card, and `drain.reason` names the situation. The next table says what each one means.
2. **Call `get_project_status`** with your `project_id`. Look at `unfinished_tasks` for the cards that are left, and `stranded_assignments` for cards that name an agent who does not hold them.
3. **Call `check_task_dependencies`** on a card that should be moving. It lists what the card waits for, with the status of each.
4. **Call `diagnose_project`** if the cause is still not clear. It looks at the whole board for cycles, missing cards and cards with no owner.

| `drain.reason` | What it means | What to do |
| --- | --- | --- |
| `in_flight` | Somebody holds a card, or did until recently | Wait. A silent agent's card is offered again when its time runs out. |
| `claimable` | A card is ready, but not for the agent that asked | See the next section |
| `blocked` | Nothing can move without a person | Find the blocked or declined card with step 3 |
| `complete` | Every card is done | Nothing. The board is finished, not stuck. |
| `empty` | The agent's project has no cards | Check which project the agent registered to |

If the reply has no `drain` part at all, the usual causes are that the agent never registered with a project, or that it already holds a card, in which case the `error` says so.
The verdict is made by `compute_board_drain` in `src/marcus_mcp/coordinator/drain.py`.

## A card is ready but nobody gets it

The agent is told only that there is no work.
This is deliberate, so that an agent cannot discover which rule kept a card from it.

**The server log does say.**
Look for the line that begins `Card search for`, followed by the agent's id.
It counts the cards that were passed over, by reason, and comes from `summary` in `src/marcus_mcp/tools/task.py`.
The counts `not for this agent`, `file-locked` and `deployment cards set aside` lead to these causes:

| Possible cause | Where the rule is |
| --- | --- |
| Every agent asking did the work the card checks, or shares a vendor with the agent that did | `src/marcus_mcp/coordinator/eligibility.py` |
| The card's type requires a role or skills that no registered agent has | `src/marcus_mcp/coordinator/eligibility.py` |
| The card is an approval, and no person has registered | `src/marcus_mcp/coordinator/eligibility.py` |
| Another card in progress has declared the same files. Only cards written by the planner of marcus-software declare files. | `src/core/file_lock_registry.py` |
| Its name or a label contains a word such as `deploy`, `release` or `production`, so it waits until the agent can be offered nothing else | `find_optimal_task_for_agent` in `src/marcus_mcp/tools/task.py` |

None of the diagnostic tools checks these rules.
`diagnose_project` counts such a card as available, which is a useful sign: if it says a card is available and no agent gets it, look here.

## What each tool answers

`get_project_status` and `get_desired_agent_count` are part of the [kernel contract](../../build-with-marcus/kernel-contract.md), and so is a plain `ping`.
The others are for the person running the server, and may change in any release.

| Question | Tool | Code |
| --- | --- | --- |
| Is the server up? | `ping` | `ping` in `src/marcus_mcp/tools/system.py` |
| What does this card wait for, and what waits for it? | `check_task_dependencies` | `check_task_dependencies` in `src/marcus_mcp/tools/board_health.py` |
| What is wrong with the shape of the board? | `diagnose_project` | `run_automatic_diagnostics` in `src/core/task_diagnostics.py` |
| Do the board and the server agree on who holds what? | `check_assignment_health` | `AssignmentHealthChecker` in `src/monitoring/assignment_monitor.py` |
| Can I keep a copy of this moment to study later? | `capture_stall_snapshot` | `capture_project_stall_snapshot` in `src/marcus_mcp/tools/project_stall_analyzer.py` |
| Which events are in that copy? | `replay_snapshot_conversations` | `replay_stall_conversations` in `src/marcus_mcp/tools/project_stall_analyzer.py` |
| How many agents can work right now? | `get_desired_agent_count` | `compute_active_layer_signal` in `src/marcus_mcp/coordinator/scheduler.py` |
| How many agents could the whole plan use? | `get_optimal_agent_count` | `calculate_optimal_agents` in `src/marcus_mcp/coordinator/scheduler.py` |

A further tool, `check_board_health`, is meant to score the board from 0 to 100.
**Today every call to it fails** with `'MarcusConfig' object has no attribute 'get'`.
Its checks are in `BoardHealthAnalyzer` in `src/core/board_health_analyzer.py`, and they guess the skills a card needs from words in its description, not from the skills its type declares.

## Reading the answers

**`diagnose_project` names a shape, not always the cause.**
When a declined or blocked card holds up the rest, it reports `all_tasks_blocked` and suggests a cycle or a missing card.
Check the cards themselves with `check_task_dependencies` before believing the suggestion.

**`check_task_dependencies` leaves out a dependency that is not on the board.**
A card that waits for a missing card is never offered, yet this tool can show it as not blocked.
`diagnose_project` reports it as `missing_dependency`.

**All of them describe the server's active project,** not the project of whoever calls.
Only `get_project_status` takes a project.
With several projects on the server, open the one you mean with `switch_project` first; its agents and the others' work on.

**A snapshot is a file in the folder the server was started from,** under `logs/stall_snapshots/`.
It is not in the data directory with everything else.
It keeps the last 50 events, and `replay_snapshot_conversations` counts and lists those events without explaining them.

**`ping` can change things.**

| Call | Effect |
| --- | --- |
| `ping` | None |
| `ping` with `echo` set to `health` | None. The reply adds assignment and lease counts. |
| `ping` with `echo` set to `cleanup` | Forgets cards that were in the middle of being handed out |
| `ping` with `echo` set to `reset` | Forgets every assignment held in memory |

Avoid `reset` while agents are working: it leaves the leases, the saved assignments and the board as they were.
To free one card, use `unassign_task`.

In the `health` reply, `expiring_soon` means less than an hour is left.
Agents are normally given less than an hour of silence to begin with, so healthy leases are counted there too.

## How many agents

The two counts answer different questions.

| | `get_desired_agent_count` | `get_optimal_agent_count` |
| --- | --- | --- |
| Use it | Again and again during a run | Once, when planning |
| Based on | Dependencies only | Dependencies and estimated hours |
| Reads the board first | Yes | No, it uses the server's last reading |

A **layer** is a group of cards that depend only on cards in earlier groups.
`get_desired_agent_count` finds the first layer that still has unfinished work and returns how many cards are in it.

**That number includes the layer's finished cards.**
Do not start that many agents.
A launcher should start `min(desired_agent_count - in_flight_tasks, unclaimed_tasks)`, and never less than zero.

It also counts one layer at a time.
A later card can already be free while an earlier layer is unfinished, and then `frontier.tasks_claimable` in an agent's reply is the better count.
A card ready for nobody still counts here, because roles and vendors are not considered.

`get_optimal_agent_count` returns the largest number of cards that could overlap if every estimate were right.
A seeded card without an estimate counts as one hour, so on such boards the hours mean little and the number describes only the shape.
A cycle makes both tools return an error instead of a number.

## What runs by itself

**Diagnostics.**
When an agent is sent away without work and cards are still to do, the server writes the same report as `diagnose_project` to its own log.
The agent is not told, because agents took such reports as a reason to stop.
A drained board does not produce this report.

**The gridlock detector.**
`GridlockDetector` in `src/core/gridlock_detector.py` looks for a board where every card to do is waiting and none is in progress.
It only writes to the log, at most once in ten minutes.
You will rarely see it, because such a board is normally reported as drained first, and the detector is not reached.
Its `request_threshold` setting is stored but decides nothing.

**The assignment monitor.**
`AssignmentMonitor` in `src/monitoring/assignment_monitor.py` compares the saved assignments with the board every 30 seconds.
When a card has gone back to do, or belongs to somebody else, it deletes the saved assignment.
If a project was already active when the server started, the monitor stops without a message, although `check_assignment_health` still says it is running.
It never changes the board, and it does not recover cards from silent agents.
That is the work of `LeaseMonitor` in `src/core/assignment_lease.py`.

`ProjectMonitor` in `src/monitoring/project_monitor.py` is created only when the board is Planka.

## If you change this

- **A new rule about which cards are ready** belongs in `deps_allow_claim` in `src/core/task_claimability.py`. The offer, the drain verdict and the gridlock detector share it, but `run_automatic_diagnostics` in `src/core/task_diagnostics.py` has its own simpler test and must be changed too.
- **A new reason for a stuck board** belongs in the diagnostics, and never in the reply to a waiting agent.
- **A new long-running check** must be started from a tool call, as `ensure_lease_monitor_running` in `src/marcus_mcp/server.py` does. The server prepares itself on one event loop and serves on another, so a loop started during preparation stops without a message.
