# Projects and boards

This page explains how Marcus keeps track of projects, how it serves several at once, what it means for one of them to be active, and how the kernel talks to the database or service that holds the cards.

Three words matter here:

- A **project** is a name, a set of card-type rules, and directions for finding a board.
- A **board** is where the cards are stored.
- A **provider** is the code that reads and writes one kind of board, such as SQLite.

## The project registry

The registry is the list of projects a server knows.
It is `ProjectRegistry` in `src/core/project_registry.py`, and it is saved in `marcus_state/projects.json` in the data directory.

Each entry is a `ProjectConfig` in `src/core/project_registry.py`:

| Field | What it holds |
| --- | --- |
| `id` | The project's id, used on every card and record |
| `name` | The name people see |
| `provider`, `provider_config` | Which kind of board, and how to open it. For SQLite this includes the database file. |
| `task_type_registrations` | What the project declared about its card types. See [the kernel contract](../../build-with-marcus/kernel-contract.md), section 5. |
| `has_commit_based_recovery` | Whether its agents save work in git, which changes the instructions they are given |
| `tags`, `created_at`, `last_used` | Labels and times |

The same file has one more entry, `active_project`, which names the active project.
It has no `id`, so code that loops over the file must skip it.

For a SQLite project, the `id` in the registry and the `project_id` on its cards are the same string.
For Planka and Linear they differ, because those services give their own ids.
`bound_project_id` in `src/core/kanban_project_scope.py` handles both cases, so use it instead of comparing ids yourself.

## Each project has a desk

One server serves the agents of all its projects at once.
For each project it keeps a **desk**, `ProjectDesk` in `src/marcus_mcp/project_desk.py`: the project's board, its cards as they were last read, a summary, and the alarm for a project in which nothing can go on.
Agents, leases, file locks and records are kept once, for all projects.

An agent's call works with the desk of its own project.
It gets a `ProjectView`, which is the server's state with that desk on it, so a tool still writes `state.project_tasks` and `state.kanban_client` and means its project's.
The view lasts as long as the call, and opening another project in the meantime changes nothing for it.

| You have | Take the state from |
| --- | --- |
| An agent | `state_for_agent` in `src/marcus_mcp/project_desk.py` |
| A card that an agent names | `state_for_card` in `src/marcus_mcp/project_desk.py`. It also reads the board when the card is not in memory, as after a restart. An agent finds no card of another project this way. |

**A tool that uses the server's own state for an agent's call is wrong as soon as there are two projects.**

**An agent's id is one agent's on the whole server.**
Claims, heartbeats and records name the agent and not its project.
`register_agent` therefore refuses an id that is at work in another project, which `_project_that_uses` in `src/marcus_mcp/tools/agent.py` decides.
The launcher puts the beginning of the project's id into each agent's: `agent_unicorn_1-3f2a9c1b`.

## The active project

The **active** project, also called the open one, is what a call is about that names no project.
`MarcusServer.kanban_client`, `project_tasks` and `project_state` show its desk.

| What | Which project |
| --- | --- |
| Offering cards, and everything an agent does with a card | The agent's or the card's own |
| Decisions, opinions and costs an agent records | The one the agent registered to |
| Artifacts | The author's with `agent_id`; without it the card's |
| `create_tasks` | The one the call names. A call that names none is refused. |
| `get_project_status` | The one the call names, or the active one |
| The tools on [finding out why a board is stuck](health.md) | The one the call names, or the active one |

To file something under an agent's project, find it with `project_for_agent` in `src/marcus_mcp/coordinator/agent_project.py`.

### Replacing the server's board

Only two functions put a board in place while a project is made, both in `src/marcus_mcp/project_board.py`:

- `open_board_for_new_project` opens a new board and serves it once it is connected.
- `serve_active_board` serves the active project's board again.

A new board belongs to no project yet, so it shows the cards of every project in the file.
Call `serve_active_board` whenever nothing comes of the project; `create_project` does.
`src/marcus_mcp/tools/nlp.py`, where `create_project` is, never assigns `state.kanban_client` itself, and a unit test fails if it does.

## Creating, adding and switching

