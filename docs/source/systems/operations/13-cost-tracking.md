# Cost Tracking System

## Overview

Marcus keeps one record of what AI model calls cost: the **cost ledger**, a SQLite file named `costs.db`.
It holds one row per model call, with the token counts by kind, the model, who made the call, and the card (task) it was made for when there was one.
Marcus prices each row itself from its own price list.

The authoritative description of how calls reach the ledger is section 7 of the kernel contract, `docs/architecture/kernel-contract.md`.
This page is a short guide to it.

## Where the ledger lives

The file is `~/.marcus/costs.db`, or `$MARCUS_DATA_DIR/costs.db` when `MARCUS_DATA_DIR` is set (`src/core/paths.py`).
Its schema is in `src/cost_tracking/cost_store.py`.

| Table or view | What it holds |
| --- | --- |
| `token_events` | one row per model call: run, project, agent, card, model, input, output, cache-write and cache-read tokens, where the call falls, and the reporter's own dollar figure (`reported_usd`) when it has one |
| `runs` | one row per run of a project |
| `model_prices` | Marcus's price per million tokens for each model and token kind |
| `v_event_cost` | each row priced from `model_prices`; rows whose model has no price are left out |
| `v_event_cost_inclusive` | the same, with unpriced rows kept at $0.00 |

## How calls reach the ledger

| Who made the call | How it arrives | Code |
| --- | --- | --- |
| Marcus itself (planning, decomposition, analysis) | each AI provider hands the call to the cost recorder as it completes | `src/cost_tracking/cost_recorder.py` (`CostRecorder`, `PlannerContext`) |
| An agent working a card | `report_task_progress(cost=[...])`, on the progress report it already sends | `src/cost_tracking/report_cost.py` (`record_report_cost`) |
| An agent, launcher or planner with no progress report to send | the contract tool `report_cost(agent_id, cost=[...], task_id=None, controller=False)`, kernel contract 2.5.0 | `src/cost_tracking/report_cost.py` (`record_standalone_cost`), `src/marcus_mcp/tools/cost_tracking.py` |

Both agent paths take the same record shape and go through `ingest_usage_records` (`src/cost_tracking/usage_ingestion.py`).
Marcus stamps the project, the run and where the call falls:

| Attribution | Meaning |
| --- | --- |
| `held` | the call was made for a card the agent held |
| `between_tasks` | the agent held no card |
| `controller` | a planner's or controller's call |

A call is counted once by run, agent and `seq` (the call's id), so sending it twice adds nothing.
Extensions call `report_cost` through `marcus-toolkit` (`marcus_toolkit.cost`), never by writing the file.

## Reading the ledger

- The tool `get_cost_summary(run_id=None, project_id=None)` totals a run or a project.
- Cato, the dashboard, reads `costs.db` directly.

## Known limits

- The price list has no row for the newest models, so their rows price at $0.00; the reporter's own figure is kept beside each row (#1117).
- Most extensions do not report their calls yet (#1129).

## History

Until issue #959 the kernel also carried a second, older cost system: `TokenTracker` and `AIUsageMiddleware` (`src/cost_tracking/token_tracker.py`, `ai_usage_middleware.py`).
It priced every model at a fixed $0.03 per thousand tokens, wrote `token_usage.json`, and was read by nothing.
It was deleted in #959.
