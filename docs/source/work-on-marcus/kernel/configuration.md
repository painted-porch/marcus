# Configuration

This page says where Marcus gets its settings, which environment variables it obeys, and which settings are worth knowing.

Settings live in one JSON file, `config_marcus.json`.
A few environment variables add to it.
Many settings and variables described elsewhere do nothing, so check here before you rely on one.

## Which file is read

1. The file named by `MARCUS_CONFIG`, if that variable is set.
2. Otherwise `config_marcus.json` in the folder the server was started from.

If the file does not exist, the server prints a warning and uses the built-in defaults.
Those defaults turn the AI model on, so the server then stops with an error about a missing key.
For a server without a model, this is a complete config file:

```json
{
  "ai": {"enabled": false},
  "kanban": {"provider": "sqlite"},
  "transport": {"http_port": 4298}
}
```

The file is read once, at startup, by `MarcusConfig` in `src/config/marcus_config.py`.
Kernel code gets it from `get_config` in `src/config/marcus_config.py`.
Restart the server after you change the file.

There is an older loader, `ConfigLoader` in `src/config/config_loader.py`.
The `marcus` launcher and `Settings` in `src/config/settings.py` still use it, and it looks in more places.
Without `MARCUS_CONFIG`, the launcher can therefore report settings from a different file than the server uses.
Do not use it in new code.

## Which value wins

1. An environment variable in the first table below, where that table says it wins.
2. The value in the file.
3. The default in the code.

A value in the file can also borrow from the environment.
Write `"${CLAUDE_API_KEY}"` and the server puts in the value of that variable.
It must be the whole value: `"key-${NAME}"` is left as it is.
If the variable is not set, the setting becomes empty and a warning is logged.

This is the reliable way to use any variable you like, and the way to keep keys out of the file.

## Environment variables that work

| Variable | What it does | Read by |
| --- | --- | --- |
| `MARCUS_CONFIG` | Chooses the config file | `resolve_config_candidates` in `src/config/config_path.py` |
| `MARCUS_DATA_DIR` | Chooses the folder for the board, records, logs and cost ledger | `src/core/paths.py` |
| `MARCUS_AI_ENABLED` | Turns the AI model on or off. It wins over the file, and a misspelt value stops the server. | `MarcusConfig` in `src/config/marcus_config.py` |
| `CLAUDE_API_KEY`, `OPENAI_API_KEY` | The model key, when the file has none | `LLMAbstraction` in `src/ai/providers/llm_abstraction.py` |
| `MARCUS_CLOUD_LLM_KEY`, `MARCUS_CLOUD_LLM_URL` | Key and address for the `cloud` provider, when the file has none | `LLMAbstraction` in `src/ai/providers/llm_abstraction.py` |
| `MARCUS_LOCAL_LLM_URL`, `MARCUS_LOCAL_LLM_KEY` | Address and key for a model on your machine. They win over the file. | `LocalLLMProvider` in `src/ai/providers/local_provider.py` |
| `MARCUS_LOCAL_LLM_PATH` | Name of the local model, when the file has none | `LLMAbstraction` in `src/ai/providers/llm_abstraction.py` |
| `MARCUS_TELEMETRY` | `off` stops usage reports | `src/telemetry/client.py` |
| `MARCUS_DEBUG_LEASE` | Any value logs every decision about leases | `setup_logging` in `src/config/marcus_config.py` |
| `KANBAN_MCP_PATH` | Where the `kanban-mcp` program is, for a Planka board | `KanbanClient` in `src/integrations/kanban_client.py` |

Exporting `CLAUDE_API_KEY` or `OPENAI_API_KEY` is not enough by itself.
The startup check looks only at the file, so put `"anthropic_api_key": "${CLAUDE_API_KEY}"` in the `ai` section too.

The `marcus` launcher also loads variables from a `.env` file in the checkout.
Starting the server with `python -m` does not.

Software building reads three more: `MARCUS_DECOMPOSER`, `MARCUS_OUTCOME_COVERAGE` and `MARCUS_ENABLE_SUBTASKS`.
They do not affect a board whose cards you write yourself.

`ANTHROPIC_API_KEY` is not read, on purpose.
Setting it in your shell also changes how Claude Code bills you.

## Environment variables that do nothing

