# The server

This page explains how a Marcus server starts, how a call from an agent reaches the function that answers it, and what to change when you add a tool.

Marcus speaks **MCP** (Model Context Protocol), a standard way for an AI agent to call functions in another program.
Each function it offers is called a **tool**.
Nearly everything here is in `src/marcus_mcp/server.py`.

## Starting it

There are three ways to start the same server.

| Command | What is different |
| --- | --- |
| `python -m src.marcus_mcp.server --http --all-tools` | Runs in the foreground. This is how extensions and the contract tests start it. |
| `./marcus start` in a checkout | Runs the same module in the background, always from the checkout, and loads the checkout's `.env` file first. Its output goes to `logs/` in the checkout. |
| `marcus` from an installed package | Calls `cli_main` in `src/marcus_mcp/server.py`. It has none of the `start`, `stop` or `status` commands. |

The first two are the ones to use while you work on Marcus.

The order of events at startup is short:

1. The settings are loaded and checked. See [configuration](configuration.md).
2. `MarcusServer` in `src/marcus_mcp/server.py` is built. It opens the logs and the cost ledger, and creates the project registry.
3. `MarcusServer.initialize` loads the list of projects and opens the active project's board. See [projects and boards](projects-and-boards.md).
4. The server writes a small file saying it is running, then begins to listen.

One part waits longer.
The monitor that finds expired leases starts on the first tool call, because it must run on the event loop that serves requests.
`MarcusServer.ensure_lease_monitor_running` does this.
If you add a background job, do not start it in `initialize`: in HTTP mode, that event loop stops running before the server begins to listen.

## Ways to connect

A **transport** is how messages travel between the agent and the server.

| Flag | Transport | Which tools |
| --- | --- | --- |
| `--http` | One HTTP port | The `agent` group |
| `--http --all-tools` | One HTTP port | Every tool |
| `--multi` | Three HTTP ports: 4298 for people, 4299 for agents, 4300 for analytics | One group per port |
| `--stdio` | Standard input and output | Depends on `authenticate`, below |

With no flag, the setting `transport.type` decides, and it defaults to `http`.
The default address is `http://127.0.0.1:4298/mcp`.

The groups are the sets in `TOOL_GROUPS` in `src/marcus_mcp/tool_groups.py`.
The `agent` group leaves out some tools an extension needs, including `create_tasks`, so an extension must start the server with `--all-tools`.
That mode is the one the [kernel contract](../../build-with-marcus/kernel-contract.md) describes.

Two things have no effect today:

- **`--port` does nothing.** The server accepts it and never reads the number. Set `transport.http_port` in the config file. The three port flags of `--multi` do work.
- **`transport.http_path` does nothing** except change the address printed at startup. The path is always `/mcp`.

Also, `./marcus restart` starts again with the settings in the config file, not with the flags you used before.
A server started with `--all-tools` comes back with the `agent` group only.

## From request to function

HTTP and stdio take different routes to the same functions.

| Step | HTTP | stdio |
| --- | --- | --- |
| The tool is described to the client | From the signature of a small wrapper in `MarcusServer._register_endpoint_tools`, in `src/marcus_mcp/server.py` | By hand, in `get_tool_definitions` in `src/marcus_mcp/handlers.py` |
| The call arrives | `HeartbeatFastMCP` in `src/marcus_mcp/heartbeat.py` | `handle_tool_call` in `src/marcus_mcp/handlers.py` |
| Permission is checked | No | Yes, by `get_client_tools` in `src/marcus_mcp/tools/auth.py` |
| The list of agents is loaded, on the first call after a restart | `rehydrate_on_tool_call` in `src/marcus_mcp/heartbeat.py` | The same function |
| The work is done | A function in `src/marcus_mcp/tools/` | The same function |
| The call counts as a sign of life for the agent | `touch_on_tool_call` in `src/marcus_mcp/heartbeat.py` | The same function |

The sign of life is why a tool should take an argument named exactly `agent_id`.
A call without it does not extend the agent's lease.

Every tool function is also handed the server object, in an argument named `state` or `server`.
It reads the board, the agents and the projects from there.

## Adding a tool

1. Write the function in a file under `src/marcus_mcp/tools/`, and unit tests for it.
2. Add its name to the right groups in `TOOL_GROUPS` in `src/marcus_mcp/tool_groups.py`.
3. Add a wrapper to `MarcusServer._register_endpoint_tools` in `src/marcus_mcp/server.py`, inside an `if "your_tool" in allowed_tools:` block. Its docstring is the description the agent reads.
4. Put its name in exactly one tier in `src/marcus_mcp/kernel_contract.py`.
5. Name it in `docs/architecture/kernel-contract.md`, in the section for that tier.
6. If stdio should offer it too, add a definition and a branch in `src/marcus_mcp/handlers.py`, and add its name to `ROLE_TOOLS` in `src/marcus_mcp/tools/auth.py`.

The **tier** says who may depend on the tool.

| Tier | Meaning |
| --- | --- |
| `CONTRACT_TOOLS` | Extensions may rely on it. It needs an argument table in the contract and a version bump; [change Marcus safely](../change-safely.md) lists the files. |
| `OPERATOR_TOOLS` | For a person running a server. It can change in any release. |
| `LEAVING_WITH_TRACK_C` | Software building, on its way out ([#924](https://github.com/painted-porch/marcus/issues/924)). Do not add to it. |

Run `pytest tests/unit/marcus_mcp/test_kernel_contract_surface.py` when you are done.
It fails if the tool has no tier, if a group names a tool nothing registers, or if stdio and HTTP disagree about its arguments.

When you add an argument to an existing tool, remember the wrapper.
An argument you add only to the tool function works in your unit tests, and no agent can send it.

stdio offers fewer tools than HTTP.
`create_tasks`, `query_project_history` and `get_desired_agent_count` are in the contract and are not available over stdio.

## Who is allowed in

**Over HTTP there is no access control.**
Anyone who can reach the port can call every tool it serves, and can claim to be any agent.
There are no passwords, keys or tokens.

The protection is the network address.
The built-in default, `127.0.0.1`, accepts connections from the same machine only.
The example config files set `0.0.0.0`, which accepts connections from anywhere that can reach the machine, so change that line unless you mean it.

The `authenticate` tool does not verify anything.
It records a name and a client type, and what follows depends on the transport:

- **Over HTTP** it writes down who called. The reply contains `available_tools`, but the list is not enforced.
- **Over stdio** it decides which tools the client may use, from `ROLE_TOOLS` in `src/marcus_mcp/tools/auth.py`. Until it is called, only `ping` and `authenticate` work. The client chooses its own type, including `admin`, so this keeps a client tidy and does not keep anyone out.

The audit log in `audit_logs/`, written by `AuditLogger` in `src/marcus_mcp/audit.py`, has the same split.
It records every call over stdio, and only `authenticate` calls over HTTP.

What does protect a board is the set of rules on cards, such as refusing a report from an earlier claim.
Those apply on every transport and are in [the life of one card](../life-of-a-card.md).

## The service registry

At startup each server writes a JSON file to `~/.marcus/services/`, with its process number, command, board type and log folder.
`MarcusServiceRegistry` in `src/core/service_registry.py` does this.
It was meant to let other programs find a running server.

Nothing reads these files today, in Marcus or in its dashboards.
`MARCUS_DATA_DIR` does not move them.
A stopped server can leave its file behind, so a file there does not prove that a server is running.
