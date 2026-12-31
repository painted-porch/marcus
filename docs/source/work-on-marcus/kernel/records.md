# What the kernel remembers

This page shows where each record is written, who reads it back, and which function to change when you want to record something new.
For the files and fields that programs outside the kernel may read, see section 8 of [the kernel contract](../../build-with-marcus/kernel-contract.md).

The kernel keeps its records in four places: rows in `marcus.db`, JSON files in `project_history/`, log files in `logs/`, and the cost ledger `costs.db`.
They share one folder when `MARCUS_DATA_DIR` is set, and may not when it is unset (see the end of this page).

## Which writer to use

| You want to record | Use |
| --- | --- |
| Something happened, and a tool on the server saw it | `MarcusServer.log_event` in `src/marcus_mcp/server.py` |
| An agent did something, for the agent timeline | `log_agent_event` in `src/logging/agent_events.py` |
| What Marcus and an agent said to each other | `ConversationLogger` in `src/logging/conversation_logger.py` |
| A decision, an opinion or an artifact | `ProjectHistoryPersistence` in `src/core/project_history.py` |
| A model call that Marcus made | `CostRecorder` in `src/cost_tracking/cost_recorder.py` |
| A model call that someone else made | `ingest_usage_records` in `src/cost_tracking/usage_ingestion.py` |
| Any other fact, as a named collection of rows | `Persistence` in `src/core/persistence.py` |

Recording must not fail the action it describes: most writers here log a warning and carry on, and a new one should too.
The exception is an artifact stored without a project folder: the record is its only copy, so `log_artifact` refuses when it cannot be saved.

## The event bus

The **event bus** is `Events` in `src/core/events.py`.
A caller publishes an event with a type, a source and some data.
The bus saves it to the `events` collection of `marcus.db`, keeps the last 1,000 in memory, and then calls any subscribers.

**Nothing in the kernel subscribes.**
`Events.subscribe` and `Events.wait_for_event` work, but no code in `src/` calls them.
In practice it writes rows for readers of `marcus.db`, and no rule on cards depends on it.

| Publisher | What it publishes |
| --- | --- |
| `MarcusServer.log_event` in `src/marcus_mcp/server.py` | Everything it is given: startup, registrations, task requests, assignments, board refreshes. It writes the same event to the `realtime_*.jsonl` log first. |
| `request_next_task` in `src/marcus_mcp/tools/task.py` | `task_assigned` |
| `log_decision` and `give_opinion` in `src/marcus_mcp/tools/context.py` | `decision_logged` and `opinion_logged` |
| `Context` in `src/core/context.py` | `decision_logged`, `context_updated` and `implementation_found` |
| `Memory` in `src/core/memory.py` | `task_started` and `task_completed`, only while the memory feature is on |

- **A finished card has no event of its own when memory is off.** Look in the conversation log or on the board instead.
- **`EventTypes` lists more names than are used.** Search for a name before you rely on it.
- **`Events.publish_nowait` still waits for the row to be saved.** It only skips waiting for subscribers.

## Rows in marcus.db

`marcus.db` has one table, `persistence`, whose rows are JSON filed under a collection and a key.
A new collection needs no schema change: the first write creates it.
The server gives `Persistence` a `SQLitePersistence` backend.
If you pass no backend you get `FilePersistence`, which the project registry uses for `marcus_state/projects.json`.

| Collection | Written by |
| --- | --- |
| `events` | `Events` in `src/core/events.py` |
| `decisions` | `Context` in `src/core/context.py`, then `ProjectHistoryPersistence` in `src/core/project_history.py` |
| `artifacts` | `ProjectHistoryPersistence` in `src/core/project_history.py` |
| `task_metadata` | Card creation in `src/integrations/card_writer.py` and `src/integrations/board_project.py` |
| `task_outcomes`, `agent_profiles` | `Memory` in `src/core/memory.py`; project creation in `src/integrations/board_project.py` also writes outcomes |
| `project_config` | Project creation in `src/marcus_mcp/tools/nlp.py` |
| Refusals to offer a card, one collection per card | `refusals_collection` in `src/marcus_mcp/coordinator/eligibility.py` |
| `epoch_collisions`, `epoch_collision_counts` | Late completion reports, in `src/marcus_mcp/tools/task.py` |

The `events`, `context` and `memory` settings under `features` in the config file switch those three systems on or off, and all three are on by default.

Rows are kept for ever: `Persistence.cleanup` deletes old ones, but nothing calls it.
To read a large collection, filter with `where`, which `SQLitePersistence.query` turns into SQL, not with `filter_func`, which loads row after row.

## Decisions, opinions and artifacts

An opinion is stored as a decision whose `kind` is `assessment`, so one collection holds both.
A decision is written three times: once by `Context`, then by `ProjectHistoryPersistence.append_decision` to the same row with more fields, and to `project_history/<project_id>/decisions.json`.
If you add a field, add it to `Decision` in both `src/core/context.py` and `src/core/project_history.py`, which are two different classes.

The kernel reads the rows; the JSON copies are for outside readers, except that the project's name is read from them.
`query_project_history` is served by `ProjectHistoryAggregator` in `src/analysis/aggregator.py`, which joins the board, the roster, the conversation logs and `marcus.db`, and by `ProjectHistoryQuery` in `src/analysis/query_api.py`.
`ProjectHistoryPersistence.save_snapshot` writes a completion snapshot, but nothing calls it, so no project has one.