The older configuration reference lists 25 variables that override a setting.
Only four of them change what the server does: `MARCUS_AI_ENABLED` and the three `MARCUS_LOCAL_LLM_` variables above.
[#1046](https://github.com/painted-porch/marcus/issues/1046) tracks the rest.

These are the ones people try:

| Variable | Use instead |
| --- | --- |
| `MARCUS_PORT` | `transport.http_port` in the file |
| `MARCUS_KANBAN_PROVIDER` and every other `MARCUS_KANBAN_` name | The `kanban` section of the file |
| `MARCUS_LLM_PROVIDER`, `MARCUS_AI_MODEL` | `ai.provider` and `ai.model` in the file |
| `MARCUS_DEBUG` | `logging.level` in the file |

`MARCUS_LLM_PROVIDER` is the most confusing, because `./marcus status` shows the value you set while the server ignores it.

Do not set `SQLITE_KANBAN_DB_PATH` either.
Only some of the code reads it, so use `kanban.sqlite_db_path`.

## Settings worth knowing

| Setting | Default | What it does |
| --- | --- | --- |
| `transport.type` | `"http"` | `http`, `stdio` or `multi`. A command-line flag wins. |
| `transport.http_host` | `"127.0.0.1"` | Who can connect. Read [who is allowed in](server.md#who-is-allowed-in) before you change it. |
| `transport.http_port` | `4298` | The port |
| `multi_endpoint.human`, `.agent`, `.analytics` | Ports 4298, 4299, 4300 | The `port`, `host` and `enabled` of each port in `multi` mode |
| `kanban.provider` | `"sqlite"` | The kind of board. See [projects and boards](projects-and-boards.md). |
| `kanban.sqlite_db_path` | `kanban.db` in the data directory | The board's file |
| `default_project_name` | none | A project to make active at startup |
| `single_project_mode` | `true` | See [at startup](projects-and-boards.md#at-startup) |
| `ai.enabled` | `true` | `false` means no model is ever called. Boards made from a list of cards need no model. |
| `ai.provider` | `"anthropic"` | `anthropic`, `openai`, `cloud` or `local`. Only the one you name is used. |
| `ai.model` | `"claude-3-haiku-20240307"` | The model, except for `local`, which uses `ai.local_model` |
| `features.context` | `true` | Decisions and opinions need it. Leave it on. |
| `features.events` | `true` | Keeps a history of events in `marcus.db` |
| `task_lease.silence_timeout_minutes` | `45` | How long an agent may make no call before its card is offered to someone else |
| `task_lease.checkpoint_cadence_minutes` | `20` | How often an agent is expected to report. The silence timeout must be at least twice this. |
| `task_lease.max_lease_hours` | `24` | The longest an agent may hold a card |
| `registration.ttl_hours` | `24` | How long a silent agent stays registered |
| `logging.level` | `"INFO"` | How much the server logs |

The example files also contain settings that no code reads.
You can leave out the whole `mcp` section, `auto_find_board`, `features.visibility`, `transport.dual_mode`, `transport.http_enabled`, `transport.http_path`, and everything in `logging` except `level`.
The top-level `log_level` and `transport.log_level` are different settings: the first is not read, and the second sets how much the web server logs.

## The data directory

Set `MARCUS_DATA_DIR` whenever you run a second server, a test server or an experiment.
Without it, the new server writes to the same files as your first one.

Leaving it unset has a second surprise: the files do not all go to one place.

| Files | Where they go when it is not set |
| --- | --- |
| The board and `marcus.db` | `data/` in the folder you started from |
| Projects, registered agents, logs | `data/` in the Marcus checkout |
| `costs.db` | `~/.marcus/`, shared by every server you run |

The setting `data_dir` in the config file is not a substitute.
It moves `marcus.db` and nothing else.

The functions in `src/core/paths.py` hold these rules.
Call one of them for any file you add, because a unit test fails if you build a data path yourself.

## Adding a setting

1. Add a field with a default to the right class in `src/config/marcus_config.py`.
2. For a new section, also add the class to `MarcusConfig` and read it in `MarcusConfig._from_dict`.
3. Read it with `get_config` in `src/config/marcus_config.py`, and test that changing it changes something.
4. Add it to the example config files, such as `config_marcus.example.json`, if most people should see it.

A misspelt name inside a section stops the server with `unexpected keyword argument`.
A misspelt section name is ignored without a word.
This also means that a comment key such as `_comment` works at the top level of the file and stops the server anywhere else.
