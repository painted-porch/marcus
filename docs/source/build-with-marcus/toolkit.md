# The toolkit, job by job

`marcus-toolkit` is a small Python package with no dependencies.
It holds the client your agents use and the helpers a run needs.

```bash
pip install marcus-toolkit
```

There is one section below for each job.
Every function has a full docstring, so `help(marcus_toolkit.seed.seed_project)` gives you the details.

## Start a private server for a run

`marcus_toolkit.server` starts a Marcus server that belongs to this run alone.
It removes every model-provider key it knows from the server's environment and switches the server's model off, so the server itself cannot spend money.

```{literalinclude} examples/first_board.py
:language: python
:start-after: "# [server]"
:end-before: "# [/server]"
:dedent: 4
```

Call `start()`, and call `stop()` in a `finally` block so a failed run does not leave a server behind.

## Put cards on the board

`marcus_toolkit.seed.seed_project` creates a project holding exactly the cards you list, then reads it back to confirm.

```{literalinclude} examples/first_board.py
:language: python
:start-after: "# [run]"
:end-before: "# [/run]"
:dedent: 8
```

It refuses mistakes before they reach the board: an unknown field, or a dependency that names no card.
A project name containing the word "test" is refused as well, because Marcus treats such projects differently.

## Run an agent

`marcus_toolkit.agent.BoardAgent` is one agent's connection to the board.

| Call | What it does |
| --- | --- |
| `pull()` | Ask for a card. The `status` is `assigned`, `retry`, `drained`, `holding` or `error` |
| `report(status, message, evidence=...)` | Report progress, or close the card |
| `opinion(subject, what, why)` | Leave a mark on a named subject that others can read |
| `opinions()` | Read the marks |
| `decide(what, why)` | Record a decision and its reason |
| `artifact(filename, content)` | Attach a file |

Pass `hold_path` so an agent that restarts remembers the card it was holding.

## Stop a run before it overspends

`marcus_toolkit.watchdog` reads what your agents have spent and stops the run when it reaches your limit.
Your agents must write one row for each model call, with `marcus_toolkit.usage.write_usage_row`.

It checks on a timer, every 30 seconds by default, so a run can pass the limit slightly before it stops.

## Keep a record you can trust

- `marcus_toolkit.record.RunRecord` makes one folder for each run and writes down every setting that applied.
- `marcus_toolkit.integrity` hashes the code that ran, so a result can be tied to an exact version.

## Measure a run

- `marcus_toolkit.measure` counts cards finished, requests for work, and how many of those requests found nothing.
- `marcus_toolkit.sampler` reads the board every few seconds, so you can see how much work was available over time.

## Tell Marcus what your agents spent

`marcus_toolkit.cost` sends your agents' model calls to Marcus's own cost ledger.
Use it when you want the cost next to the card it paid for.

## Not using Python?

The [toolkit repository](https://github.com/painted-porch/marcus-toolkit) has a Node client in its `node/` folder.
For any other language, call the tools in the [kernel contract](kernel-contract.md) over MCP.
