# Choosing a card

This page says how `request_next_task` decides which card an agent is offered, and what it answers when it offers none.

The search is in `_find_optimal_task_original_logic`.
A function without a file below is in `src/marcus_mcp/tools/task.py`.

## The short answer

Marcus removes every card this agent may not have and offers the most urgent of the rest.
**No language model is called to choose a card.**
A model may be called afterwards, to write the instructions that go with it.

An agent holds one card at a time, so if it already has one the reply is an error that names it.

## Which cards are left out

The rules run in this order.

| Left out | Decided by |
| --- | --- |
| Cards of another project. The board read is the server's active project's, so an agent of any other project finds nothing. | `_scope_tasks_to_project` |
| Cards that are not to do | `_find_optimal_task_original_logic` |
| Cards held by an agent: leased, saved as assigned, or being handed out right now | `_find_optimal_task_original_logic` |
| Cards assigned to `Marcus` itself | `COORDINATOR_ASSIGNEE` in `src/core/task_claimability.py` |
| Cards that were split into subtasks | `parents_with_subtasks` in `src/marcus_mcp/coordinator/subtask_manager.py` |
| Cards waiting for another card | `deps_allow_claim` in `src/core/task_claimability.py` |
| Cards that will change a file another card in progress has locked | `any_held` in `src/core/file_lock_registry.py` |
| Cards whose name or label contains `deploy`, `release`, `production`, `launch` or `rollout`, while this agent can be offered anything else | `_find_optimal_task_original_logic` |
| Cards this agent may not take | `is_eligible` in `src/marcus_mcp/coordinator/eligibility.py` |

