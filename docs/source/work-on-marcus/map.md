# The map

This page shows what is in the Marcus repository and which parts matter for what you want to change.

## Two halves

Marcus is being split in two.

- **The kernel** is the board and its rules: who may take a card, how long they may hold it, and what counts as finished. Every project needs it, whatever its subject.
- **Extensions** use the board for one purpose. Each lives in its own repository and starts its own agents. The kernel never calls into an extension.

One extension, software building, still lives inside the kernel's repository.
It is moving out step by step, so today you will find both halves in `src/`.
Knowing which half you are reading saves the most time.

```{mermaid}
flowchart LR
    E["Extension"] -- "adds cards" --> K["Kernel"]
    A["Agents"] -- "take and report" --> K
    K -- "writes" --> F[("Board and records")]
    F -- "read only" --> C["Dashboard"]
```

## Where the kernel lives

| You want to change | Start in |
| --- | --- |
| How the server starts, and which tools it serves | `src/marcus_mcp/server.py`, `src/marcus_mcp/handlers.py` |
| Taking, finishing, sending back or declining a card | `src/marcus_mcp/tools/task.py` |
| Who may be offered a card | `src/marcus_mcp/coordinator/eligibility.py` |
| When a card's dependencies are met | `src/core/task_claimability.py` |
| How long an agent may hold a card, and recovery when it goes silent | `src/core/assignment_lease.py` |
| When the board is finished | `src/marcus_mcp/coordinator/drain.py` |
| Checking cards a program puts on the board | `src/integrations/seeded_tasks.py` |
| What a project declares about its card types | `src/core/project_registry.py` |
| The board's database | `src/integrations/providers/sqlite_kanban.py` |
| Decisions, opinions and the context an agent reads | `src/marcus_mcp/tools/context.py` |
| What a run cost | `src/cost_tracking/cost_store.py` |
| Where files are written | `src/core/paths.py` |

SQLite is the only supported board.
The Planka, Linear and GitHub boards are best effort: a problem in one of them is filed as an issue and does not block a change.

## What belongs to software building

These parts turn a product description into cards, or check the code agents write.
They are leaving the kernel, so do not build new kernel features on them.

| Part | Where |
| --- | --- |
| Breaking a description into cards | `src/ai/advanced/prd/advanced_parser.py`, `src/integrations/nlp_tools.py`, `src/marcus_mcp/coordinator/decomposer.py` |
| Checking a finished product | `src/integrations/product_smoke.py` |
| Reviewing an agent's code; nothing calls it any more, and [#977](https://github.com/painted-porch/marcus/issues/977) deletes it | `src/ai/validation/work_analyzer.py` |
| AI model providers | `src/ai/providers/llm_abstraction.py` |

`src/marcus_mcp/tools/task.py` is the hardest file to read, because both halves still meet there.
It is about 10,000 lines long.
Find your function first with [the life of one card](life-of-a-card.md) instead of reading from the top.

The full list, with a verdict and evidence for every module, is [the source classification](https://github.com/painted-porch/marcus/blob/develop/docs/architecture/src-classification.md).
It was made on 2026-12-10, so check a file still exists before relying on its row.

## What a running server writes

Everything goes under one folder, chosen by `MARCUS_DATA_DIR`.

| File | What it holds |
| --- | --- |
| `kanban.db` | The board: cards, dependencies, labels and comments |
| `marcus.db` | The records: events, decisions, artifacts and card details |
| `marcus_state/projects.json` | The projects and what each declared |
| `logs/` | What the server and the agents said to each other |
| `costs.db` | The cost ledger |

The [kernel contract](../build-with-marcus/kernel-contract.md) describes each file in section 8.
Dashboards read these files and never write them.