## The logs

| File under `logs/` | Written by |
| --- | --- |
| `conversations/conversations_*.jsonl` | `ConversationLogger` in `src/logging/conversation_logger.py`, every line |
| `conversations/decisions_*.jsonl` | The same logger, every line at level INFO or above |
| `conversations/realtime_*.jsonl` | `MarcusServer.log_event` in `src/marcus_mcp/server.py` |
| `agent_events/agent_events_*.jsonl` | `log_agent_event` in `src/logging/agent_events.py` |

- **The decisions log is not only decisions.** It also holds messages to and from agents. Keep the lines whose `conversation_type` is `decision`.
- **Importing the logger opens the files.** `src/logging/conversation_logger.py` creates its logger when imported, so set `MARCUS_DATA_DIR` before importing anything from `src`.
- **Two methods are placeholders.** `ConversationLogger.get_conversation_replay` always returns an empty list, and `ConversationLogger.export_decision_metrics` always returns zeros.

**Tool calls are logged too.**
`log_mcp_tool_response` in `src/logging/mcp_tool_logger.py` writes each tool's reply into the conversation log.
A success is a DEBUG line and a failure is a WARNING line, with no guess at the cause.
A reply without a `success` key counts as a failure, and so does the ordinary `request_next_task` reply that there is no card.
Over stdio, `handle_tool_call` in `src/marcus_mcp/handlers.py` logs every tool.
Over HTTP, which is the default, each tool is wrapped separately in `src/marcus_mcp/server.py`, and only the wrappers that call the logger are covered: mainly the agent tools, not the board queries, so add the call when you add a tool.
`AuditLogger` in `src/marcus_mcp/audit.py` keeps a second record in `audit_logs/`, which `get_usage_report` reads.
It records tool calls over stdio only, so an HTTP server's usage report shows no tool calls.

## The memory module

`Memory` in `src/core/memory.py` keeps how long cards took and how often each agent succeeded.
It is on by default, and servers started by `marcus-toolkit` turn it off.

| When | What happens |
| --- | --- |
| A card is offered | `request_next_task` calls the `predict_*` methods, puts the result in the reply as `predictions`, and records the start |
| A card is reported finished or blocked with `report_task_progress` | An outcome is saved to `task_outcomes` and the agent's profile to `agent_profiles` |
| No card is free | The median duration of past cards helps decide how long the agent should wait before asking again |
| The server starts | The newest 500 outcomes and 100 profiles are loaded |

The software-building decomposer also asks `Memory.get_median_duration_by_type` for a duration when it writes cards.
Which card an agent has started is held in memory only, so if the server restarts while a card is held, its completion is not recorded.
Patterns by card label are not saved either.
The "procedural" part is never filled, and the `min_samples` setting is never used.

## The cost ledger

Section 7 of [the kernel contract](../../build-with-marcus/kernel-contract.md) describes what callers send and what they get back.
Inside the kernel there are two ways in, and both end in the `token_events` table.

| Who made the call | Path |
| --- | --- |
| Marcus | The provider calls `CostRecorder.record_planner_call` in `src/cost_tracking/cost_recorder.py` |
| An agent or launcher | `record_report_cost` or `record_standalone_cost`, both in `src/cost_tracking/report_cost.py` |

For a call Marcus makes, wrap it in `CostRecorder.planner_context` with a `PlannerContext`, or it is filed under the project `unassigned`.
Name the operation in `OPERATIONS` in `src/cost_tracking/operations.py`, or the server logs a warning.
**A run is one row in `runs`.** `create_project` opens it, and the first `drained` reply closes it.
**Prices are applied when the ledger is read.** The view `v_event_cost` leaves out calls whose model has no price, and `v_event_cost_inclusive` keeps them at zero.
Use the second to count calls, or some will be missing.
A new column needs a migration in `CostStore` in `src/cost_tracking/cost_store.py`, because existing ledgers are opened in place.

## Drawing the board in a terminal

The dashboard, Cato, is a separate program, and these helpers are what remains in `src/visualization/`.

| Command | Code |
| --- | --- |
| `./marcus board` | `BoardRenderer` in `src/visualization/board_renderer.py`, and `LiveBoardWatcher` in `src/visualization/live_board.py` for live mode |
| `./marcus board --demo` | `BoardSimulator` in `src/visualization/board_simulator.py`, with pretend agents on a temporary board |
| `dev-tools/diagnostics/analyze_stall.py` | `render_snapshot` in `src/visualization/stall_dashboard.py` |

The stall display has a section for root causes, but `analyze_why` in `src/visualization/causal_analyzer.py` is an empty stand-in, so that section never finds any.

## What will surprise you

- **Without `MARCUS_DATA_DIR`, not every file lands in the same folder.** Some stores default to `data/` in the working directory and others to `data/` in the checkout, and the cost ledger goes to `~/.marcus/`. Set the variable whenever you run a private server, and ask `src/core/paths.py` for a path instead of building one.
- **`SQLitePersistence` replaces a row whole.** To change one field, read the row, change it and store it again.