The server log says how many cards each rule left out, in one line that begins `Card search for`.
[When a board is stuck](health.md#a-card-is-ready-but-nobody-gets-it) explains how to read it.

A card that is to do but still names an agent is offered if nothing shows that the agent holds it, and the old name is kept in its `source_context`.

### Waiting for another card

A card is ready when every card it depends on is done.
Blocked and declined do not count as done, and neither does a card that is not on the board.

There is one exception, for software building.
A card labelled `type:integration` is ready when all its dependencies are done, blocked or declined and at least 80% are done, so that one dead branch does not stop the project.
A verification card among them must still be done.

### Cards this agent may not take

- An `approve` card goes only to an agent registered as a person, and a person is offered nothing else.
- A card that checks another card is never offered to the agent that did the work, or to an agent from the same vendor.
- A card type can name the roles and skills it needs.

The last two come from the card types the project declared, as [the kernel contract](../../build-with-marcus/kernel-contract.md) describes.
A refused agent gets the ordinary reply for no work, on purpose, and the reason is recorded by `_record_refusal` in `src/marcus_mcp/coordinator/eligibility.py`.

### File locks

A file lock stops two cards from changing the same file at the same time.
The files are the list `declared_files` in the card's `source_context`.
**Only the software decomposer writes that list**, so a board of cards you wrote yourself has no file locks.
The locks are checked in the search and taken by `try_acquire` in `src/core/file_lock_registry.py` just before the claim is written, and [a restart loses them](leases.md#after-a-server-restart).

## Which of the rest goes first

`first_to_offer` in `src/core/offer_order.py` compares the cards that are left, one rule after another:

1. **The most urgent goes first:** `urgent`, then `high`, `medium` and `low`.
2. Between equally urgent cards, the one that more unfinished cards wait for directly.
3. Then the one created first.
4. Then the order in the server's reading of the board, which matters for cards seeded together.

**A card is as urgent as the most urgent unfinished card that waits for it**, however far down the chain.
A `low` card that an `urgent` one needs is therefore offered before every `medium` card.
Without that, the urgent card would be stuck behind them.

So an `urgent` card at the end of a whole project makes everything before it urgent, and priorities stop telling the cards apart.
The software decomposer gives its integration card `high` for this reason.

Only the dependencies the cards declare count, and an agent's skills do not.
If the order must hold whatever the priorities say, write it as a dependency.

The same rule is in section 6 of [the kernel contract](../../build-with-marcus/kernel-contract.md).
It replaced a weighted score in [#1163](https://github.com/painted-porch/marcus/issues/1163), in which one waiting card counted for more than the whole range of priority.
Setting cards aside by software keywords, such as `deploy` above, is leaving the kernel in [#997](https://github.com/painted-porch/marcus/issues/997).
The `memory` feature's predictions are made after the choice and only added to the reply.

## Subtasks go first

Before any of this, `find_optimal_task_with_subtasks` in `src/marcus_mcp/coordinator/task_assignment_integration.py` looks for a subtask.
If one is ready, it is offered, even when a more urgent card is waiting.

Only the software decomposer makes subtasks, so on other boards this finds nothing.
The splitting itself, but not this step, is leaving the kernel in [#990](https://github.com/painted-porch/marcus/issues/990) and [#992](https://github.com/painted-porch/marcus/issues/992).

`find_next_available_subtask` in `src/marcus_mcp/coordinator/subtask_assignment.py` has its own rules:

- It takes the first subtask of every parent before the second of any.
- The dependencies of both the subtask and its parent must be done, but one marked `soft` is ignored. An ordinary card has no soft dependencies: the mark is not read.
- Both the subtask and its parent must be allowed for this agent.

With `MARCUS_ENABLE_SUBTASKS=false` this step is skipped, and subtasks are compared with the other cards.

## From choice to claim

Other agents ask at the same time, so the chosen card is checked again.

1. The card is reserved in memory, so no other search can choose it.
2. `_confirm_card_is_still_free` reads that one card from the board. If it is no longer to do, the search runs again, up to 12 times.
3. For a card that checks another, `_hold_verifier_for_claim` makes sure the work has not just been sent back.
4. The context and instructions are prepared, which may call a model.
5. The files are locked, the board is written, and [the lease](leases.md) is created.

If a step fails, the reservation is removed and the agent gets `success: false`.

## When nothing is offered

There are two answers, and `compute_board_drain` in `src/marcus_mcp/coordinator/drain.py` decides between them.

**The board is drained:** no card is ready for anyone, and none is being worked on.
The reply has `status: "BOARD_DRAINED"` and `should_exit: true`, and the agent should stop.
`drain.reason` is `complete` when every card is done and `blocked` when the rest can never become ready.

**Anything else:** the agent should wait `retry_after_seconds` and ask again.
`retry_reason` normally names the card likely to finish next, which `calculate_retry_after_seconds` works out.
It is `sent_back_for_recheck` or `file_lock_race` when a card was chosen and then lost in step 3 or 5 above.

**The wait is always 20 to 40 seconds.**
`jittered_retry_seconds` picks it at random, so that agents that started together do not all ask at the same moment.
The card named in `retry_reason` has no effect on it, and there is no setting: change `RETRY_AFTER_SECONDS`.
There is no `retry_after_seconds` when the agent already holds a card, has no project, or met a server error, so an agent loop must handle its absence.

### What drained does and does not mean

- **It ignores who is asking.** A card that no registered agent may take counts as ready, so the board stays open and agents keep waiting.
- **Any card in progress keeps the board open**, even one that no agent really holds. See [what a lease does not cover](leases.md#what-a-lease-does-not-cover).
- **A board without cards is not drained.** Its reason is `empty`, and agents wait for cards to arrive.
- **A stranded card is one that is to do, names an agent, and is held by nobody.** It is counted in `tasks_stranded` and offered like any other, unless it names `Marcus`. Release that one with `unassign_task`.

## If you change this

- **A new rule about when a card is ready** belongs in `deps_allow_claim` in `src/core/task_claimability.py`, which the search and the drain verdict share. If only the search knows it, a board can wait for ever on a card nobody is offered.
- **A new rule about who may take a card** belongs in `is_eligible` in `src/marcus_mcp/coordinator/eligibility.py`. Both the card search and the subtask search use it.
- **A new reason for leaving a card out** needs a count in `_SearchTally`, or the log line will not add up.
- **Work inside the search holds a lock that every agent waits for.** Build lookups once for the whole board, and never call a model there.
- **Run** `tests/unit/core/test_offer_order.py`, `tests/unit/marcus_mcp/test_drain_signal.py`, `tests/unit/marcus_mcp/test_eligibility_wiring.py` and `tests/unit/marcus_mcp/test_a_claim_checks_the_board.py`.
