# Leases

This page says how long an agent may hold a card, what keeps the card its own, and what happens when it goes silent.

A **lease** is the record that one agent holds one card for a limited time.
The rules are in `AssignmentLeaseManager` in `src/core/assignment_lease.py`.
A function without a file below is a method of that class.

## The short answer

An agent loses its card in one of two ways:

- **It is silent for 45 minutes.** Any tool call that carries its `agent_id` starts the 45 minutes again.
- **It has held the card for three times the card's estimate.** Nothing the agent does extends this one. The limit is never below 45 minutes or above 24 hours.

The first limit is the **silence timeout** and the second is the **budget**.
A lease ends at whichever comes first, which is `effective_expiry` in `src/core/assignment_lease.py`.

When the lease has ended, the agent has one more minute, called the grace period.
The server looks for ended leases once a minute, so a silent agent's card is normally back on the board 46 to 47 minutes after its last call.

## The times and their settings

The settings go in the `task_lease` section of [the config file](configuration.md), and changing one needs a restart.

| What | Default | Setting |
| --- | --- | --- |
| Silence timeout | 45 minutes | `silence_timeout_minutes` |
| Budget | 3 times the estimate | `budget_multiplier` |
| Estimate used when a card has none | 4 hours. A card from a seeded board always has one, 1 hour if you gave none. | `default_hours` |
| Longest budget | 24 hours | `max_lease_hours` |
| Shortest budget | The silence timeout | `min_lease_hours`, which can only raise it |
| Grace period | 1 minute | `grace_period_minutes` |
| How often an agent is told to commit | 20 minutes | `checkpoint_cadence_minutes` |
| Silent losses before a card is blocked | 3 in a row | None. It is `max_silent_recoveries` in `src/core/assignment_lease.py`. |
| How often ended leases are looked for | 60 seconds | None. It is set in `LeaseMonitor` in `src/core/assignment_lease.py`. |

The silence timeout must be at least twice `checkpoint_cadence_minutes`, or every request for a card fails.
`validate_silence_checkpoint_invariant` in `src/core/lease_invariants.py` checks this, so that an agent committing on schedule is not taken for dead.

`budget_for` works out the budget.
A card estimated at one hour may be held for three, and one estimated at five minutes for 45 minutes.
Priority changes it: `high` multiplies it by 0.75 and `low` by 1.5, from `priority_multipliers`.
So does the first label that is `simple` (0.5), `complex` (1.5), `research` (2) or `epic` (3), from `complexity_multipliers`.
With `enable_adaptive` set to `false`, every card gets the same budget, worked out from `default_hours`.

### What will surprise you in the settings

- **An `urgent` card gets no multiplier.** The default table has an entry for `critical`, which is not a priority a card can have.
- **Two example config files set the grace period to 30 minutes.** With `config_marcus.local.example.json` or `config_marcus.planka.example.json`, a silent agent's card comes back after about 75 minutes, not 46.
- **These do nothing:** `warning_hours`, `max_renewals`, `renewal_decay_factor`, `stuck_threshold_renewals` and `silence_multiplier`.
- **The log always says that leases are expiring soon.** It means less than an hour is left, and the timeout is 45 minutes.
- **There is no setting per project.** `_lease_settings` in `src/marcus_mcp/server.py` looks for one, but a project's record has no such field.

## What keeps a lease alive

| The agent | Effect on the silence timeout | Where |
| --- | --- | --- |
| Makes any tool call with its `agent_id` | Starts again when the tool returns | `touch_on_tool_call` in `src/marcus_mcp/heartbeat.py` |
| Reports `in_progress` | Starts again, and the progress and message are kept for whoever comes next | `renew_lease` |
| Reports `completed` | The lease is set to end 10 minutes later while the report is checked, or at the budget if that is sooner. Then the first row applies. | `extend_for_validation` |

**During the grace period, only a progress report revives the lease.**
Any other call is too late, and the agent gets no warning before the budget runs out.

**An agent that works for a long time without calling Marcus looks dead.**
If you write an agent, make it report more often than the timeout.

An agent that is resolving a merge conflict is treated like any other: it keeps its card by reporting.

Software building adds one case.
`park_for_operator` moves the budget itself while Marcus waits for a person to correct its configuration.

## When a lease ends

`LeaseMonitor` finds the lease and asks `should_recover_expired_lease`, which leaves it alone if the board already shows the card done, blocked or declined.
The card is looked up, and given back, on the board of its own project, which `_board_of` finds: the server keeps the leases of every project, and the open project's board is often another one.
Then `recover_expired_lease` does the following:

1. It writes a note for the next agent: who held the card, how far they said they were, and their last message. It does not say where their work is, because the kernel does not know: each kind of worker is told in its own instructions how to find another agent's work. If the card had been sent back to be redone, the note keeps the reason and the count. The next agent sees it if it takes the card within 24 hours.
2. It drops the lease, so that a late report is refused, and sets the card back to do with no assignee and with the note. Both are in `_give_back`.
3. It removes the saved assignment and clears what the server remembers, including the card's file locks, through `_handle_lease_recovery` in `src/marcus_mcp/server.py`.
4. It adds the note to the card as a comment.

