# What an agent is given

This page says what an agent receives with a card, and how one agent's work reaches the next.
Read [the life of one card](../life-of-a-card.md) first if you have not followed a card from start to finish.

## The four channels

Agents never talk to each other, so everything one learns from another goes through the board.
There are four ways for it to travel, and they make different promises.

| Channel | Who writes it | Who receives it | How |
| --- | --- | --- | --- |
| Evidence | The agent that finishes a card | Every card that depends on it | Copied into the next card's `inputs` |
| Decision | Any agent, with `log_decision` | Cards that depend on that card directly or further down, and cards named in its impact text | Listed beside the card |
| Artifact | Any agent, with `log_artifact` | Cards that depend on that card, directly or further down | A name and a location, not the content |
| Opinion | Any agent, with `give_opinion` | Any agent that asks for it | Counted by subject in `query_project_history` |

**Put anything the next agent must have in evidence.**
It is the only channel that the kernel can require, and the only one that is written onto the next card.
The other three are for reasons, documents and observations.

## What comes with the card

An agent gets everything in one reply, from `request_next_task` in `src/marcus_mcp/tools/task.py`.
The [kernel contract](../../build-with-marcus/kernel-contract.md) lists the fields an extension may rely on.
The reply also carries these, which are outside the contract:

| Field in `task` | What it holds | Built by |
| --- | --- | --- |
| `full_context` | Cards that depend on this one, and recent decisions | `get_context` in `src/core/context.py` |
| `dependency_artifacts` | Artifacts of the cards directly before this one | `assemble_task_context` in `src/marcus_mcp/tools/context.py` |
| `transitive_context` | Artifacts and decisions from further up the chain | `assemble_task_context` in `src/marcus_mcp/tools/context.py` |
| `project_contract` | Output of software building's shared setup cards, and empty on any other board. It is leaving the kernel ([#1062](https://github.com/painted-porch/marcus/issues/1062)). | `assemble_task_context` in `src/marcus_mcp/tools/context.py` |
| `predictions` | Guesses about how long the card will take and how likely it is to be blocked, when the `memory` feature is on | `request_next_task` in `src/marcus_mcp/tools/task.py` |

## The instructions

`task.instructions` is one long text, assembled by `build_tiered_instructions` in `src/marcus_mcp/tools/task.py`.
It is a list of parts, and each part has its own condition.

| Part | Added when | Belongs to |
| --- | --- | --- |
| Workflow to follow, including running the code and its tests | The card is not recognised as design or testing work | Software building |
| Duty to commit regularly | Always, unless the project's record says it has no commit-based recovery | Software building |
| Main text | Always | Software building |
| Start command that must be reported | The card is labelled `type:integration` | Software building |
| Contract to own, file to fill, design documents to read | The software decomposer created the card | Software building |
| Advice for APIs, databases, user interfaces, security or documentation | A label, or for documentation the name, contains certain words | Software building |
| Acceptance criteria | The card has some | Kernel |
| What the previous agent left | The card was recovered or sent back within the last 24 hours | Kernel |
| Cards that depend on this one | There are any | Kernel |
| Reminder to log decisions | More than two cards depend on this one | Kernel |

The main text comes from `generate_task_instructions` in `src/integrations/ai_analysis_engine.py`.
With a language model configured it is one model call for each card handed out, and without one it is a fixed template.
The template also tells the agent to write tests first.

**A card about anything else still gets the software text.**
The kernel decides that a card is design or testing work by looking for those words in its name, in `get_task_type` in `src/core/task_classification.py`, and treats every other card as implementation.
Its declared `task_type` is not consulted.

