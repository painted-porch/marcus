# Local development

This page shows how to run Marcus from your checkout, without spending money and without touching a server you already use.
Set up the checkout first with [Contributing](contributing.md).

## Run a private server with no model

Most kernel work needs no AI model.
Save this as `dev-config.json` anywhere outside the repository:

```json
{
  "ai": {"enabled": false},
  "kanban": {"provider": "sqlite"},
  "transport": {"http_port": 4777}
}
```

Then start the server in the foreground:

```bash
MARCUS_CONFIG=/path/to/dev-config.json \
MARCUS_DATA_DIR=/tmp/marcus-dev \
python -m src.marcus_mcp.server --http --all-tools
```

| Setting | Why |
| --- | --- |
| Its own `http_port` | So it does not collide with another server. The `--port` option has no effect. |
| Its own `MARCUS_DATA_DIR` | So it does not write to another server's board. |
| `--all-tools` | The default leaves out tools that extensions need. |

Stop it with Ctrl+C.
Delete the data folder to start again from nothing.

## Put cards on the board

Run [your first board](../build-with-marcus/first-board.md) against your checkout.
It starts its own server from your code, so it is also a quick check that a change did not break the basics:

```bash
python docs/source/build-with-marcus/examples/first_board.py --checkout .
```

It needs `pip install marcus-toolkit`.

To look at a board by hand:

```bash
sqlite3 /tmp/marcus-dev/kanban.db "SELECT name, status, assigned_to FROM tasks"
```

## After you edit

The server reads its code and its config file once, at startup.
Restart it after changing either.

## Run the tests

| Command | What it covers |
| --- | --- |
| `pytest -m unit` | The unit tests, in under a minute |
| `pytest -m unit -k lease` | Only the tests whose name contains `lease` |
| `pytest tests/contract -m contract` | A real server, checked against the kernel contract |

[Change Marcus safely](../work-on-marcus/change-safely.md) says which of them your change needs.

## Work on the Planka board

Planka is a separate board with a web page, supported as best effort.
You need it only to change its code.
It runs in Docker, and Marcus still runs from your checkout.

1. Clone and build [`kanban-mcp`](https://github.com/lwgray/kanban-mcp) beside your `marcus` folder with `npm install` and `npm run build`. If it is somewhere else, set `KANBAN_MCP_PATH` to its `dist/index.js`.
2. Start Planka with `docker compose up -d postgres planka`, and open `http://localhost:3333`. The login is `demo@demo.demo` with the password `demo`.
3. Create a board with at least one list, such as Backlog. Without one, cards cannot be created.
4. Copy `config_marcus.planka.example.json` to `config_marcus.json` and fill it in.

`docker compose down -v` stops Planka and deletes its data.