**If the board cannot be written, the lease comes back** and the next look, a minute later, tries again.
Without a lease nothing would ever look at the card again.

The agent that lost the card is not told until it reports: an `in_progress` report is refused with `lease_recovered`, as long as nobody else holds the card.

### A card that nobody makes progress on

A loss is **silent** when the agent never sent a progress report that was accepted, even if it made other calls.
After three silent losses in a row the card becomes blocked instead of going back to do, because the cause is probably something every agent will meet.
A loss after a progress report sets the count back to zero.
`_block_task_after_silent_recoveries` does this and explains it in a comment on the card.
To try again, fix the cause and call `unassign_task` with the card and the last agent's id, which the comment gives.
Without the agent's id the call fails, because the blocked card no longer names anyone.

## Late reports and the epoch

Marcus can take a card away, but it cannot stop the agent that had it.
Each new claim therefore gets a number one higher than the last, the **epoch**, and the agent sends it back as `lease_epoch`.
An agent that reports `completed` after losing its card gets one of these:

| Situation | Result | Where |
| --- | --- | --- |
| Someone has claimed the card since, and the report carries the old epoch | Refused with `fenced_stale_epoch` | `_fence_stale_epoch` in `src/marcus_mcp/tools/task.py` |
| The same, but the report carries no epoch | Refused with `stale_completion` while the other agent holds the card | `_record_progress` in `src/marcus_mcp/tools/task.py` |
| Nobody has claimed it since, and the agent was given it earlier and holds no other card | Checked and accepted like any other report, so the work is not wasted | `_record_progress` in `src/marcus_mcp/tools/task.py` |
| The agent was never given the card | Refused with `never_claimed` | `_was_given_card` in `src/marcus_mcp/tools/task.py` |
| The card checks work that was sent back to be redone | Refused with `sent_back_for_recheck` | `_voided_claim_refusal` in `src/marcus_mcp/tools/task.py` |

A refusal for an old epoch is recorded, and once the later attempt is finished a card is opened to compare the two.

**Only completions are checked against the epoch.**
If another agent already holds the card, a late `in_progress` report does not renew the lease or change the assignee, but its progress number is written to the board and the reply says it succeeded.

The highest epoch is stored apart from the leases, which are deleted when they end, so never work out the next one from `active_leases`.

## After a server restart

The first tool call after a restart, when a project was open before it, reads everything back, in `ensure_registrations_loaded` in `src/marcus_mcp/server.py`.
The files are in the `assignments` folder of the data directory.

| What | Survives? | Where |
| --- | --- | --- |
| Registrations and each agent's project | Yes | `registrations.json`, `RegistrationPersistence` in `src/core/registration_persistence.py` |
| Leases, with their expiry, budget and progress | Yes | `assignments.json`, `AssignmentPersistence` in `src/core/assignment_persistence.py` |
| Highest epoch of each card | Yes | `task_epochs.json`, `AssignmentPersistence` in `src/core/assignment_persistence.py` |
| Which agents were given each card | Yes | `task_claims.json`, `AssignmentPersistence` in `src/core/assignment_persistence.py` |
| The note to the next agent, with the reason and the count of redos | Yes on a SQLite board. On another board only the comment on the card remains. | Column `recovery_info` of the card |
| The last progress message | No | Only in memory |
| The count of silent losses | No. It starts from zero. | Only in memory |
| File locks | No, and cards already in progress do not get theirs back | `FileLockRegistry` in `src/core/file_lock_registry.py` |

Which card an agent holds is worked out from the leases, by `_reconcile_registrations_with_leases` in `src/marcus_mcp/server.py`.
A registration is forgotten after 24 hours without a call (`registration.ttl_hours`), unless the agent holds a card.

**Time while the server is down counts as silence.**
After an hour's stop, every lease has ended before the first call arrives, and the cards go back to the board.

## What a lease does not cover

**A card in progress without a lease is not recovered by anything.**
This can happen when someone edits the board by hand.
It counts as being worked on, so the board never drains.
Free it with `unassign_task`.

`AssignmentReconciler` in `src/core/assignment_reconciliation.py` was written to repair such cards, but the server never runs it.

## If you change this

- **Drop a lease only with `release_lease`.** It takes the lock and records the reason. A card that ends must also lose its saved assignment, its entry in `agent_tasks` and its file locks.
- **Add a new lease field in three places:** `AssignmentLease`, `_persist_lease` and `load_active_leases`. Miss one and it is lost at the next restart, without an error.
- **Add a new setting in two places:** `TaskLeaseSettings` in `src/config/marcus_config.py` and `_SETTINGS_FIELDS` in `src/core/assignment_lease.py`. A name missing from the second is ignored.
- **See why a lease did or did not end** by starting the server with `MARCUS_DEBUG_LEASE=1`.
- **Run** `tests/unit/core/test_assignment_lease.py` and `tests/unit/core/test_lease_epoch_fencing.py`.
