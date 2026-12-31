# The life of one card

Follow one card from start to finish and you have seen most of the kernel.
Each step names the function that does it.
A function without a file is in `src/marcus_mcp/tools/task.py`.

To watch it happen, run [your first board](../build-with-marcus/first-board.md) while you read. It costs nothing.

## 1. A program puts the card on the board

An extension calls the `create_project` tool with a list of cards and a declaration of its card types.
Nothing is written until both have been checked.

| What happens | Where |
| --- | --- |
| The cards are checked: known keys, unique names, no dependency cycle | `validate_seed_specs` in `src/integrations/seeded_tasks.py` |
| The declaration is checked | `validate_task_type_registrations` in `src/core/project_registry.py` |
| The cards are built, exactly as written | `build_seeded_tasks` in `src/integrations/seeded_tasks.py` |
| The project gets its place on the board and its "About" card | `write_project` in `src/integrations/board_project.py` |
| The cards are written, all of them or none | `write_cards` in `src/integrations/card_writer.py` |

## 2. An agent registers

The agent names itself and its project.
From then on, everything it writes is filed under that project.

| What happens | Where |
| --- | --- |
| The agent is recorded | `register_agent` in `src/marcus_mcp/tools/agent.py` |
| Any later write looks up the agent's project | `project_for_agent` in `src/marcus_mcp/coordinator/agent_project.py` |

## 3. The agent asks for work

Marcus never sends a card to an agent.
The agent calls `request_next_task`, and Marcus decides what that agent may be offered.

| What happens | Where |
| --- | --- |
| The request arrives | `request_next_task` |
| Cards with unfinished dependencies are left out | `deps_allow_claim` in `src/core/task_claimability.py` |
| Cards this agent may not take are left out, such as a check of its own work | `filter_eligible_tasks` in `src/marcus_mcp/coordinator/eligibility.py` |
| The board is asked once more whether the card is still free | `_confirm_card_is_still_free` |
| The agent's instructions are written | `build_tiered_instructions` |
| The claim is recorded as a lease, which has a time limit and a number | `AssignmentLeaseManager` in `src/core/assignment_lease.py` |

The lease's number is its **epoch**.
It goes up each time the card is claimed, so a late report from an earlier holder can be recognised.

## 4. The agent works

Marcus does not watch the work.
Progress reports and other calls show that the agent is still there and keep its lease alive.
If the agent goes silent for too long, the card is offered to someone else.

| What happens | Where |
| --- | --- |
| Expired leases are looked for | `LeaseMonitor` in `src/core/assignment_lease.py` |

## 5. The agent reports that it is finished

This is where most of the rules are.
Each check can refuse the report, and the reply says why.

| What happens | Where |
| --- | --- |
| The report arrives | `report_task_progress` |
| A report from an earlier claim is refused | `_fence_stale_epoch` |
| A check of the agent's own work is refused | `_apply_self_check_gate` |
| Missing evidence is refused | `_apply_typed_evidence_gate` |
| An approval card is refused unless a person signed it | `_apply_approval_gate` |
| The evidence is copied into the cards that depend on this one | `_handoff_evidence_to_dependents` |

The kernel looks at neither git nor code, and runs neither: a report with nothing committed is accepted, and the card that checks the work rejects it.
The kernel never moves an agent's work onto another branch; [checking and merging](../software-building/checking-and-merging.md) says who does.

## 6. Or the card ends another way

| What happens | Where |
| --- | --- |
| Someone sends finished work back to be redone | `request_task_redo` |
| The agent concludes the work cannot be done | `request_task_decline` |
| The agent is stuck | `report_blocker` |
| A person has to act before anyone can go on | `request_task_park` |

Sending work back also resets the cards that checked it, because their verdicts were about the old version.

## 7. The board drains

When no card can be taken and none is being worked on, the next agent to ask is told the board is **drained** and can stop.
The server decides this from the board, so no agent has to remember to say it is finished.

| What happens | Where |
| --- | --- |
| The board is judged finished or not | `compute_board_drain` in `src/marcus_mcp/coordinator/drain.py` |