The software parts are leaving the kernel ([#995](https://github.com/painted-porch/marcus/issues/995) and [#996](https://github.com/painted-porch/marcus/issues/996)), and section 9 of the contract lists them as a known gap.
Until then, a worker for another subject should read `description` and `inputs` and ignore `instructions`.
Do not add new parts.

The project record has a setting, `has_commit_based_recovery`, that removes the duty to commit.
It is read, but no tool sets it.

## How evidence reaches the next card

When a card closes with evidence, `_handoff_evidence_to_dependents` in `src/marcus_mcp/tools/task.py` copies it into the `inputs` of each card that depends on it.
Section 6 of the contract states the rules.
These are the ones you can break by editing that function:

- **Only declared types hand on evidence.** A card whose type the project did not declare hands on nothing, even if its agent sent evidence. An approval card is the one exception.
- **The card's own inputs travel too.** A third card in a chain therefore sees what the first one was given.
- **The field `raw` is dropped at every step.** It is where an agent may keep its full model output, for a person to read later.
- **Values already on the next card win.** A finished card can never overwrite what the program seeded there.
- **Closing a second time replaces the first set.** The kernel remembers which keys each card contributed, so a corrected answer leaves nothing old behind.

`_apply_handoff_to_dependent` in `src/marcus_mcp/tools/task.py` does the writing.
It reads the next card from the board while holding a lock for that card, and never trusts the copy in memory.
Keep it that way: another agent's request can replace the copy in memory at any moment.

If the board write fails, the failure is logged and the finished card stays finished.
The next agent then starts without those inputs, so look in the server log when an input is missing.

## Asking for the context again

`get_task_context` in `src/marcus_mcp/tools/context.py` returns the card's surroundings whenever an agent asks.
It differs from what came with the card in ways that are easy to miss:

- It has no `inputs`, except for a verify card.
- It has no decisions or artifacts from further up the chain than the cards directly before this one.
- Its `artifacts` include the card's own, and those of types the card's first reply leaves out, such as `temporary`.
- Its `dependent_tasks` is filled when a card is handed out, so it is empty for a card nobody has taken.

`architectural_decisions` holds at most five entries.
They come from the cards directly before this one, plus any decision whose impact text contains this card's id.
An opinion given about one of those cards is listed there as well, with `kind` set to `assessment`.

These lists are built from what the server holds in memory.
The permanent record is read with `query_project_history`.

## What a verify card is not shown

A verify card is one whose declared type checks another type.
It exists to give an independent judgement, so `get_task_context` answers it with its `inputs` and task type, and nothing else.
It leaves out the checked card's decisions, its artifacts and its reasoning.
The dropped `raw` field serves the same purpose.

**The reply that hands out the card does not follow this rule yet.**
In `request_next_task`, `full_context` and `dependency_artifacts` still carry the checked card's decisions and the names of its artifacts.
Until that is fixed, a verifier that must judge independently should read only `inputs` and `description`.

The check is at the top of `get_task_context`, before any other context is collected, and uses `verified_task_type` in `src/marcus_mcp/coordinator/task_type_registration.py`.
If you add something to an agent's context, make sure it cannot reach a verify card.
Who may take a verify card at all is a separate rule, in `src/marcus_mcp/coordinator/eligibility.py`.

## Decisions, opinions and artifacts

| | Decision | Opinion | Artifact |
| --- | --- | --- | --- |
| It says | What I chose, and why | What I see | Here is a document |
| Needs a card | Yes | No | Yes |
| Also written as a comment on the board | Yes | Yes | Only if it has a description |
| Function | `log_decision` in `src/marcus_mcp/tools/context.py` | `give_opinion` in `src/marcus_mcp/tools/context.py` | `log_artifact` in `src/marcus_mcp/tools/attachment.py` |

**Decisions and opinions share one list and differ by `kind`.**
Code that reads that list must filter on `kind` if it wants only one of them.

**Nobody is told when an opinion arrives.**
Several agents may agree on a subject, and nothing happens until some agent or program asks for the count.
Spelling does not split the count, because `normalize_subject` in `src/marcus_mcp/tools/context.py` turns `Farm Flooded` and `farm_flooded` into `farm.flooded`.

**An artifact may have a location but no file.**
With `project_root`, the content is written to a file under that folder.
Without it, the content is kept on the record only, and the location shows where the file would have been.
Read the content with `query_project_history` and the query type `artifacts`.
The fixed folders under `docs/` that `log_artifact` chooses by type are leaving the kernel ([#1062](https://github.com/painted-porch/marcus/issues/1062)).

## Two other parts that are leaving

- **Code found on GitHub.** `add_implementation` in `src/core/context.py` runs only with the GitHub board, and leaves with [#994](https://github.com/painted-porch/marcus/issues/994). On every other board `previous_implementations` and `related_patterns` are empty.
- **Guessed dependencies.** On a board whose cards a program supplied, the cards that depend on this one are exactly those declared. On other boards `analyze_dependencies` in `src/core/context.py` may add guesses, from a language model if one is on. The model's part leaves with [#1059](https://github.com/painted-porch/marcus/issues/1059).
