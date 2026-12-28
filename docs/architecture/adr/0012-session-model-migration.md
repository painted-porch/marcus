# ADR 0012: Session-Model Migration — Spawn-per-Task → Long-Lived Pull-Loop Sessions

**Status:** Accepted (amended 2026-07-06: added D11 — false-recovery fencing, from
advisory-panel review; **D11 fencing deferred 2026-08-15 pending D3** — see the
D11 amendment below)

**Date:** 2026-07-05

**Deciders:** Lawrence Gray (with Claude analysis; decisions logged to Simon: `e836842e`, `b90e948a`, `9548fed8`, `40687aa6`)

**Tracking:** Epic [#706](https://github.com/lwgray/marcus/issues/706) (plan) · Epic [#701](https://github.com/lwgray/marcus/issues/701) (build-blockers, re-sequenced)

---

## Context

Marcus today spawns **one ephemeral agent process per task** — a `claude` CLI in a
tmux pane, in its own git worktree, killed after a single task. A layer triage of
all 22 open build-blockers showed that **4 of the 6 run-killing bugs live partly or
wholly in that spawning/babysitting layer** (#628 worktree explosion, #703 watchdog
false-kills, #667 respawn runaway, #700 merge-recovery wedge), while agent
platforms now provide process management natively.

The migration: **Marcus spawns nothing.** Long-lived agent **sessions** (started by
a thin *launcher* outside Marcus core) register once, then loop:
`request_next_task → work → report → repeat`. Marcus tracks agents at exactly one
level — the **lease** — and stays deliberately blind to the OS process.
Decomposition moves up to **session-seam granularity**. Provenance moves from
"one transcript per ephemeral process" to a **contract obligation** plus
task↔transcript links.

That migration forces ten design decisions and inherits five review-found
obligations. This ADR records all of them.

---

## Decisions

### D1 — Session isolation: one worktree per session

Each session gets a long-lived git worktree + branch scoped to the **session's
lifetime** (not per task). Worktree count = session count: small, stable, no churn.
Sessions pull `main` before starting each new card.

- **Why:** preserves isolation, attribution, and the #697 git-delta validation
  while deleting the per-task churn that produced #628 (279 worktrees for 9 tasks).
  Shortest migration distance.
- **Rejected:** shared-main checkout (no isolation; mid-refactor breakage visible to
  all; gate cannot evaluate one session's work); clone-per-session (heavyweight;
  its real payoff is *remote* sessions — documented as the future for distributed
  pools).
- **Implemented 2026-11-03.** The session script keeps one worktree and branch at
`worktrees/<agent_id>` for the session's life and pulls `main` before each new card.
"A new card" means the previous chore ended holding no task; a chore that ended still holding its task resumes on the tree as it stands, because pulling `main` under a half-finished card is the agent's decision.
A pull that conflicts is aborted and left for the agent, which merges `main` itself as its contract says: the mechanical path never resolves (D2).
This depends on the merge unit being one card (#730); without that, a branch spanning many cards is exactly how refused work reaches `main`.
- **Amended 2026-12-22 (#969).** The kernel no longer merges; the verifier in marcus-software puts a card's work on `main` once it passes its check.
Rejected work therefore no longer reaches `main`, and it stayed on the session branch that made it: once another session's fix landed, every later pull of `main` into that branch conflicted, and files only the rejected attempt wrote were tested with the session's next card.
So a new card now starts on exactly what `main` holds.
The script records this as a commit whose parents are the branch's tip and `main` and whose files are `main`'s, so nothing is rewritten and the recovery path still finds every earlier commit.
After a wait, when a card might still be held, it still only merges `main` and leaves a conflict to the agent.

### D2 — Merge home: hybrid — mechanical when clean, integrator card when not

> **Superseded in part, 2026-12-22 (#968, #969).** The merge left the kernel: the verifier in marcus-software puts a card's work on `main` after its check passes (`marcus_software/landing.py`).
> The card is still the unit, and nothing mechanical resolves a conflict; a conflict now sends the card back to the board rather than marking it BLOCKED.

The completion gate verifies "merges cleanly onto current main" as **evidence**. A
deliberately-dumb step (~20 lines) auto-fast-forwards clean merges. **Any conflict
spawns a board-visible integrator card** claimed by an intelligent session.

- **Why:** most merges are mechanical, but conflicts need judgment — and per
  Invariant #2, implementation judgment belongs with agents on cards, not inside
  Marcus core. This encodes the #700 lesson: the moment the mechanical path would
  need intelligence, it stops and escalates. Every merge is audited.
- **Hard rule:** the mechanical path never resolves, rebases, or recovers. No
  intelligence in the dumb path, ever.
- **Merge unit — one card, never one branch** *(added 2026-11-03, issue #730)*.
D1 scopes the branch to the session, so "merge it" has to say what *it* is.
The unit is the card: the changes between the branch tip captured when the card was claimed (its **baseline**) and the branch tip at completion.
Marcus merges that range into `main` as a single commit and leaves the agent's individual commits on the session branch, named in the landing commit's message.
- **Why the unit matters:** merging the whole branch would carry work Marcus
  explicitly refused.
A card whose completion the D11 fence rejects leaves its commits on the branch; the session's next accepted card would then land them in `main`, with nobody deciding that and the reconciliation card still open.
Per-card merging keeps the accept/reject decision and the contents of `main` in agreement.
- **The unit in practice is the card's footprint:** the files it changed between the baseline and its branch tip.
Working from files rather than from commits is what makes an agent's own conflict resolution survive, because the content of its tree is taken as it stands and no intermediate state is reapplied.
- **Two cases, decided by integration.** When the agent has already integrated the current `main` — the normal case, since the harness pulls before each card and the contract asks the agent to as well — its tree is strictly newer for everything it touched, so Marcus takes its version of the footprint with no merge and no possibility of conflict.
When `main` has moved since that integration, the footprint is merged three-way against the common ancestor, with a binary-capable patch so an image in the footprint transfers.
- **What counts as touched:** the paths every commit in the range touched, with rename detection off, plus the endpoint difference.
The per-commit union catches a file the agent deliberately reverted to its claim-time content after integrating `main`, which an endpoint diff reads as untouched; rename detection off keeps both ends of a rename, or the source survives on `main`.
A footprint path the agent's tree no longer has is deleted on `main`, because a three-way patch whose ancestor predates the file cannot express that — but only when the path existed at the baseline, so a path the task created and removed inside its own range never deletes another session's concurrent addition, and only when `main` has not changed it since, because a delete-versus-edit is a judgement call rather than a sweep.
- **Rollback:** a conflicted landing restores `main` to exactly where it stood and hands the card back.
Cleanup is restricted to the footprint: a repository-wide `git clean -fd` would delete untracked files that were already there and have nothing to do with the card.
The agent's own `git merge main` then moves it into the first case, so a conflict is recoverable rather than a dead end.
Marcus still never resolves.
- **Named residual:** when a refused card and the current card changed the **same file**, the two are inseparable in that file's content — there is no version of the file holding this card's work without the earlier change. Marcus lands it rather than guessing, and D11's reconciliation card is where the refused card's fate is decided. A refused card's changes to *other* files stay out.
- **Rejected:** branch-per-card (contradicts D1); replaying each commit
  individually (reapplies intermediate states a later commit in the same range
  already fixed, so a resolved card conflicts on its own history); building a
  merge base from the baseline plus the agent's integrated `main` (those two
  snapshots can conflict with each other, which reconstructs a conflicted
  ancestor and rejects a resolution the agent had already made — found in
  review of PR #790); quarantining rejected commits (Marcus rewriting an
  agent's history is exactly the intelligence this path forbids).
- **Conflict policy decided 2026-11-03: BLOCKED and re-report, not an integrator card.**
This decision's own wording said "any conflict spawns a board-visible integrator card", and that is **not** what ships.
A conflicted completion keeps marking the task BLOCKED with the conflict recorded, and the same agent resolves it and reports again (bug #651, PR #653).
The reason is what the board claims: accepting the completion and deferring the merge to a card means the board says DONE while `main` lacks the work, and a downstream task can be claimed against a `main` that is missing its dependency.
Marcus's value is that the board does not lie about `main`, so the gap is not reopened for convenience.
The real weakness of BLOCKED is that the task depends on its original agent still being alive, and that is addressed by making the automatic rescue task-scoped (issue #796) rather than by loosening the board.
- **Merge home, in practice:** one landing mechanism with two callers, the completion path and the recovery sweep, rather than merge code relocated into a separate home. That is what the epic's "remove merge execution from `report_task_progress`" item amounts to once #796 routes recovery through the same landing: the mechanical path exists once, is called twice, and never resolves in either.
- **Rejected:** launcher-executes-all (a dumb ops layer inherits conflict
  resolution → rebuilds #700 elsewhere); integrator-card-always (every trivial
  merge waits for a session and burns tokens).

### D3 — Liveness: silence-timeout + budget ceiling (two dials, not one lease)

The old lease conflated *"is the agent alive?"* with *"how long may it hold the
card?"*, coupling failure-detection latency to card size. Split them:

- **Liveness** = MCP-activity silence timeout, independent of card size
  (**default 45 min** — must be ≥ 2× the D8 checkpoint cadence; see the D11
  config invariant). `touch_lease` already fires on every MCP call; the D4/D8
  decision-logging obligation doubles as the heartbeat.
- **Budget ceiling** = a generous, estimate-scaled bound (~3× estimate) catching
  chatty zombies. **Replaces `max_renewals` / `stuck_task_threshold_renewals`**
  (review obligation O4).
- The #667 circuit breaker (PR #707) applies unchanged: N consecutive *silent*
  recoveries → BLOCKED.
- **Rejected:** fixed longer leases (dead session holds a 4-hour card for 4 hours);
  estimate-proportional leases (estimates unreliable; detection still scales with
  card size).

### D4 — Provenance enforcement: measured at the gate, enforced by liveness

`log_decision` is a contract obligation, but the completion gate **never rejects
for it** — it *measures* decision density and stamps a provenance score on the
completion record (the #677 `independently_verified=False` honesty-stamp pattern).
The **cadence** is enforced by the D3 silence timeout, which cannot be gamed
retroactively.

- **Why:** hard gates on self-reported virtue create retry pressure → compliance
  theater — the exact #636 failure that forced Invariant #2 v2. Liveness is the
  non-gameable channel; quality is measured where gating would be gamed.
- **Residual risk (named):** a stuck session could emit junk decisions to look
  alive — bounded by the budget ceiling and visible in post-hoc audit.

### D5 — Seam rule: structural boundaries decide *where*; hours only decide *whether*

Decomposition cuts **only** at declarable structural boundaries:

1. Repo / service / deploy-unit edges;
2. Interface surfaces where the **seam test** passes — *the boundary can be written
   as a contract smaller than either side* (schema, API, event, file format);
3. Repetition — the same operation × N independent targets.

Hours act only as a **floor**: no cut at all unless the chunk exceeds roughly one
session-day of work. The enterprise force-decompose rule and minute-scale
thresholds in `should_decompose` are removed.

- **Why:** hours-only thresholds fix card *count* but not cut *placement* (#649's
  disease). Contract-first already generates contracts — the seam test is a
  prompt-and-validation change, not new infrastructure. The Phase-4 detectors
  (#669 structure-compare, #638 orphan trees, #693 shadowed exports) are the
  safety net for wrong cuts.
- **Successor (named, not built):** coupling-graph min-cut — the #267
  topology-aware research direction. Structure-rule now, graph-cut when measured.

### D6 — Pool authority: operator-fixed session count

The launcher starts exactly the number of sessions the operator requests
(`--sessions N`). Board-depth autoscaling is a documented later enhancement;
`compute_desired_agent_count` is demoted to an **advisory** metric an operator or
future autoscaler may consult.

- **Why:** thinnest possible launcher; cost stays sovereign with the human — right
  for the current operating reality. Binding the scheduler signal would re-couple
  ops to core internals.

### D7 — Session ↔ project cardinality: 1:1 per session lifetime

A session is started *for* a project, registers once with it, and exits when the
board drains. Floating sessions (per-claim scoping across projects) are the
documented fleet future.

- **Why:** matches existing registration scoping, keeps the registration-persistence
  fix (obligation O1) small, minimizes migration surface.

### D8 — Partial-work recovery: resume-by-instruction + checkpoint duty

Keep the existing recovery handoff (next claimant picks up the dead session's
committed work, reads progress notes and decisions, continues). Add a
**checkpoint obligation** to the session contract: commit + log a decision at each
meaningful unit, at minimum **every 20 minutes** (default; paired with D3's
45-min silence timeout to satisfy the D11 ≥ 2× invariant).

**Implemented 2026-11-03.** The duty reaches the agent in Marcus's own
configured numbers, as an instruction layer on every task: commit at least
every `checkpoint_cadence_minutes`, and know that `silence_timeout_minutes`
of quiet is read as death and that only committed work can be handed over.
The recovery handoff states the same cadence, so a claimant that finds no
commits in the dead session's range knows the worker stopped before its
first checkpoint rather than wondering what it missed.
Compliance is **measured, never gated**, following D4: when a task lands,
Marcus records how many commits its range held and the longest gap between
them.
A gate on self-reported virtue invites compliance theatre; the cadence is
enforced by the D3 silence timeout, which cannot be gamed retroactively.

**What is handed forward** *(corrected 2026-11-03, issue #730)*: the dead
session's **commit range for this card**, not its branch.
This decision originally said "merges the dead session's branch", which was true while one agent held one card and wrong under D1, where that branch also carries the session's other in-flight cards.
The handoff names `<baseline>..marcus/<agent_id>` and tells the claimant to take that range; when no baseline was recorded it says so and asks the claimant to read the branch rather than swallow it.

- **Why:** at coarse granularity, non-resumable death wastes hours. The checkpoint
  duty makes resumability a property of the work rather than luck — and it *is*
  the heartbeat (D3) *is* the provenance stream (D4): three obligations collapse
  into one behavior.

### D9 — Internal subagents: aggregate mandatory, detail optional

A runtime adapter MUST report one trustworthy number per card: **aggregate
tokens/cost for the session during the card's window, subagents included**. It MAY
pass per-subagent detail through as enrichment (`parent_agent_id` exists in the
ingester schema). Marcus core never depends on any runtime's internal transcript
format.

- **Why:** the audit ledger's credibility rides on the aggregate being right;
  mandating inner detail couples the durable core to every runtime's internals.

### D10 — "A run" leaves the core

Marcus core becomes **runless** — a continuously-operating board with no
experiment start/stop coupling in core paths. "A run" becomes a **harness-side
concept**: a labeled time-window over board activity plus a session-pool
lifecycle, owned by the launcher/experiment harness. Benchmarks (the Phase-6
Shape-B gate, coordination experiments) keep full run semantics.

- **Why:** the product vision is continuous operation; the research instrument
  needs runs. This split serves both without compromise.
- **Landed 2026-11-03:** the `LiveExperimentMonitor`, the `start_experiment` /
  `end_experiment` / `get_experiment_status` tools, the MLflow tracker and the
  `EXPERIMENT_COMPLETE` response are deleted; `mlflow` is no longer a core
  dependency. The board's drain verdict closes the cost-store run, and
  `get_project_status` names the unfinished tasks for the launcher's report.

### D11 — False-recovery fencing: the two-robots-one-chore rule *(added 2026-07-06)*

**The problem this closes** (found in advisory-panel review — "Kaia" seat): under
spawn-per-task, recovery *killed* the agent — death was the fencing token, so a
recovered task could never be finished twice. The session model removes that
guarantee: Marcus is deliberately process-blind, so a session that trips the D3
silence timeout while **silently concentrating** (long build, deep work, no MCP
calls) is *still alive*. Marcus reassigns its card to another session; the first
session later reports 100%. Two live completions, one card, no rule for who wins
— and D3's timeout (15–30 min) overlapped D8's checkpoint cadence (~30 min), so
false recovery was not rare; it was designed in.

**The decision — three parts:**

1. **Lease epoch (the fencing token).** Every claim of a card stamps a
   monotonically-increasing `lease_epoch` on the assignment. Every
   `report_task_progress` call carries the epoch it was issued. A report bearing
   a **stale epoch** is never applied as a completion.
2. **Preserve, don't discard — reconcile via the board.** A stale-epoch
   completion is *not* thrown away (the O3 failure): the late session's branch
   and evidence are preserved, and Marcus spawns a **board-visible
   reconciliation card** (the D2 integrator-card pattern, reused) whose contract
   is: compare the two attempts, keep the verified better one or merge them,
   record the decision. The audit trail shows exactly what happened.
3. **Pin the dials apart.** The D3 silence timeout MUST be ≥ 2× the D8
   checkpoint cadence, enforced as a config invariant (defaults: checkpoint
   obligation ≤ every 20 min; silence timeout 45 min). False recovery becomes
   rare-by-construction instead of designed-in; when it still happens, parts 1–2
   make it safe.

- **Why:** the coordinator can take the *job* away (the lease) but not the
  *life* away (the process) — so ownership must be decided by a token both
  sides carry, not by an assumption of death. This is the classic distributed
  fencing problem; the epoch is the standard answer, and routing the conflict
  to a board card keeps resolution intelligent, audited, and consistent with
  Invariant #2.
- **Consequences:** `AssignmentLease` gains `lease_epoch`; the stale-completion
  guard (`task.py:4136-4308`) changes semantics from *reject-and-discard* to
  *fence-and-reconcile*; obligation **O3 is closed by this decision**. A
  Phase-3 verification scenario is added: falsely-recover a live session, let
  both report, assert exactly one completion, zero discarded work, one
  reconciliation card in the audit trail.

#### D11 amendment (2026-08-15): the fence is deferred, and why

An implementation attempt failed three adversarial review passes and was
stopped under a pre-agreed rule.
The passes found 7, then 6, then 1 critical defect; the worst finding of pass 2
was caused by pass 1's fix, and pass 3's was caused by pass 2's.
That is not an execution failure.
D11 as written above under-specifies the mechanism in three ways, and each
round was a different reading of the same gap.

**1. The invariant was never stated.**

"Stale" is doing all the work in the text above and is never defined.
Three rounds produced three definitions: *not equal to the live lease*, then
*not equal to the epoch high-water mark*, then *the high-water mark, except
when preserved for a re-granted agent*.
The last one broke the mechanism outright: preserving a token reissues a number
already held, and **strict monotonicity is the property that makes an epoch a
fencing token at all**.

The invariant D11 requires, stated:

> For each task, the epoch is strictly monotonic and **never reissued**.
> Every grant advances the sequence; only a same-agent continuation of an
> unbroken claim keeps its token.
> A report is stale **iff** its epoch is lower than the highest ever issued for
> that task.

Anything that hands out an epoch already held violates this, however
reasonable the local motivation.

**2. The enforcement point was never named.**

Canonical fencing tokens are enforced at the **resource**, not at the
coordinator: the resource rejects any write carrying a token at or below the
highest it has seen.
D11 places the check in Marcus, which is the coordinator.
The resources that actually need protecting are the board's DONE write and the
merge into `main`.

This is the same defect recorded separately as issue #730 (a session-scoped
branch means a fenced agent's commits reach `main` on its next completion
regardless).
**#730 is not a separate problem — it is this one, observed from the other
end.**
A fence at the coordinator protects the completion *record* while leaving both
resources unprotected.

**3. It contradicts a mechanism Marcus already ships.**

`docs/source/systems/coordination/34-agent-recovery-system.md` (removed 2026-12-22, see git history) documented that
*"the agent's next `report_task_progress` recreates the lease"* — an
intentional compensation for false-positive lease recovery.

That mechanism asserts *"recovery may have been wrong, let the agent back in."*
D11 asserts *"recovery happened, this agent is displaced."*
Both cannot be authoritative.
Layering the fence on top of the re-grant relocates the contradiction rather
than resolving it, which is precisely what each of the three rounds did.

Supporting evidence that Marcus cannot currently arbitrate ownership: the
cold-cache fallback in the completion guard exists because `agent_tasks` is
never rehydrated on restart (obligation **O1**, still open), and issue #485
documents three in-memory ownership buckets disagreeing and stranding real
work.
D11 would add a fourth ownership authority to a system that cannot keep three
in sync.

**Consequence — D11 depends on D3.**

The fence is coherent only once recovery is trustworthy enough that the
re-grant compensation can be **deleted** rather than fenced around.
Making recovery trustworthy is D3's liveness retune.
D11 must therefore be sequenced *after* D3 and after the session model exists,
not as a gate before Phase 3 begins.

**What shipped instead.**

The ownership hardening that survived all three passes, plus the epoch
**recorded and not enforced** (`_observe_epoch_collision`).
Nothing is left unprotected by this deferral: under spawn-per-task, recovery
kills the agent, so the two-live-completions failure cannot occur at all.
The recorded collisions give the number nobody currently has — how often this
actually happens — which is what the eventual design should be sized against.

Kaia architecture review: Simon `f9c511c8`.
Stop-rule record: Simon `07f37159`.

#### D11 resolution (2026-11-03): the fence, at the resource

The three gaps the amendment named are closed, in the order it required.

**The contradiction is gone.** D3's liveness retune deleted the re-grant
compensation, so "the agent's next report recreates the lease" no longer
competes with "this agent is displaced".
O1 also landed, so in-memory ownership is rehydrated on restart rather than
being a fourth authority that starts empty.

**The enforcement point is named: the resources.**
The fence runs inside the completion path before the board's DONE write and
before the merge into `main`, and it decides from the **durable epoch
high-water mark** (`task_epochs.json`), not from in-memory ownership.
A report carrying no epoch cannot be fenced by token and falls through to the
ownership guard, which is the pre-D11 behaviour.

**The merge resource is protected from the other end too**, by issue #730:
a completion merges one task's commit range rather than the whole branch, so a
fenced session's commits cannot ride into `main` on its next accepted task.
The amendment called #730 "this one, observed from the other end"; both ends
are now closed.

**Nothing is discarded.** A fenced completion is recorded on the task
(`source_context.refused_attempts`: the agent, its branch, its epoch and the
time), and a board-visible reconciliation card at URGENT priority with no
dependencies names every refused attempt alongside what is on `main`, leaving
three outcomes open: keep what is on `main`, take a refused branch's work, or
combine them. The card asks for a `log_decision` recording what was kept and
why. That is what closes obligation **O3**.

**The card is a decision task, not an implementation task.** It carries
only a `reconciliation` label, and the commit gate skips it: one permitted
outcome is keeping the work already on `main`, which changes no files, so a
gate demanding commits would make the valid answer unreachable without
manufacturing one.

**The card waits for the replacement to finish.** It is opened when the fence
fires on an already-finished task, and otherwise at the moment a completion
for that task is accepted. Opened while the replacement is still working, it
would send an agent — immediately, since it has no dependencies — to
reconcile against an implementation that is not on `main` yet, and the
replacement could then land and overwrite the recorded decision. A task
recovered more than once displaces several sessions, and each refusal updates
the card so no branch goes unmentioned.

**Sizing.** Milestone A's acceptance run measured **0** collisions, so the
fence is not responding to a measured rate: it closes a path that is rare by
construction (the pinned dials) but not impossible, and whose failure is
silent and expensive when it happens.

---

## Inherited obligations (review-found gaps — not choices)

An adversarial review of the migration plan found five failure modes that appear
only *after* going session-based. Each is assigned a home by this ADR:

| # | Obligation | Lands in |
|---|---|---|
| O1 | `agent_status` / `agent_project_map` are never rehydrated on restart (leases are) — a restart would orphan every registered session (`server.py:200-201`; the raise is `task.py:5817`, not the cited `5150-5155`, and it is swallowed by `request_next_task`'s `except` at `task.py:3015` — so it surfaces as an ordinary failed poll that a long-lived session retries forever) | **Landed 2026-11-02** (epic #706 Milestone A): `registrations.json` beside the assignment store, rehydrated on the lazy path by `rehydrate_on_tool_call` on both transports and by `request_next_task`; `last_seen` TTL eviction (24h) that never evicts a live-lease holder; idempotent re-registration |
| O2 | Cost attribution is keyed to the spawn-registry file + per-agent cwd — both deleted. Re-home the `(session → agent/run/project)` binding at register/claim time (`worker_ingester.py:24-27` and `:299-304`). **The spawn-registry half of this obligation does not exist** — no registry file is written anywhere, and `resolve_binding` has no in-repo implementation. The live consumer is **Cato** (`cato/backend/cost_ingest.py`), which requires the path shape `<experiment_dir>/worktrees/<agent_id>` and silently drops events otherwise. `task_id` is derived in-stream and is already session-safe; `run_id` is already `"unassigned"` on worker rows | Phase 3, per D9 |
| O3 | The stale-completion guard assumes agents die on recovery; a falsely-recovered *live* session would have its coarse-task output discarded (`task.py:3865-3960`) | **Closed by D11** (epoch fencing + board-mediated reconciliation) |
| O4 | ~~`max_renewals=10` / `stuck_task_threshold_renewals=5` flag healthy long tasks as stuck~~ — **premise false.** `stuck_task_threshold_renewals` is read by nothing; `max_renewals` only logs a warning and renews anyway. Deleting both is free and changes nothing about premature recovery — the mechanism that actually reclaims healthy long tasks is the progressive-timeout curve (`assignment_lease.py:1573-1594`) plus a second renewal curve at `:129-176` | **Deleted** — replaced by D3's budget ceiling |
| O5 | No session context management exists; context grows unboundedly across cards in one process | Session contract + harness loop (compaction/reset between cards), per D8's card boundaries |

---

## Consequences

- **Deleted, not fixed:** #628 (worktree explosion), #703 (thrash watchdog), and
  #667's spawn-backoff half — they are artifacts of per-task spawning.
- **Decomposition changes meaning:** fewer, chunkier, structurally-placed cards;
  the graph-quality bugs (#669/#615/#665/#637/#620/#619/#617/#649) must be
  **re-triaged at the new granularity** before being fixed (some will vanish).
- **The board remains the only channel** (Invariant #3): cross-session context
  flows through artifacts and decisions at card boundaries; nothing in this ADR
  introduces agent-to-agent communication.
- **Invariant #1 is strengthened:** the launcher sets only session *count*;
  work distribution remains pull-based self-selection. Marcus never assigns a
  session to a task.
- **What Marcus core is, after this:** board + leases + contract authoring +
  completion gates + audit/cost ledger. Everything process-shaped lives outside.

## References

- Epic #706 (migration plan, phases, verification procedure)
- Epic #701 (build-blocker triage: 18 keep / 2 split / 2 shed)
- PR #707 (#667 Fix 3a — the circuit breaker, board-policy half)
- Issue #267 (topology-aware decomposition — D5's research successor)
- Invariant #2 v2 (CLAUDE.md, Multi-Agency Proclamation) — verification authorship
- Simon decisions: `e836842e` (D1+D2), `b90e948a` (D3+D8), `9548fed8` (D4+D9),
  `40687aa6` (D5/D6/D7/D10), `9fd035c4` (the plan), `9479b614` (change set)
