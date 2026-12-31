# The modularization plan

This document describes the plan: its goal, its decisions, its order and its rules.
It does not hold the current state of the work.
The current state is the Program board, <https://github.com/orgs/painted-porch/projects/1>, filtered to Workstream = Modularization.
If this document and the board disagree about what is done, the board is right.

Plan written 2026-11-21 from Lawrence Gray's decisions of the same day.
Umbrella epic: [#938](https://github.com/painted-porch/marcus/issues/938).

## What Marcus is, in three sentences

Marcus is an open-source coordinator where independent AI agents pull tasks from a shared task board instead of being told what to do by a central scheduler.
It is being split into a small **kernel**, meaning the board, task claiming, time limits on claims and the rules for what counts as done, and **extensions**, meaning separate programs that use the kernel for one purpose.
The extensions today verify AI citations, review clinical AI advice, verify numerical reports, referee a war game and run agents in Minecraft, and the original Marcus use, building software, is the fifth.

## The goal

The `painted-porch/marcus` repository holds nothing but the kernel.
Every extension lives in its own repository.
Every extension reaches the kernel the same way: through `marcus-toolkit`, over MCP (Model Context Protocol, the wire protocol for the kernel's tools), against a tagged kernel release.
A kernel change that breaks an extension fails the kernel's own contract tests before it merges.

## Decisions already made

These were decided by Lawrence Gray and are not open for re-decision by a session.

| Date | Decision |
| --- | --- |
| 2026-11-13 | Extensions write their cards to the board over MCP only, never by importing kernel code. |
| 2026-11-13 | Verification is a `verify` card owned by a verifier agent, not an in-process gate. |
| 2026-11-21 | The `marcus` repository holds only core kernel code; every extension moves to its own repository. |
| 2026-11-21 | Repository names: `citation-verifier`, `hospital`, `numeric-verifier` (private), `marcus-software`. |
| 2026-11-21 | The numerical verifier's data files are never committed to a repository. |
| 2026-11-21 | The website moves off the kernel repository into its own, with redirect instructions. |
| 2026-11-21 | The Minecraft deliberation layer resumes after Track B is done. |
| 2026-11-21 | The work runs one step at a time, not in parallel, in the order recorded on the board. Any issue estimated at more than three engineer-days is split into sub-issues of one to three days. |
| 2026-11-21 | The website's repository is `marcus-site`. |
| 2026-11-21 | `citation-verifier` is public. |
| 2026-11-21 | The clinical review's records go to a separate private repository, `hospital-records`, not into `hospital` with the code. |
| 2026-11-22 | `marcus-software` is public. |
| 2026-11-21 | Nothing is done on the numerical verifier's framing or its Condition D run; that decision item is parked. The B3 move stays in the order. |
| 2026-11-21 | The Minecraft item on citing a decision as grounds (Agent Invariant 2) is Blocked, waiting with the deliberation layer. |
| 2026-11-29 | #1014 is inserted as step 2, after the contract (#939) and before the contract tests (#940) and the first release (#942), so no extension pins a contract version in which `create_tasks` writes to the server's active project. The steps after it move down by one; the order is 72 steps. |
| 2026-11-29 | #942's scope is amended: every kernel release passes a release checklist (contract and unit suites, the nightly Test Suite green on `main` and `develop`, every extension's zero-spend rehearsal, and one real software-building run against a baseline recorded before Track C), and a release is cut at the end of every Track C step. |
| 2026-11-29 | #1017 is inserted as step 3, before the contract tests (#940): the nightly end-to-end must-pass test stops depending on a local `config_marcus.json` and an AI key, and `develop` gets `main`'s `tests.yml`. The nightly Test Suite has failed every night, so the contract suite must land on a run that is already green. The order is 73 steps. |
| 2026-11-29 | The 2,173 unit tests with no `unit` marker, which ran only nightly and never on a pull request, are folded into #1017, with a guard test that keeps new files marked. |
| 2026-11-30 | #1020 is inserted as step 4, before the contract tests (#940): the 81 unit tests that start a real process (`git`, `bash`, a shell) move to `tests/integration/`, which the pull-request job still runs, and a guard makes any process started from a unit test fail. 30 of them took 71 of the unit suite's 132 seconds. The order is 74 steps. |
| 2026-12-03 | #1022, #1023 and #1024, three kernel defects the contract suite (#940) found on its first run, are inserted after #940, before #941 and the first kernel release (#942). The release is the contract every extension pins to, and #1022 makes its lease and fencing promise false when a server is seeded through `create_project`, which is how every extension runs it. |
| 2026-12-03 | The kernel performance issues #1026, #1027 and the speed half of #1028 go to a backlog until modularization is finished: no extension is blocked, no contract promise covers speed, and Track C moves and splits the same code (#928, #933, #424). They are on the board as Blocked with no `Order`. |
| 2026-12-03 | #1030 is inserted as step 7, after #1022: a timing check on the kernel's hot paths, so no modularization step makes them do more work than today's baseline. It measures and fixes nothing. The order is 78 steps. |
| 2026-12-03 | #1024 also settles whether the conversation logs are part of the contract. Cato reads them from the Marcus checkout and replaces a kernel function by name, and neither is in the contract, so this is settled before the first release. |
| 2026-12-10 | Step 23 (#948) classified every `src/` package and every top-level folder; the result is section 8 of `docs/architecture/software-extension-extraction.md`. It found six places where kernel code calls software-building code that no step covered. They are inserted as steps 7.2a (#1057), 7.4a (#1058), 7.4b (#1059), 7.4c (#1060), 8b.3a (#1061) and 8b.3b (#1062), each before the step it blocks. The order is 84 steps. |
| 2026-12-10 | What #948 found dead is deleted in small pull requests, one package each. Decided with it: the nine operator tools whose every call fails are deleted, not repaired; `demo/`, the task-redundancy command with the analysis modules only it uses, and `src/marcus_mcp/agent_server.py` are deleted; `scripts/backfill_run_close_state.py` stays; the error-handling guidance in `CLAUDE.md` points at `src/core/resilience.py`; and step 9.4 (#1003) deletes `src/detection/` instead of moving it. |
| 2026-12-11 | Every kernel pull request is run against real extensions before it merges (#1071). The `Extension Rehearsals` CI job is a required check on `develop`, and a pull request that deletes or moves kernel code, or changes anything the contract describes, passes all eight rehearsals first (`scripts/rehearse_extensions.py`). Found when step 23's ten pull requests had passed every kernel check without one extension being run against them. |
| 2026-12-11 | #1028, #1027 and #1026, the three kernel performance defects parked on 2026-12-03 until the end of the program, are done now: after the release that closes step 23 and before step 24 (#957). They are not numbered steps, so the order stays 84 steps. They bound every extension's run time, and two extensions (termite mound and piano-movers) are held back by them. |
| 2026-12-11 | #1028, #1027 and #1026 are done, #1026 in eight parts (#1084 to #1087, #1091, #1093, #1094, #1098), and released as Marcus 0.4.2, kernel contract 2.2.4. A pull and a close cost the server about a twentieth of what they did, and the server answers about 100 calls a second with 100 agents where it answered 5. The many-agents test #1087 asked for found that a card could be handed to more than one agent when agents call at once; #1097 fixes it and the contract now states the rule. Lawrence Gray closed #1026 at those figures on 2026-12-11; the two proposed targets it did not reach are #1100, not yet placed in the order. Step 24 (#957) is next. |
| 2026-12-11 | The four `get_code_*` tools (`get_code_metrics`, `get_repository_metrics`, `get_code_review_metrics`, `get_code_quality_metrics`) are deleted, not moved to `painted-porch/marcus-software` with step 8b.1 (#994). Two failed on every call and two answered `success: true` with numbers written into their own source code. Step 8b.1 keeps the two modules that do real work, `src/core/code_analyzer.py` and `src/integrations/github_mcp_interface.py`. Kernel contract 2.2.5, wording only. |
| 2026-12-11 | #1100, what is left of the kernel speed work after #1026 (a pull still re-reads the whole board), is step 85: the step after step 10.6 (#1011), the last one. Its work is to send every board write through one place, and steps 25 to 84 delete or move most of today's write paths and split `task.py` into modules, so done earlier it would be done twice. Nothing waits on it: release 0.4.2 already made a pull and a close 18 times faster. Its first part, callers that arrive during a read sharing the next one (2 to 3 days), can be taken earlier on Lawrence Gray's word if a run is ever held up by pull time. The order is 85 steps. |
| 2026-12-11 | Step 24 (#957) is done: `painted-porch/marcus-software` exists and is public. It holds the package, the one module that talks to the kernel (`marcus_software/kernel.py`), the kernel-door guard (`tests/unit/test_kernel_surface.py`), and CI that opens the door against kernel release `v0.4.2` on every pull request. No software-building code has moved yet; step 25 (#958) moves the first. |
| 2026-12-11 | #918, the public record of the clinical review study, stays in this repository and is not transferred to the private `painted-porch/hospital`, as step 13 (#944) had said. Both public pages of the published study link to it, and a transfer to a private repository would have turned those links into a page readers cannot see. |
| 2026-12-19 | Four steps were done between step 24 and step 25, with board `Order` values 24.5 to 24.8, because step 25 as written would have left a software-building session's cost with no way into the ledger: Cato, the dashboard, wrote it by reading Claude Code's log files through the reader step 25 moves. Step 24.5 (#1116) gave the kernel `report_cost`, a contract tool that records model calls with or without a card (contract 2.5.0). Step 24.6 (#1119) gave `marcus-toolkit` the function that calls it. Step 24.7 (#1120) made the software launcher report each Claude Code session's totals through it. Step 24.8 (#1123) stopped Cato writing that cost. They follow two earlier decisions, that extensions write only through the server's tools (#911) and that an adopter runs the server and a client and no third program (#1031), and ADR-0013 K8, which says cost arrives through an ingestion API and not by reading one vendor's logs. The four keep their fractional `Order` values, so the numbered order stays 85 steps. |
| 2026-12-20 | Step 25 (#958) is done (#1127, painted-porch/marcus-software#2): it moved the reader of Claude Code's session logs with no caller, as decided on 2026-12-19. `src/cost_tracking/worker_ingester.py` and `worker_intent.py` are deleted from the kernel, with `CostStore.update_attribution`, and arrive in `painted-porch/marcus-software` as `marcus_software/transcript_reader.py` and `marcus_software/worker_intent.py`. There the reader hands back call records and writes nothing: #958 had said its output would become a `usage.jsonl` file "the kernel already reads", and nothing in the kernel reads such a file. Whether anything calls the moved reader, to charge a session's calls to cards turn by turn where the launcher charges whole sessions, is not decided. |
| 2026-12-20 | Step 26 (#959) deletes the second, older cost system, `TokenTracker` and `AIUsageMiddleware`, and does not extract it. Its plan said to delete when nothing reads its file, `token_usage.json`, and a search of the kernel, Cato, the toolkit, every extension and the experiment scripts found no reader; the file existed nowhere on disk. |
| 2026-12-20 | Step 27 (#960) found that the kernel's task-offer gate applied three rules after the dependency filter: a README hold that ran for every project, and two phase rules that ran only for a project setting `enforce_phase_order`, which no tool sets and none of 3,942 saved projects had on. Larry decided the same day ("do as recommended for the README"): step 28 (#961) deletes all three from the kernel, and the decomposer gives every README card it creates edges to every other card the README rule counted, as its own README card already had. |
| 2026-12-27 | A real run after step 44, with three builders on Claude Haiku 5.5, finished 19 of 19 cards in 25 minutes and found six defects that no rehearsal had. Two are in how cards are written: #1197 (two cards ask for different data fields) and #1196 (a card added for a missing feature does not wait for the parts it needs). They are inserted as steps 64.1 and 64.2, after step 64 (#993) has shown that the moved decomposer makes the same board, and before step 65. |
| 2026-12-29 | A real run after step 49, with three builders on Claude Haiku 5.5, finished 12 of 12 cards in 17 minutes, and the builder's own command started the product. It found that a progress report of 100 percent closes a card without its evidence (#1210), fixed before step 50, and that the planner drops cards as duplicates together with what they asked for (#1211). Larry decided the same day ("yes to all") that #1211 is step 64.3, after steps 64.1 and 64.2. |
| 2026-12-29 | Codex's review of the first 0.5.1 candidate (#1215) found that an agent could not park its card after a restart. Reproducing it showed more: with a second project open, a held card closed without its evidence, and a restart or a change of builder lost why work had been sent back and how often (#1216). The candidate was not merged; Larry approved the fix ("yes to all"), and 0.5.1 gets a new candidate. |
| 2026-12-30 | The one real run on the second 0.5.1 candidate (#1218) finished 19 of 19 cards and passed 9 of 9 product checks, but its summary counted one of two redos: it knew only those the verifier asked for. Larry decided ("it's ok") that a third candidate carries the fix and repeats the free checks, and that the summary is replayed on that run's saved records instead of paying for another run, because nothing a builder or the verifier uses changes. |
| 2026-12-30 | Larry decided ("go with option A") that a server gives work to the agents of every project, not only of the one that is open. It is step **64.4** (#1227), after the planner has moved out and before step 65, because steps 65 to 84 rebuild the code that hands out cards. Two projects on one server were measured first: the one that is not open finishes 0 of 5 cards and nothing says so. Until then, one project per server. |
| 2026-12-30 | Larry decided ("go with option A") that subtasks are removed from Marcus instead of being carried into the seed spec, as step 58 (#990) had planned. They date from May 2025, when one agent could not do a whole task; an agent now does most tasks alone. |
| 2026-12-30 | Larry decided ("yes") that the planner finishes the designs and first files of a project before it writes its cards, and edits none afterwards (step 59, #991). An outside program can create cards and not edit them; in 72 recorded projects, 57 had cards that the planner closed later and 18 had cards it wrote on later. The other options were a kernel tool that edits cards nobody holds, which would let every extension close a card without evidence, and a planner that registers as an agent. In step 59 the planner makes the list an extension sends; it sends it over MCP itself from step 63 (#992), when it is a program of its own. Step 61 (#1059) was done by step 58 and is closed. |
| 2026-12-31 | Larry decided ("yes", option A) that Marcus refuses a description that comes without cards and names the command that makes them, instead of calling the planner itself (step 63, #992). Marcus would have to start or import a program of marcus-software otherwise, which is what the split is to end. He also decided ("yes") that `ping` states the kernel contract's version, so that the planner can stop on an older server before a model is paid. |

## The order

The program is one sequence of 85 steps, done one at a time.
Each step's position is the Program board's `Order` field, a number from 1 to 85.
Steps 1 to 84 are the three tracks below; step 85 (#1100) is kernel speed work placed after them on 2026-12-11.
Four more steps, done on 2026-12-19, sit between steps 24 and 25 with `Order` values 24.5 to 24.8 (#1116, #1119, #1120 and #1123); the table above says why.
Only the lowest-numbered step that is not Done is at Resume now; every later step is Blocked until the one before it is Done.
Each step's issue says which step comes before it.

The twelve issues that were too big for one sitting are now parents.
Their work is in their sub-issues, which GitHub shows on the parent and the board shows in the `Parent issue` field.
A parent stays In progress until all its sub-issues close.

A step that turns out bigger than three days while it is being done is split the same way before work continues, and the `Order` numbers after it move down to fit.

## Where everything ends up

| Project | Today | After |
| --- | --- | --- |
| Kernel | `painted-porch/marcus`, mixed with everything below | `painted-porch/marcus`, kernel only, with a contract spec and contract tests |
| AI-citation verifier | moved in #943 (was `extensions/citation_verifier/` in the kernel repository) | `painted-porch/citation-verifier` (public) |
| Clinical review ("The Second Opinion") | moved in #944 (was `extensions/clinical_review/` in the kernel repository) | `painted-porch/hospital` (private), and its records in `painted-porch/hospital-records` (private) |
| Numerical verifier | moved in #945 (was `dev-tools/experiments/runners/numeric_*.py` plus three unmerged branches in the kernel repository; the kernel's copy deleted in #956) | `painted-porch/numeric-verifier` (private), data files never committed |
| War game ("No Hand on the Table") | `painted-porch/no-hand-on-the-table` | unchanged, pins a kernel release |
| Minecraft | `painted-porch/marcus-minecraft` | unchanged, last kernel import removed, pins a kernel release |
| Software building | tangled through the kernel's `src/`; its repository was created in #957 and receives the code step by step | `painted-porch/marcus-software` (public) |
| Website, marcus-ai.dev | moved in #947 (was the `gh-pages` branch of the kernel repository, which is kept as history) | `painted-porch/marcus-site` (public) |
| Toolkit | `painted-porch/marcus-toolkit`, on PyPI | unchanged, pins a kernel release instead of a commit |

Experiment records stay outside every repository, in `~/marcus-experiments/`.

## The three tracks, in order

### Track A: define and freeze the door

The "door" is everything an extension may rely on: the kernel's MCP tools and their reply shapes, the seed spec, the task-type declaration, and the rules for evidence, handoff and eligibility.
Today none of it is versioned, and two tool registries disagree about what the tools are.
Track A comes first because every project moved in Track B has to pin a kernel release, and there is no meaningful release until the door is written down.

| Issue | Step | Days |
| --- | --- | --- |
| [#939](https://github.com/painted-porch/marcus/issues/939) | A1: write the contract as a versioned spec | 2 to 3 |
| [#1014](https://github.com/painted-porch/marcus/issues/1014) | `create_tasks` and `get_project_status` act on the caller's project, contract 2.0.0 (inserted 2026-11-29) | 1 to 2 |
| [#1017](https://github.com/painted-porch/marcus/issues/1017) | CI runs what we think it runs: the nightly end-to-end must-pass test runs without a local config file or AI key, `develop` gets `main`'s `tests.yml`, and every unit test carries the `unit` marker (inserted 2026-11-29) | 1 to 2 |
| [#1020](https://github.com/painted-porch/marcus/issues/1020) | Unit tests start no processes: the tests that run real `git`, `bash` or a shell move to the integration suite, and a guard keeps them out (inserted 2026-11-30) | 1 to 2 |
| [#940](https://github.com/painted-porch/marcus/issues/940) | A2: a contract test suite, and CI that notices drift | 2 to 3 |
| [#1022](https://github.com/painted-porch/marcus/issues/1022) | A server seeded through `create_project` builds its lease manager, so claims are fenced and a dead agent's card is recovered (inserted 2026-12-03) | 1 to 3 |
| [#1030](https://github.com/painted-porch/marcus/issues/1030) | A timing check on the kernel's hot paths: work counts per call against a recorded baseline, so modularization cannot quietly make them slower (inserted 2026-12-03) | 1 to 2 |
| [#1023](https://github.com/painted-porch/marcus/issues/1023) | `add_project` keeps a SQLite board's name and tags, and its reply matches what it stored (inserted 2026-12-03) | 1 |
| [#1024](https://github.com/painted-porch/marcus/issues/1024) | `query_project_history` agrees with the board for `summary`, `tasks` and `agent_history`, and the conversation logs are either part of the contract or no longer read by Cato (inserted 2026-12-03) | 1 to 2 |
| [#941](https://github.com/painted-porch/marcus/issues/941) | A3: remove the kernel's built-in task-type names | 1 |
| [#942](https://github.com/painted-porch/marcus/issues/942) | A4: cut a release that passes the release checklist; every project pins releases, not commits (scope amended 2026-11-29) | 2 to 3 |

### Track B: move every project out of the kernel repository

Each move follows the five-step procedure below, so nothing that runs today breaks while it moves.

| Issue | Step | Days |
| --- | --- | --- |
| [#943](https://github.com/painted-porch/marcus/issues/943) | B1: citation verifier to `citation-verifier` | 2 to 3 |
| [#944](https://github.com/painted-porch/marcus/issues/944) | B2: clinical review to `hospital`, and give its records a remote | 2 to 3 |
| [#945](https://github.com/painted-porch/marcus/issues/945) | B3: numerical verifier to its own private repository, in seven sub-issues (B3.1 to B3.7) | 8 to 14 |
| [#946](https://github.com/painted-porch/marcus/issues/946) | B4: Minecraft and the war game pin a release; Minecraft's last kernel import goes | 1 to 2 |
| [#947](https://github.com/painted-porch/marcus/issues/947) | B5: the website to its own repository | 1 to 2 |

B1 to B4 wait for Track A's release.
B5 does not depend on Track A, but it takes its place in the single order after B4.

### Track C: extract software building

The software-building code is the original Marcus and is tangled through the kernel.
Its extraction is epic [#924](https://github.com/painted-porch/marcus/issues/924), scoped in `docs/architecture/software-extension-extraction.md`.

| Issue | Step | Days |
| --- | --- | --- |
| [#948](https://github.com/painted-porch/marcus/issues/948) | classify the 18 `src/` packages the scoping never covered | 2 to 3 |
| [#925](https://github.com/painted-porch/marcus/issues/925) | 1: move the vendor-coupled cost modules | 3 to 5 |
| [#926](https://github.com/painted-porch/marcus/issues/926) | 2: move `nlp_task_utils.py` and break the kernel's import of it | 1 plus |
| [#927](https://github.com/painted-porch/marcus/issues/927) | 3: verification as a card | 9 to 14 |
| [#928](https://github.com/painted-porch/marcus/issues/928) | 4: the verifier lands the work; the git plumbing leaves | 6 to 10 |
| [#929](https://github.com/painted-porch/marcus/issues/929) | 5: move the validation gate body | 10 to 15 |
| [#930](https://github.com/painted-porch/marcus/issues/930) | 6: move the smoke gate body | 6 to 9 |
| [#931](https://github.com/painted-porch/marcus/issues/931) | 8a: split `_create_project_inner` | not priced |
| [#932](https://github.com/painted-porch/marcus/issues/932) | 7: move the decomposer | 16.5 to 26 (7 to 11 before #948 measured the decomposer at about 24,000 lines, not 3,900, and added four sub-steps) |
| [#933](https://github.com/painted-porch/marcus/issues/933) | 8b: split `request_next_task` | not priced |
| [#934](https://github.com/painted-porch/marcus/issues/934) | 8c: split `_record_progress` | not priced |
| [#935](https://github.com/painted-porch/marcus/issues/935) | 9: assemble `painted-porch/marcus-software` | not priced |
| [#424](https://github.com/painted-porch/marcus/issues/424) | 10: split `task.py` into modules | not priced |

Every step above except #948 is split into sub-issues numbered after it, so step 3 becomes 3.1 to 3.6, and so on.
A sub-step with a letter (7.2a, 7.4a to 7.4c, 8b.3a, 8b.3b) was inserted on 2026-12-10 and runs straight after the step whose number it carries.
Two of them run out of their parent's position on purpose.
Step 9.1, creating the `painted-porch/marcus-software` repository, runs first in Track C, because steps 1, 3, 4, 5, 6 and 7 move code into it; it was done on 2026-12-11 (#957).
The move of `nlp_task_utils.py` belongs to step 7.5, not step 2, because the decomposer and four other kernel modules still import it until the decomposer leaves.

Step 3 builds on Track A's contract, because it declares task types over MCP.
Steps that change the door (3.1, 3.2, 4.4, 6.2, 7.1, 7.2, 8b.3, 8b.3a, 8b.3b, and 7.2a if a field it removes appears in a specified reply) update the contract spec, its version and the contract tests in the same pull request.

### The orderings that are hazards, not preferences

- **Track A before any Track B move.** A moved project has to pin something.
- **Inside Track C, step 4 before steps 5 and 6.** If either gate body leaves the kernel before the landing does, the kernel keeps merging work that nothing has checked.
- **Steps 5 and 6 never run concurrently.** Both rewrite the same region of `report_task_progress` in `src/marcus_mcp/tools/task.py`.
- **Verify cards stay off until a verifier runs.** Step 3.5 adds them behind an option that is off by default, and step 3.6 turns it on only when software runs launch a verifier; otherwise every card downstream of an unclaimed verify card waits forever.

## The five-step move, for every project in Track B

1. **Copy with history.** From a fresh clone, filter the project's paths into its new repository, so its commit history comes with it. Transfer its issues with `gh issue transfer`.
2. **Run from the new repository.** It imports no kernel code, only `marcus-toolkit`. It pins the Track A release. It has its own CI.
3. **Prove it matches.** Its zero-spend rehearsal, run from the new repository, gives the same result it gave inside the kernel repository. The expected result is written in its issue.
4. **Repoint every consumer.** Run scripts in `~/marcus-experiments/`, worktrees, documentation links, and the kernel's own `pytest.ini` and `pyproject.toml` entries that point at the old path.
5. **Delete from the kernel repository** in one pull request, with the three gates. Reverting that pull request restores the old location.

Until step 5 merges, the old location keeps working, so nothing anyone runs today breaks.
Two rules sit on top of the five steps.
No project moves while one of its runs is in flight.
No project moves before Track A's release exists.

## After the program

The Minecraft deliberation layer resumes once Track B is done.
It needs only the door, which Track A defines, so it does not wait for Track C.
Its decision items on the Program board are marked Blocked with that reason.

## How to change this plan

Decisions belong to Lawrence Gray.
A session that thinks the plan is wrong writes a draft item on the Program board in the shape Problem, Context, Recommendation, Why, and waits for a line that starts "DECIDED by Larry".
A decided change is then written into this document in the same pull request that acts on it, so the plan and the work never drift apart.

## Related

- [`ONBOARDING.md`](ONBOARDING.md), the starting point for a new session.
- `docs/architecture/adr/0013-kernel-and-extensions.md`, the kernel-and-extensions decision record.
- `docs/architecture/extension-contract.md` and `docs/architecture/building-an-extension.md`.
- `docs/architecture/software-extension-extraction.md`, the inventory behind Track C.
- Epics [#938](https://github.com/painted-porch/marcus/issues/938) and [#924](https://github.com/painted-porch/marcus/issues/924).