| Tool | What it does | Function |
| --- | --- | --- |
| `create_project` | Makes a new board, adds the cards, registers the project and makes it active | `create_project` in `src/marcus_mcp/tools/nlp.py`; the last two are `register_new_project` in `src/marcus_mcp/project_registration.py` |
| `add_project` | Registers a board that already exists, and makes it active unless told not to | `add_project` in `src/marcus_mcp/tools/project_management.py` |
| `switch_project` | Makes a known project active, by id or exact name | `switch_project` in `src/marcus_mcp/tools/project_management.py` |
| `select_project` | The same, then reloads the cards. It suggests near matches for a name it does not find. | `select_project` in `src/marcus_mcp/tools/project_management.py` |
| `remove_project` | Takes the project off the list. The cards stay in the board's database. | `remove_project` in `src/marcus_mcp/tools/project_management.py` |

A project made by `create_project` is registered as `<name> - Main Board`.
`list_projects` shows that longer name, and `switch_project` needs it.

The first project ever added becomes active, even when `make_active` is false.
Code that puts cards straight into a SQLite file should register the board with `register_sqlite_board` in `src/core/project_registry.py`.

### What a switch does

`ProjectContextManager` in `src/core/project_context_manager.py` does the work.
It opens the project's board, keeps it open for next time, and saves the choice so the server returns to it after a restart.
It keeps up to ten projects open, and closes the ones used longest ago to stay at that number.
A closed one opens again at its agents' next call.

Two things surprise people who change this code:

- **A project that is already open keeps its old settings.** If you change a project's `provider_config`, call `ProjectContextManager.invalidate_context`, or the change waits until the project is closed.
- **Every long-lived object must hear about the new board.** Assign to `server.kanban_client` and its setter tells the assignment and lease monitors. If your new object stores the client, add it to that setter.
  For a card of another project, both ask the server for that project's board.

### At startup

`MarcusServer.initialize` in `src/marcus_mcp/server.py` opens the project that was active last time.
If the setting `default_project_name` matches a project, that one is chosen instead.
The setting `single_project_mode` does not stop you having several projects.
When it is true, which is the default, and no project is active, the server opens a plain board with no project.

## Board providers

`KanbanInterface` in `src/integrations/kanban_interface.py` lists the operations every board must support.
`KanbanFactory` in `src/integrations/kanban_factory.py` picks the class from the provider's name.

| Provider | Where | State |
| --- | --- | --- |
| `sqlite` | `src/integrations/providers/sqlite_kanban.py` | Supported, and the default |
| `planka` | `src/integrations/providers/planka.py` | Best effort. Needs a Planka server and a separate program, `kanban-mcp`. |
| `github` | `src/integrations/providers/github_kanban.py` | Best effort. A server cannot open one today: the class lacks four of the required operations. |
| `linear` | `src/integrations/providers/linear_kanban.py` | Best effort. A server cannot open one today: the class needs a connection to Linear that nothing passes to it. |

**Best effort** means that a problem there is filed as an issue and does not hold up a change.
Build and test against SQLite.

### How the SQLite board behaves

- All projects share one file, `kanban.db`, unless a project names another. Each query is limited to the client's `project_id`. A client with no `project_id` sees every card in the file.
- A relative path is looked up in the data directory, never in the folder you started from. The rule is `resolve_data_path` in `src/core/paths.py`.
- The first time a process opens an existing board, it saves a copy in a `backups/` folder beside it. The newest seven are kept.
- A failed connection is logged and returns `False` instead of raising an error. If a board looks empty, read the log.

To add a column to a card, change four places in `src/integrations/providers/sqlite_kanban.py`:

1. The table text `_SCHEMA_SQL`.
2. The list in `SQLiteKanban._migrate_schema`, so that existing boards gain the column.
3. `SQLiteKanban.create_task`, which writes it.
4. `SQLiteKanban._task_from_row`, which reads it back.

Dashboards read this file, so check section 8 of the [kernel contract](../../build-with-marcus/kernel-contract.md) first.

### Writing cards from kernel code

Use `server.kanban_client`, and do not build your own.
It is wrapped by `TaskSyncingKanbanClient` in `src/marcus_mcp/kanban_task_sync.py`, which updates the server's in-memory list of cards whenever `update_task` is called.
A write through another client leaves that list out of date until the next refresh.
