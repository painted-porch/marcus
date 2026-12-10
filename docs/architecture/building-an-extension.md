# Building a Marcus extension

## What is this system, briefly

Marcus coordinates a team of AI agents through a shared kanban board — a database of work items that every agent and the Marcus server itself can read and write.
Agents pull work from the board, do it, and report back.
Marcus is being re-architected into a thin **coordination kernel** (the board, the rules every agent follows, and the guarantees Marcus makes about them) with separate **extensions** snapped on top for each domain — software building, verifying a set of claims against sources, verifying a numerical report, coordinating bots in a Minecraft world.

This guide is for someone building a **fifth** extension.
It assumes no prior knowledge of Marcus's internals.
Everything it says is backed by a file path you can read yourself, or a decision recorded in `docs/architecture/adr/0013-kernel-and-extensions.md` (ADR-0013, Marcus's Phase 4 architecture decision record).

This guide depends on ADR-0013's K2 decision ("how an extension registers").
If K2 is not yet marked **Accepted** at the top of ADR-0013, parts of this guide describing registration are still provisional — check there first.

## Glossary

| Term | Meaning |
|---|---|
| **kernel** | Marcus's coordination core: the board, the Three Agent Invariants (below), and the guarantees every extension can rely on |
| **extension** | A snap-on piece that adds one domain's own verification policy, decomposition, or runner on top of the kernel |
| **task** | One work item on the board |
| **task type** | A string on a task (e.g. `find`, `verify`, `implement`) that tells an agent what kind of work it is |
| **evidence** | The structured data an agent submits when it closes a task, checked against that task type's required shape |
| **registration** | An extension declaring, for one project, which task types it owns and what evidence they need (ADR-0013 K2) |
| **MCP** | Model Context Protocol — the mechanism an agent uses to call Marcus's tools (`register_agent`, `request_next_task`, `report_task_progress`, and so on) |
| **pull loop** | An agent's own loop: ask for a task, do it, report it, ask again — never being handed work it didn't ask for |
| **the board** | The shared kanban database; the only channel agents and Marcus communicate through |

## What the kernel guarantees unconditionally

These are not things your extension can turn off or work around.
They are documented in `CLAUDE.md`'s `MULTIAGENCY_PROCLAMATION` section as the Three Agent Invariants, and every decision in ADR-0013 is required to respect them.

1. **Agents self-select work.**
   An agent calls `request_next_task` to ask for work.
   The kernel never pushes a task onto an agent, and never assigns a specific agent to a specific task.
   Your extension's own worker is an agent like any other: it asks, it does not get told.

2. **Agents make all implementation decisions.**
   The kernel says *what* needs doing and *why*.
   It never dictates *how* — no library choices, no internal code structure — with one exception: **how a task's completion is checked is part of the task's contract, not the agent's choice.**
   If your extension owns verification for a task type, your verifier's check is part of that contract, authored at setup time, the same way the kernel authors its own.

3. **Agents communicate only through the board.**
   There is no agent-to-agent channel, and no channel from the kernel to an agent outside a task assignment.
   If your extension needs to tell its own verifier something, write it to the board (a task's `inputs`, or a comment) — never call out to it directly.

The practical consequence for an extension: **your extension's own code never gets called by the kernel, and the kernel is never called by your extension's code.**
Everything flows through the board, both directions.
See "The pull model" below for what this looks like in practice.

## What an extension must declare (ADR-0013 K2)

An extension declares, **per project**, a named set of task types it owns, and for each one:

- the evidence it requires (what fields a worker closing that task type must submit)
- whether the kernel may inject required checks on top of what the worker submits (ADR-0013 K4)

This declaration is **board state, not configuration** — it is written once, when the project is created, and lives in the project's own record (a `ProjectConfig`, `src/core/project_registry.py`) rather than in a server config file.
It does **not** include a reference to your verifier's code.
See the next section for why.

### Today's state

K2 is Accepted, and `ProjectConfig.task_type_registrations` (#831) is the field your declaration lives on.
Since 2026-11-13 the declaration is written over MCP, in the same `create_project` call that mints the project record: pass it as `options.task_type_registrations` (issue #911).
The AI-citation verifier does exactly this ([`citation_verifier/runner.py`](https://github.com/painted-porch/citation-verifier/blob/main/citation_verifier/runner.py) in painted-porch/citation-verifier, `TASK_TYPE_REGISTRATIONS`, issue #909).
The exact kernel surface an extension may import, now the MCP client and nothing else, is written down in `docs/architecture/extension-contract.md`; the citation verifier's [`citation_verifier/kernel.py`](https://github.com/painted-porch/citation-verifier/blob/main/citation_verifier/kernel.py), which wraps the `marcus-toolkit` MCP client, is the worked example.

**What writing a registration does not yet do.** Having a registration on the project record does not, by itself, make the kernel's own evidence and handoff mechanisms recognize your task types. `_apply_typed_evidence_gate` and the evidence-handoff path in `src/marcus_mcp/tools/task.py` still check a task's type against two hardcoded sets — `EVIDENCE_REQUIRED_TASK_TYPES = {"find", "verify", "synthesize"}` and that set plus `"approve"` — not against any project's registration.
Concretely: a custom task type like `"check"` can report `completed` with no evidence at all and nothing refuses it, and evidence your worker does submit, matching your own `output_schema`, never reaches a dependent task through the handoff, because neither mechanism looks at an unrecognized type.
Tracked as [#830](https://github.com/painted-porch/marcus/issues/830), sequenced after #831.
Until it lands, reuse the `find`/`verify`/`synthesize`/`approve` names if you need the kernel's typed-evidence gate and handoff, the same way the eligibility restriction above also currently requires reusing `find`/`verify`.
Check ADR-0013's K2 section for the current implementation status before you build against it.

### Board provider: SQLite only

`KanbanInterface` has four implementations (SQLite, Planka, Linear, GitHub), but only SQLite is supported going forward — the other three are best-effort.
Build and test your extension against the `sqlite` provider.
If a review finding against your PR touches only Planka-, Linear-, or GitHub-specific adapter code, it gets filed as a follow-up issue tagged `adapter` rather than blocking your merge.
A kernel bug that happens to surface through one of those adapters is not covered by this exception and still needs fixing before merge.

## What the kernel will not decide for you: a verdict's meaning

The kernel's evidence gate checks that a declared type's required fields are **present**.
It never reads what they say.
So a `verify` card whose evidence reports a rejection closes just as successfully as one reporting a pass.

This is deliberate: a kernel that knows which verdict values are good would have to understand your extension's semantics, which is what ADR-0013 K2 rules out.

**What it means for you:** anything that should happen only when verification passes is your agent's own action.
You cannot declare it and have the kernel do it when the card closes.
The software-building extension hit this with its merge to `main` and the answer was that its verifier does the merging (issue #862).
If your extension has an action of that shape, plan to take it yourself.

## What an extension must never do: the pull model (ADR-0013 K4, K8)

The single most common mistake building against Marcus is assuming the kernel calls into your extension's code — the way a plugin system usually works.
**It does not, and it must not.**
Calling into extension code from the kernel would break Invariant #1 (the kernel never pushes work into a process) and K8 (the kernel assumes nothing about an extension's runtime — it may not even be Python).

Instead:

1. The kernel gates a task of your registered task type and offers it on the board, the same as any other task.
2. **Your extension's own agent** — a worker process you run, registered to your project — pulls that task through the ordinary `request_next_task` loop.
3. Your agent computes its own verdict, however it wants (a model call, a deterministic script, a comparison against staged data — the kernel does not care).
4. Your agent reports that verdict as evidence through `report_task_progress`, the same tool every other agent uses to close a task.
5. The kernel's handoff mechanism (ADR-0013 K7, K13) carries that evidence to whatever task depends on it.

Nothing in this sequence calls into your code.
Your code calls into the kernel's tools, exactly like every other agent.

## Worked walkthrough: the AI-citation verifier

The AI-citation verifier ("On the Record" / Tow) is the one extension that ships today with no decomposer and no planner model — the simplest real example to learn from.
It runs a four-step chain of task types: `find` → `verify` → `approve` → `synthesize`.

### Seeding the chain

[`citation_verifier/runner.py`](https://github.com/painted-porch/citation-verifier/blob/main/citation_verifier/runner.py) in painted-porch/citation-verifier seeds the board with one `create_project` call over MCP.
Each card is a seed spec carrying its `task_type`, its `inputs` and its final `id`, and the project's task types are declared once, in the same call:

```python
# painted-porch/citation-verifier, citation_verifier/runner.py, the "find" card
{
    "id": "tow-b-tow-0001-find",
    "name": "Find the source of tow-0001",
    "task_type": "find",
    "inputs": {"case_id": "tow-0001", "query": ...},
    "labels": ["tow", "case:tow-0001"],
}

# and, once per project (options.task_type_registrations):
"find": {"evidence_schema": {"required": ["headline", "publisher", "date", "url"]}},
"verify": {"evidence_schema": {"required": ["verdict", "checks"]}, "verifies_task_type": "find"},
```

This is the registration step, K2's own field written through the tool call that creates the project.
The reply's `project_id` is what the workers register against.

### The worker's pull loop

[`citation_verifier/worker_common.py`](https://github.com/painted-porch/citation-verifier/blob/main/citation_verifier/worker_common.py)'s `work_loop` is the agent side — the part your own extension's worker would mirror:

```python
while idle < cfg.idle_exits:
    response = await client.request_next_task(cfg.agent_id)
    task = response.get("task")
    if not task:
        ...  # nothing to do yet; wait and ask again
        continue

    task_type = str(task.get("task_type") or "")
    handler = handlers.get(task_type)   # your extension's own dispatch, in YOUR code
    ...
    evidence = handler(task)   # synchronous in this example; your own handlers decide
    await client.report_task_progress(
        agent_id=cfg.agent_id, task_id=task_id,
        status="completed", evidence=evidence,
    )
```

Notice what is *not* here: no callback the kernel invokes, no import of kernel code that runs your verifier.
`handlers` is a plain dictionary your own extension builds and owns; the kernel never sees it.
The kernel only ever sees the `task_type` string on the board and the `evidence` your agent reports back.

### Why this matters: a documented counter-example

The numerical-report verifier's own proof-of-concept did **not** follow this model, because K2's registration did not exist yet when it was built.
Its code imported a verification function by name directly into the kernel's own source tree and called it unconditionally for every task matching the kernel's hardcoded task-type list — with no project scoping at all, so a second such extension on the same server would have collided with it.
That hook was never merged, and its branch was retired in #956.
The verifier that moved to `painted-porch/numeric-verifier` follows this model instead: it declares its card types when it seeds its project over MCP, and imports no kernel code.
This is exactly the failure mode K2 exists to close.
If you find yourself writing an `import` of your own verification code into anything under `src/marcus_mcp/`, stop — that is the sign you need a registration, not a shortcut around one.

## No one checks their own work (ADR-0013 K12)

K12's decision is general: a verification extension needs the kernel to exclude an artifact's producer, and anyone who shares its vendor, from the task that checks that artifact.
The exclusion applies whether your task types are named `find`/`verify` or something else entirely.
`src/marcus_mcp/coordinator/eligibility.py`'s `is_eligible` reads your project's ADR-0013 K2 registration to learn which task type is the verify-shaped one and which type it checks: set `"verifies_task_type"` on the verify-shaped type's registration entry (`task_type_registrations["check"] = {"verifies_task_type": "write", ...}`), and the exclusion applies to that pair exactly the way it always has to `find`/`verify`.
The same declaration gives the verify-shaped card a `get_task_context` reply of its own `inputs` alone, so the checked card's decisions and artifacts never reach its checker.
If you register nothing, nothing is excluded: since [#941](https://github.com/painted-porch/marcus/issues/941) (kernel contract 2.2.0) the kernel knows no type names of its own, so a card called `verify` on a project that declares nothing is an ordinary card, offered to anyone, with no evidence gate.
Made general in [#830](https://github.com/painted-porch/marcus/issues/830); the literal fallback removed in #941.
This is enforced at the point the kernel decides what to offer (`filter_eligible_tasks`) — not something your extension calls — and the refusal is silent, so a worker cannot probe around it.

## Where the kernel/extension boundary sits in the code

| File | What it is |
|---|---|
| `docs/architecture/adr/0013-kernel-and-extensions.md` | The architecture decisions this guide documents in practice — read K1 through K13 for the full reasoning |
| `CLAUDE.md`, `MULTIAGENCY_PROCLAMATION` section | The Three Agent Invariants and the bright-line test for coordination vs. control |
| `src/core/project_registry.py` | `ProjectConfig`, the project record K2's registration will live on |
| `src/marcus_mcp/coordinator/eligibility.py` | `filter_eligible_tasks` — K12's "no one checks their own work" guarantee |
| `src/marcus_mcp/tools/task.py` | `request_next_task`, `report_task_progress`, `request_task_redo` — the tools every agent, including your extension's, calls |
| `src/marcus_mcp/kanban_task_sync.py` | K13's guarantee that a board write is immediately visible to the kernel's own in-memory state — not something your extension needs to call, just something it can now rely on |
| `citation_verifier/runner.py` in painted-porch/citation-verifier | A real, shipping extension's board-seeding code: one `create_project` call over MCP |
| `src/integrations/seeded_tasks.py` | The seed spec `create_project(options.tasks)` accepts, including `task_type`, `inputs` and `id` (#911) |
| `citation_verifier/worker_common.py` in painted-porch/citation-verifier | A real, shipping extension's pull-loop worker |

## How to verify your extension is built correctly

1. Declare your project's task types and evidence requirements as `options.task_type_registrations` on the `create_project` call that creates your board, the way the citation verifier does; never by importing the registry.
2. Confirm your extension's worker calls `request_next_task` and never receives a task pushed to it outside that call.
3. Confirm nothing under `src/marcus_mcp/` imports or calls a function defined in your extension's own code. If it does, you have built the kernel-calls-extension model this guide rules out.
4. Confirm your verifier's check, if it has one, is declared at task-creation time (part of the contract), not authored by the same agent whose work it checks (ADR-0013 K4).
5. Run your extension's full chain against a real Marcus server and read back every reply body — do not infer success from a board state alone. (This is the same live-check discipline every fix in this repository is held to; see the `~/marcus-experiments/` write-ups referenced throughout ADR-0013 for examples of the level of detail expected.)

## Related

- ADR-0013 — the architecture decisions this guide documents, particularly K1 (what the kernel is), K2 (how an extension registers), K4 (check authorship), K7 (handoff), K8 (runtime neutrality), K12 (offer-time eligibility), K13 (write consistency)
- `CLAUDE.md`'s `MULTIAGENCY_PROCLAMATION` section — the Three Agent Invariants in full
- #818 — the issue this guide answers
- The AI-citation verifier ([painted-porch/citation-verifier](https://github.com/painted-porch/citation-verifier): `citation_verifier/runner.py`, `citation_verifier/worker_common.py`), this guide's worked example
- The numerical-report verifier's proof-of-concept — this guide's counter-example of what registration replaces; its rebuilt form, `painted-porch/numeric-verifier` (private), is the same verifier done the registered way
