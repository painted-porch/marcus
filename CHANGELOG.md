# Changelog

All notable changes to Marcus will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- **A card written from outside Marcus can carry `acceptance_criteria`** (#988, step 55 of the modularization program, kernel contract 3.1.0, MINOR).
  They say what the work on the card is checked against, and the agent that takes the card gets them with it.
  Until now only Marcus's own planner could write them.
- **A card written from outside Marcus can say where it comes from, and can start out done** (#989, step 56 of the modularization program, kernel contract 3.2.0, MINOR).
  `source_type` and `source_context` are the caller's own record and stay on the card as given.
  `status: done` is for a card that holds something to read and asks for no work.
  It is refused for a card type that closes on evidence or on a person's word, and for a card that depends on unfinished work, so starting done is no way around either.
- **`log_artifact` can say who made an artifact, and how to use it** (#992, kernel contract 4.3.0, MINOR).
  With `agent_id` the artifact is filed under that agent's project and name.
  Until now it went to whichever project was open on the server, with the author `unknown`.
  `guidance` reaches the agents of dependent cards with the artifact.
- **One server serves the agents of all its projects at once** (#1227, step 64.4 of the modularization program, kernel contract 5.1.0, MINOR).
  Until now it offered work only from the project that was opened last.
  The agents of every other project were told that there is no work, and no log said why: with two projects of five cards, one finished five and the other none.
  Each project now has its own board, cards and summary on the server, a restart included.
  Making, opening or finishing one project changes nothing for the agents of the others.
- **Two runs on one server no longer share their agents** (#1227, kernel contract 5.3.0, MINOR).
  Every config calls its first agent `agent_unicorn_1`, and the second run's took the place of the first's without a word.
  The launcher now puts the project into its agents' ids, such as `agent_unicorn_1-3f2a9c1b`, and with them into the names of their folders and branches.
  `register_agent` refuses an id that is at work in another project, with `agent_id_in_use`; it is free again when that project is over.
- **`ping` states the version of the kernel contract** the server implements, as `contract_version` (#992, kernel contract 5.0.0).
  A program can stop before it does anything on a server that is too old for it.

### Removed

- **Marcus turns no description into cards any more: the planner is a program of its own** (#992, step 63 of the modularization program, kernel contract 5.0.0, MAJOR).
  It is in [marcus-software](https://github.com/painted-porch/marcus-software), talks to Marcus as any client does, and makes the same cards.
  `create_project` and `create_tasks` take the cards in `options.tasks`.
  A description without them is refused with `error_code: "cards_required"`, and the reply holds the command to run: `python -m marcus_software.planner --url ... --name ... --project-root ... "Build a to-do app"`.
  **`/marcus` and `run_experiment.py` run the planner for you**; update marcus-software before the next run.
  A board made from a list of cards is not affected, and neither is any extension.
- The tool `add_feature`. Add work to a project with the planner's `--add-to <project id>` (#992).
- The options `complexity`, `deployment`, `team_size`, `tech_stack` and `deadline` of `create_project` do nothing in Marcus and are no longer checked (#992).
  The planner reads the first two.
- What Marcus recorded of a described project: its field, its kind, its technologies and how well its cards cover the description (#992).
  The columns of the cost ledger stay and are empty; the planner's reply has these under `planned`.
  The telemetry events `planning_intent_fidelity` and `structured_llm_retry` are gone, and `project_created` is shorter.
- **Subtasks** (#990, step 58 of the modularization program, kernel contract 4.1.0).
  The planner used to split a card it took for large into pieces that agents worked on one by one.
  They date from May 2025, when a card was often too big for one agent; one agent now does most cards alone.
  A piece also closed with no evidence and no check, which a card may not do.
  A large card now stays whole, and planning makes fewer model calls.
  Only a project without `verification_cards`, at `standard` or `enterprise` complexity, had any, so a project started with the launcher is no different.
  **Finish a project that has subtasks before you upgrade.** After it, a card with pieces left to do is offered whole if nobody had started on it; one already in progress is offered to nobody, and the project waits, until it is put back with `unassign_task(task_id=..., agent_id=...)`.
  Name any registered agent there, since no agent holds the card.
  `data/marcus_state/subtasks.json` is neither read nor written any more, so Cato still draws old projects from it.
- `MARCUS_ENABLE_SUBTASKS` and the setting `features.enable_subtasks`, which did nothing else (#990).
- The settings `hybrid_inference`, which tuned the guessing of dependencies (#992).
  A configuration file that still has them is read as before, and they do nothing.
- The optional extra `embeddings`, with `sentence-transformers` and `torch`, which only linked subtasks (#990).
  The server no longer loads that model at its first request.

### Changed

- **A described project's designs and first files are written before its cards** (#991, step 59 of the modularization program, kernel contract 4.2.0, MINOR).
  They were written in the background after `create_project` had replied, and the planner then edited cards that were on the board.
  Every card is now complete when it appears, and none is edited.
  `create_project` therefore replies later, by the time a model takes for the designs and files, and a client with a short timeout needs a longer one.
  A design that cannot be written refuses the call and writes no card; until now the project was made and its cards waited for ever.
  If the board refuses one card, `create_project` fails, where it used to go on without that card.
  Marcus's own finished design cards have the type `design-record` and no assignee.
- The dependents an agent is told of in a described project are those the cards declare, as in a project of ready-made cards (#991).
  More were guessed from the cards' names.
- **A card that names no type is a plain card, `task`, and no longer an `implement` card** (#1057, step 57 of the modularization program, kernel contract 4.0.0, MAJOR).
  `implement` is a word of software building, and the kernel put it on every extension's cards.
  Only a project that declares `implement` itself and seeds cards without a type has to act: name the type on the card, or it closes without evidence.
  Projects made from a description, and projects with `verification_cards`, get the same types as before, except that the About card is a plain card.
  Cards already on a board keep theirs.
- The kernel's record of a card no longer has the fields `responsibility` and `validation_spec` (#1057).
  The first always travelled in the card's `source_context`; nothing ever wrote the second.
- The planner no longer borrows private functions from the kernel's context tool (#983, step 50 of the modularization program).
  Writing a project's objective to the board is kernel work, and is now `record_project_objective` in `src/marcus_mcp/tools/context.py`.
  Nothing behaves differently.
- The planner no longer replaces the server's board; the kernel does, in `src/marcus_mcp/project_board.py` (#984, step 51 of the modularization program).
  A lock around the opening of the board is gone with it: since #610 one project is made at a time, and it protected nothing any more.

- The planner no longer registers a new project or makes it the active one; the kernel does, in `src/marcus_mcp/project_registration.py` (#985, step 52 of the modularization program).
- The planner no longer writes to the server's event log; the kernel does, in `src/marcus_mcp/project_creation_log.py` (#986, step 53 of the modularization program).
  The events, their fields and their order are the same.
- The planner is given no server state any more (#987, step 54 of the modularization program).
  It gets a recorder with two methods, one to publish an event and one to record the finished design, `PlanRecorder` in `src/integrations/plan_recorder.py`.
  The kernel's is `ServerPlanRecorder` in `src/marcus_mcp/plan_recorder.py`.
  Nothing behaves differently.
- **Putting cards on a board no longer runs through the planner's code** (#1058, step 60 of the modularization program).
  The planner answers with a list of cards, and the kernel writes it as it writes a caller's own list, in `src/integrations/card_writer.py` and `src/integrations/board_project.py`.
  `create_project` with `options.tasks` and `create_tasks` with `options.tasks` reply as before, and work on a server from which the planner is missing.
- The reply of `create_tasks` no longer has `dependencies_dropped` (#1058).
  It named what was lost when a card could not be written; since 0.4 such a call is refused as a whole, so the field was never there.
- Nothing in the kernel needs the planner any more, except to plan from a description (#992, step 63 of the modularization program).
  The reply of `create_project` no longer has `task_breakdown`, a count of cards by the kind of software work their names suggest.

### Fixed

- A comment on a card whose id contains `_sub_` goes to that card (#990).
  It went to the card named by what stands before `_sub_`, or was lost.
- The description of `create_project` named three priorities for a card and left out `urgent`, which the board has always taken (#988).
- **A project that cannot be registered is no longer reported as created** (#985, kernel contract 3.0.3, PATCH).
  When the registry could not be written, for example because the disk was full, `create_project` replied with success and the id of whichever project was active.
  The launcher would have sent the new project's agents to that one, and the new project's objective was written on its board.
  The call is refused now with `project_not_registered`, and says what to put right.
  When only the last write fails, the one that says which project is active, the project before stays active and the new one is taken out of the registry again.
- **A new project that fails no longer stops the work on the running one** (#984).
  The server took up the new project's board before the project existed, and kept it when nothing came of the project.
  When the planning failed, for example because the model could not be reached, the running project's agents were told that there was no work, although cards were waiting.
  When a card's id was already taken, `get_all_board_tasks` listed the cards of every project.
  Both lasted until something else, such as `get_project_status`, reset the board.
  Now the active project's board is served again, and a board that cannot be opened is never served at all.
- **Work added by describing it joins the project it is for** (#1164).
  `create_tasks` with a description made a new project, put the cards there, and pointed the server at it, so the first project's cards disappeared and its agents were told there was no work.
  The cards now go on the named project's board, with its checks, and the reply lists them in `tasks`.
  Their designs go in that project's folder, and no starting files are written there.
- **An agent is told only of the cards that really depend on its own** (#992).
  The kernel guessed more from names and labels, and Marcus's own check cards kept the guessing on, so on a project with `verification_cards` an agent heard of cards that had nothing to do with its work.
  In a trial of three cards that did not depend on each other, it was told of five where one was right.
- **A described project no longer fails when the model names what its users can do** (#992).
  Since #991, unreleased, `create_project` answered "Object of type UserOutcome is not JSON serializable" and made nothing.
  Every card carried a copy of the whole analysis, about 11,000 characters that nothing reads; it no longer does.
- **What an agent records is filed under the project it is about** (#1169, kernel contract 5.2.0, MINOR).
  A document that named no author went to whichever project was open, by "unknown".
  It now goes to its card's project, under the name of the agent that has the card.
  A decision from an agent that never registered was kept in the open project's records while the reply said all was well; it is refused now.
- **The tools that describe a project say which one, and take its name** (#1227).
  `diagnose_project`, `capture_stall_snapshot`, `check_assignment_health`, `check_board_health`, `get_optimal_agent_count`, `get_desired_agent_count` and `get_all_board_tasks` take a `project_id` and reply with `project`.
  They described the project that was opened last and did not say so.
  `check_assignment_health` no longer reports the claims of other projects as faults, and `get_optimal_agent_count` no longer answers "no tasks" after a restart.
- `check_board_health` failed on every call, and a stall snapshot advised to take a card from the agent that was working on it (half of #1178).
- Starting or ending a run no longer ends another run whose name begins the same (#1227).
  tmux takes the beginning of a name for the name, so a run called `todo` ended the windows of `todo-2` when there was no older `todo`.
- **A silent agent's card comes back when another project is open** (#1174, kernel contract 5.0.1, PATCH).
  When the card's project had a board file of its own, Marcus wrote "to do" on the open project's board instead.
  The card stayed with the silent agent for good, and the log said that it had been recovered.
  If the board cannot be written, Marcus now keeps the claim and tries again a minute later.
- In the history, a design card that starts done keeps its type and its real dependencies, and a card that `add_feature` adds names its project, as other cards do (#1058).
- **A card keeps its own project after `switch_project`** (#992).
  The switch opens another project and leaves the cards of the one before in memory.
  An agent's report, its evidence or its artifact for such a card was then handled as if it belonged to the newly opened project.

## [0.5.1] - 2026-12-30

A card closes only with its evidence, and a finished product is started by somebody other than its builder.
It implements **kernel contract 3.0.2** (`docs/architecture/kernel-contract.md`).

**Everybody on 0.5.0 or earlier should move to it**: there, a report of "in progress, 100 percent" closed a card without the evidence it needs, and the cards behind it were handed out (#1210).

For software, Marcus no longer runs any of a project's code after it has written the first files.
The verifier from [marcus-software](https://github.com/painted-porch/marcus-software) starts the finished product with the command its builder reports, and a run ends by saying whether it was a success.

**Upgrading**

| If you | Then |
| --- | --- |
| use the launcher (`/marcus`, `run_experiment.py`, Posidonius) | update [marcus-software](https://github.com/painted-porch/marcus-software) to its #22 or later: an older verifier passes the last card without starting the product. The launcher now exits 1 when a run has failed or its result cannot be read |
| have your own worker prompt for software | take out what it says about `smoke_gate_unavailable`; the last card's own text tells the builder to report `start_command` in its evidence |
| write `integration` cards yourself with `verification_cards` on | the evidence of such a card must carry `start_command`; null is an answer when there is nothing to start |
| run any other extension | change the pin. If yours looks for `blocked` cards whose evidence never came, look for `declined` |

Contract versions since 0.5.0, and who had to change:

| Contract | Kind | Change | Consumers that had to change |
| --- | --- | --- | --- |
| 2.22.0 | MINOR | The third completion without its evidence declines the card, for good, and only the card's holder can bring that about (#978). | none |
| 2.23.0 | MINOR | A new tool, `request_task_park`: an agent keeps its card while a person puts right what stops the work (#979). | none; marcus-software's verifier uses it |
| 3.0.0 | MAJOR | `report_task_progress` no longer takes `start_command`, `readiness_probe` and `verifications` (#981). | none: no extension sent them, and a caller that still does is not refused |
| 3.0.1 | PATCH | Only a `completed` report closes a card; a status that is none of the three is refused (#1210). | none |
| 3.0.2 | PATCH | A held card is found in its own project, also when another project is open or the server has just restarted; a completion whose card cannot be read is refused; the reason and the count of redos stay with the card (#1216). | none |

### Added

- **An agent can keep its card while a person puts something right** (#979, step 46 of the modularization program, kernel contract 2.23.0, MINOR).
  Some work cannot go on through nobody's fault, for example a check whose program is not installed.
  The agent now calls `request_task_park` with the reason and what a person has to do.
  It keeps the card, the wait is not taken from its time, and the reply says when to try again.
  Handing the card on with `report_blocker` would only have sent the next agent into the same wall, and used up the card's attempts.
  Until now only Marcus's own product check could do this, and it told nobody but its server log; a comment on the card says it now, once for each reason.

- **A run says what it came to: success, failed or unknown** (#982, step 49 of the modularization program).
  The launcher used to end with a count of finished cards and exit 0 whatever had happened.
  It now judges the run by the board and by the verifier's verdicts, and exits 0 only when every card is done and checked.
  It names work that was sent back, by whom and why, whether the verifier or another builder asked for it, says whether anybody except its builder started the finished product, and lists code that nobody reviewed.
  The same is kept in `result.json` in the experiment's folder.

### Changed

- **Marcus no longer checks the finished product; the verifier starts it** (#981, step 48 of the modularization program, kernel contract 3.0.0, MAJOR).
  Marcus had a check of its own on the card that puts a product together, the smoke gate.
  It ran commands the builder sent, on `main`, where that card's work was not yet, and judged the builder's own account of what the product did.
  In the recorded real runs it refused work three times and never for a fault in the product.
  It is deleted, about 2,700 lines with what only it used, and with it goes the last place where Marcus itself ran any of a project's code after setting the project up.
  The builder of that card is now asked for `start_command` in its evidence, and told how the command is used; marcus-software's verifier starts the product with it, from its #22, in a clean checkout of the builder's commit.
  The old instructions said that `start_command` was an argument of `report_task_progress`, that Marcus ran it and that a report without it was refused; none of that was true any more.
  `start_command`, `readiness_probe` and `verifications` are no longer arguments of `report_task_progress`.
  No extension sent them; a caller that still does is not refused, and the argument is dropped.
  **Upgrading:** for software, install marcus-software from its #22 or later. An older verifier passes the card without starting the product.

- **A card whose evidence never comes is declined, and that is final** (#978, step 45 of the modularization program, kernel contract 2.22.0, MINOR).
  A card of a declared type closes only with the evidence its type asks for, and the third report without it ends the card.
  It used to end as `blocked`, on the board alone: the agent was told that the card was over, and could still close it with its next report, which released the cards waiting for it.
  Now it ends as `declined`, the status for work that cannot be verified, through the same code as `request_task_decline`, and a comment on the card says that Marcus did it and what was missing.

### Fixed

- **An agent's card is found when another project is open, and after a restart** (#1216, kernel contract 3.0.2, PATCH).
  Marcus looked for a card among the cards of the project it has open.
  When somebody created a second project while an agent was working, the agent's card was not found there.
  Its completion was accepted without the evidence it needs, and the cards behind it never got that evidence.
  The agent could not park its card, decline it, read what it says, or send back the work it checks.
  After a restart, and before anybody had asked for work, those four calls failed with a single project too.
  These tools now work on the card's own project, and a completion whose card cannot be read is refused.
  A server still offers new work only from its open project: run one project per server.
  Found by Codex's review of the first 0.5.1 candidate.

- **Work that was sent back keeps its reason and its count** (#1216, kernel contract 3.0.2, PATCH).
  When a check fails, the card goes back with what is wrong, at most three times.
  Both were kept in the server's memory alone.
  After a restart, or when the builder gave the card up or fell silent, the next builder was not told what was wrong, and the count started over, so a card could be sent back without end.
  The SQLite board keeps them now, in a column it has had all along.

- **A card is closed only by a report that says it is completed** (#1210, kernel contract 3.0.1, PATCH).
  A report of `in_progress` with a progress of 100 closed the card as well, on every kind of board, since March 2026.
  A card that needs evidence was then done without it, the cards that wait for it were handed out, and the agent's real report was refused as already complete.
  So did a report with a status that does not exist, such as `done`, which no check looked at; it is refused now with `invalid_status`.
  A real run on 2026-12-29 lost good work to it for one round; no earlier recorded run had such a report.

- **The end of a run no longer says things that are not so** (#982).
  A card whose check was given up was listed as "never claimed by an agent"; `get_project_status` now gives the reason it was declined.
  The launcher asked for the status without naming its project, so it could describe another run's.
  Every good run ended with a warning that the verifier had stopped, when it had gone home with everybody else.

- **An agent that has lost its card can no longer end it for everyone** (#978).
  When an agent's claim had ended and its card was on offer again, three reports from it without evidence still blocked the card, and nobody else was offered it.
  Only the reports of the agent that holds the card count now.

## [0.5.0] - 2026-12-27

Software's checking leaves the kernel.
It implements **kernel contract 2.21.0** (`docs/architecture/kernel-contract.md`).
Until now Marcus itself merged a builder's code, looked in git for its commits, ran its tests and reviewed it.
All of that now belongs to an agent of its own, the verifier from [marcus-software](https://github.com/painted-porch/marcus-software), which works cards like everybody else: a check card follows each builder's card, and work reaches `main` only after it has passed.
When a card is taken or closed, the kernel no longer runs git or asks a model about code; it still writes and commits a new software project's first files.

Also in it: a card's priority decides what is offered first, a card type can say which agents may take it, and builders get their instructions whole.

**Upgrading**

| If you | Then |
| --- | --- |
| use the launcher (`/marcus`, `run_experiment.py`, Posidonius) | install [marcus-software](https://github.com/painted-porch/marcus-software) from its #18 or later; the launcher does not start without it. Reviews use your Claude subscription; `verification.review: false` in `config.yaml` turns them off |
| start agents on software yourself | nothing merges, checks or reviews their code any more, unless you turn `verification_cards` on and run the verifier; see "Without the launcher" in `docs/source/software-building/checking-and-merging.md` |
| have your own worker prompt for software | add the section "ANOTHER AGENT'S WORK" of `prompts/Agent_prompt.md` to it |
| run any other extension | change the pin; nothing else |

Contract versions since 0.4.3, and who had to change:

| Contract | Kind | Change | Consumers that had to change |
| --- | --- | --- | --- |
| 2.7.0 | MINOR | A card type may declare `offered_to_roles` and `required_skills` (#1115). | none |
| 2.8.0, 2.16.0 | MINOR | The closing card's baseline commit was added to the handoff (#962) and taken out again (#971); no release had it. | none |
| 2.9.0 | MINOR | `request_task_redo` also sends back the cards that check the redone one, named in `verifiers_reset` (#963). | none; a verifier takes its card again through `request_next_task` |
| 2.10.0 to 2.12.0 | MINOR | `create_project` takes `verification_cards`, on described and on seeded boards (#966, #967, #1150). | none |
| 2.12.1 | PATCH | Only an agent that was given a card may finish it late, and nobody finishes the check of its own work (#1156). | none |
| 2.13.0 | MINOR | The kernel merges nothing when a card closes (#969). | the software launcher and marcus-software |
| 2.14.0 | MINOR | A completion is not refused for having no commits (#970). | marcus-software |
| 2.15.0 | MINOR | The most urgent card is offered first, counting what waits for it (#1163). | none; a board that mixes priorities may be worked in another order |
| 2.17.0 | MINOR | No git branch or command in what an agent is told; `recovery_info` carries `previous_evidence` (#972). | the software worker prompt |
| 2.18.0 | MINOR | The reply that hands out a check carries nothing its author said (#1162). | none; a checker that read those fields gets them empty |
| 2.19.0 | MINOR | Each `verify` card says what the card it checks asks for, as `checked_card` (#975). | marcus-software |
| 2.20.0 | MINOR | The kernel reviews no code when a card closes; `create_project` may reply with `warnings` (#976). | marcus-software |
| 2.21.0 | MINOR | Cards added with `create_tasks` get the checks the project's other cards have (#1202). | none |

### Added

- **A card type can say which agents may take it** (#1115, kernel contract 2.7.0, MINOR).
  An agent registers with a `role` and `skills`, and until now the kernel recorded both and enforced neither: if no matching card was waiting, an agent was offered any other card, so a project could not keep heavy work for its strong-model agents or migrations for agents that know SQL.
  A project's task-type declaration (`options.task_type_registrations`, contract section 5) may now name, per card type, `offered_to_roles` (the agent's registered role must be one of them) and `required_skills` (the agent's registered skills must include all of them).
  The kernel applies them when it offers a card (`is_eligible` in `src/marcus_mcp/coordinator/eligibility.py`), comparing names after trimming and ignoring case, using the card's own project's declaration and the agent's registration as it stands when it asks.
  A refused agent hears the ordinary "no task" reply, and the refusal is recorded with the other eligibility refusals.
  The rule holds for approval cards too, among the humans they are offered to.
  The card search sets deployment and release cards aside while other work can be offered; when this agent may take none of that other work, the cards set aside are now offered to it, where before it heard "no task".
  A card nobody registered may take waits, and the project is not reported finished while it does.
  A declaration that gives either key as a single string, an empty list, or a blank name is refused before anything is written.
  A card type that names neither key is offered to any agent, exactly as before, so no existing project changes.

- **Sending work back also sends back the cards that check it** (#963, step 30 of the modularization program, kernel contract 2.9.0, MINOR).
  When a verifier rejected work with `request_task_redo`, only the work went back to the board; the verifier's own card stayed claimed, and closing it, with any verdict, released the cards that wait on it while the work was being redone, because a dependency is satisfied by status, not verdict.
  Now every card that depends on the redone card and whose declared type verifies its type (`verifies_task_type`) goes back to the board too, whatever its status, with a comment saying why, and the reply lists them as `verifiers_reset`.
  Whoever holds one has that claim released, and every earlier claim on each is void: only an agent that holds the card, or has claimed it since, may complete it (anyone else is refused with `status: "sent_back_for_recheck"`), which closes the late-completion route (#667) by which a verdict on the replaced work was still accepted, from the agent that held the card, closed it, reported it blocked or let its lease lapse.
  A completion already in progress when the redo arrives lands wholly before the reset, and is then sent back, or is refused.
  The reset and the redone card's own change are all or nothing on the board: if the board refuses one, the redo is refused as retryable (`error: "board_write_failed"`) before anything changes. A claim of a verifier waits for a redo in progress and then rechecks the board. The next verifier of a reset card starts with a fresh allowance of evidence rejections.
  The voided claims are kept in a new store, `task_claims.json`, beside the other task-keyed stores, so they survive a restart.
  A project that declares no verifier type is unchanged, so software building's integration agent keeps its card after a redo.
  **For an extension's verifier:** after sending work back, take the card again through `request_next_task` once the work is redone, rather than closing it.
- **The software decomposer can write a verify card after every builder's card** (#966, step 33 of the modularization program, kernel contract 2.10.0, MINOR).
  Verification becomes a card: a builder closes an `implement` card on its own evidence, and a `verify` card that depends on it, taken by a verifier agent and never by the builder, carries the verdict.
  The new `create_project` option `verification_cards`, off by default, turns this on for boards the decomposer writes: an object with `commands` (shell commands every verify card runs) and optionally `product_commands` and `builder_roles`.
  The project then declares `implement`, `verify`, `integration` and `verify-product` (`src/integrations/verification_cards.py`), each verify card carries `verification_commands` and the card it checks, every card that depended on a builder's card also depends on its check, and each builder's card says what evidence its close must carry.
  It is off by default because a board of verify cards with no verifier running would wait forever; software runs turn it on when they launch a verifier (#967).
  With the option off, nothing changes.
- **Software runs can launch a verifier and turn verification cards on** (#967, step 34 of the modularization program).
  A run's `config.yaml` may carry a `verification` block: `commands` (what every verify card runs), optionally `product_commands` (what every verify-product card runs) and `python` (an interpreter with painted-porch/marcus-software installed).
  The launcher (`dev-tools/experiments/runners/session_launcher.py`, `runners/verification.py`) then sends `create_project` the `verification_cards` option with `builder_roles` set to the sessions' roles, and starts one verifier (`python -m marcus_software.verifier`) in its own window beside the sessions, logging to `logs/verifier.log`; it is waited on like a session, never restarted, and the launcher says once if it stops while sessions are still working.
  Preflight refuses an interpreter that cannot import the verifier, and the run refuses a builder session with the role `verifier` before anything is made.
  The commands come from the run's config, never from a builder or a model.
  The `/marcus` skill writes the block from `--verify`, `--verify-product` and `--verifier-python`.
- **The launcher runs the check commands once before any builder starts** (#1149, step 34.1 of the modularization program).
  After the scaffold is committed, every command in the `verification` block runs once in a fresh checkout of `main` (`check_commands` in `dev-tools/experiments/runners/verification.py`), with no provider key in its environment.
  If one fails, including a test runner that finds no tests, the run stops before the verifier or any session starts, naming the command, its exit code and the end of its output.
  The paid step 34 run ran pytest on a Node project, counted "no tests collected" as a pass, and spent 2 h 20 m checking nothing; this stops such a run within minutes of `create_project`.
- **Verification cards on a seeded board** (#1150, step 34.2 of the modularization program, kernel contract 2.12.0, MINOR).
  `create_project` no longer refuses `options.verification_cards` with `options.tasks`: the seeded cards get their checks exactly as the decomposer's do (`add_verification_cards` in `src/integrations/verification_cards.py`).
  A seeded card whose spec names its `task_type` keeps it: `implement` and `integration` cards get a `verify` or `verify-product` card, `design` and `documentation` cards their evidence, and any other type is the caller's and is left alone; a card that names no type is typed from its labels, as the decomposer's are.
  So `run_experiment.py --seed` with a `verification` block is a run of verification with no model call and no spend, where before the only end-to-end run was a paid decomposer run.
- **A free end-to-end verification run in which a check must fail** (#1151, step 34.3 of the modularization program).
  A new harness, `scripted`, plays each builder chore from a plan with no model (`dev-tools/experiments/runners/scripted_builder.py`), so the real launcher can work a seeded board for nothing.
  `dev-tools/experiments/rehearsals/verification/run.py` uses it with the real verifier: one card's first attempt is broken on purpose, and the run passes only if its check rejects it, the card comes back, and the second attempt passes.
  With `--checks-always-pass` the same run must fail.

- **The documentation site has a section for people building extensions.**
  docs.marcus-ai.dev described Marcus only as a way to build software, and no published page named the kernel contract or `marcus-toolkit`.
  The home page now offers "Build with Marcus", "Work on Marcus" and a gallery.
  The first holds a free first board, the rules, a complete small extension, four design patterns, the toolkit by job, and the kernel and extension contracts, published from `docs/architecture/`.
  The tutorials' code lives in `docs/source/build-with-marcus/examples/`, and a new CI job runs it against the commit and fails on any warning in these pages or any broken link on the site (`scripts/check_docs.py`).
  Every broken internal link and menu entry on the older pages is repaired, and file names such as `server.py` no longer turn into links to unrelated websites.
  `docs/architecture/building-an-extension.md` no longer says that custom card types are not enforced; they have been since contract 2.2.0.

- **The documentation site explains how Marcus itself is built.**
  "Work on Marcus" held only a list of older pages.
  It now opens with four new ones: a map of the repository, the life of one card traced through the functions that handle it, why the rules exist, and how to change Marcus without breaking the programs that depend on it.
  A unit test fails when one of these pages names a file, or the walk-through a function, that no longer exists (`tests/unit/scripts/test_docs_name_real_code.py`).

- **The documentation describes only what the code does.**
  About 100 older pages covered systems that were never built, had been deleted, or had changed since; they are removed, and the parts that exist are described in short pages written from the code.
  "The kernel, part by part" has nine pages for contributors, and software building has three.
  The quickstart was rewritten and its install and start steps were run in a clean environment; it told readers to use `--port`, which has no effect, and an example file that does not exist.
  `.env.example` held settings from an unrelated game and now names the model key.
  The code reference is generated on every build; the committed lists were missing 86 of 180 modules.
  The unit test that checks named files and functions now covers all of these pages.

### Changed

- **Under `verification_cards`, design and documentation cards are declared and closed with evidence** (#967, kernel contract 2.11.0, MINOR).
  The option left the decomposer's `design` and `documentation` cards undeclared, so they were open to every role, and a verifier takes any card it is offered and cannot hand one back: in the launcher's zero-spend live check it took a documentation card, left it, and stopped, so the cards after it waited for the claim to lapse.
  Both types are now declared (`src/integrations/verification_cards.py`): each close carries `files_changed`, `branch` and `commit`, which the card's description names; neither is split into subtasks; and with `builder_roles` named both are offered to those roles alone.
  The option was in no release before this, so no released caller changes.

- **Marcus no longer merges code: work reaches `main` only after it has passed its check** (#969, step 36 of the modularization program, kernel contract 2.13.0, MINOR).
  Until now the kernel merged a builder's branch into `main` the moment its card closed, before its check had run, so broken work was on `main` first and rejected second.
  Closing a card now changes no branch; the verifier from painted-porch/marcus-software puts a card's work on `main` once it passes, and sends it back when it fails or conflicts.
  For that every card a builder works on needs a check, so `verification_cards` also writes a `verify-documentation` card after every documentation card and a `verify-design` card after every design card an agent works on, both with nothing to run, and `commands` may be an empty list.
  **Every launched run (`/marcus`, `run_experiment.py`, Posidonius) now needs marcus-software installed**: `pip install git+https://github.com/painted-porch/marcus-software`, at its #18 or later.
  The launcher always turns `verification_cards` on and starts one verifier, and refuses to start without it; a run with no check command says at the start that nothing tests the work.
  **If you run your own agents in Attach mode on branches named `marcus/<agent_id>`**, Marcus used to merge those into `main` and no longer does: bring them together yourself, or run a verifier.
  When two sessions finish one card, the card that asks an agent to choose between them now waits for the accepted work's check and is offered only to builders; choosing other work sends the task back with `request_task_redo`, so it is checked too.
  A session now starts each new card on exactly what `main` holds, with its earlier commits kept in its branch's history: rejected work no longer reaches `main`, so it stayed on the branch that made it, and once another session's fix landed that branch conflicted with `main` on every later card (found by the free rehearsal).
  The free verification rehearsal checks `main` itself, and `--no-commands` runs it with no check command.
  Removed with the merge: the `merge_conflict` answer to a completion, the blocked card it left, and the sweep that retried such cards when an agent asked for work.

- **Marcus accepts a completion without looking at git; the check after the card rejects one with nothing committed** (#970, step 37 of the modularization program, kernel contract 2.14.0, MINOR).
  Until now the kernel counted the commits on `marcus/<agent_id>` when a card closed and refused the completion with `status: "no_commits"` when there were none.
  That knowledge belongs to software building, so the verifier in painted-porch/marcus-software (from its #11) now does it, and sends the card back with the reason.
  It is as strict as the kernel was: taking in `main` is not work.
  A builder that forgot to commit used to be told while it still had its files; now its completion is accepted, so the launcher's session script keeps what was left uncommitted, as a commit under `refs/marcus/leftover/<agent_id>/`, before it starts the next card, and the reason the card comes back names that place.
  It also keeps them when a session is killed, and never clears files it could not save.
  **If you run agents without a verifier**, nothing tells an agent that it committed nothing.
  In the free verification rehearsal one builder now forgets to commit, and must be sent back.

- **Marcus no longer runs git when an agent takes a card; the verifier finds where a card's work starts** (#971, step 38 of the modularization program, kernel contract 2.16.0, MINOR).
  Until now the kernel noted the commit an agent's branch was on when it claimed a card.
  The launcher's session script now names that commit itself, `refs/marcus/start/<branch>/<chore>`, and the verifier in painted-porch/marcus-software (from its #12) reads it from git.
  The builder is not asked, because where its work starts decides which work counts as its own.
  An agent that takes over a card, or redoes one, is told to take what the earlier attempt changed since it last held `main` (`git diff main...<commit>`).
  Taking a card is faster by two git calls.
  `task_baselines.json` in the data directory is no longer read or written.

- **Marcus no longer names a git branch or a git command to an agent; a builder's own instructions say how to find another agent's work** (#972, step 39 of the modularization program, kernel contract 2.17.0, MINOR).
  Until now a card that was recovered, sent back or finished twice came with git commands naming the branch `marcus/<agent_id>`, whatever kind of work the project did.
  Marcus now says who worked on the card before and quotes what that agent reported.
  The software worker prompt (`prompts/Agent_prompt.md`) has a new section, "ANOTHER AGENT'S WORK", with the commands.
  **If you write your own worker prompt for software building**, add that section to it.
  `recovery_info` carries `previous_evidence` instead of `previous_agent_branch` and `previous_worktree_path`.
  An agent resolving a merge conflict no longer gets extra time by itself: it keeps its card by reporting progress, as the prompt now says.
  The merge code that nothing has called since #969, about 1,000 lines, is deleted.

- **In a launched run the verifier reviews the code too, through Claude Code** (#975, step 42 of the modularization program, kernel contract 2.19.0, MINOR).
  Once a card's check commands have passed, the verifier from painted-porch/marcus-software (from its #15) runs the tests that belong to the card and asks a model whether the code does what the card asks for.
  A failing test sends the card back.
  A fault that only the model finds sends it back when the card has no test, and otherwise goes into the check's evidence.
  For this every `verify` card now says what its card asks for (`checked_card`).
  **This uses the Claude subscription of whoever runs Marcus**: a long list of criteria takes a minute or two and was worth about 20 cents at list price in our test.
  `verification.review: false` in `config.yaml` turns it off, and `verification.review_model` chooses the model.
  Without the `claude` program there is no review, and the launcher says so.
  **Update marcus-software before the next launched run**; the launcher stops and says how when it is too old.
  The free verification rehearsal covers the review, with a stand-in for the model.

- **Marcus itself no longer reviews a builder's code** (#976, step 43 of the modularization program, kernel contract 2.20.0, MINOR).
  It used to run the card's tests and ask a model about the code before it accepted a finished card.
  Now it accepts the card, and the check card that follows finds out (the entry above).
  **Without a verifier nobody reviews the code**: if you start agents yourself, without the launcher, turn `verification_cards` on and run marcus-software's verifier, or a card closes on its agent's word.
  Marcus now says when there is none: the reply to `create_project` carries `warnings` when the project has code and no check cards, and the server log says `NO VERIFIER` when a card is finished whose check no registered agent may take.
  "Without the launcher" in `docs/source/software-building/checking-and-merging.md` shows how to start a verifier.
  A card closes without waiting for a model, and Marcus spends nothing on it.
  The replies `validation_failed`, `validation_escalated` and `validation_unavailable` are gone; how often a card can be sent back is now only the limit of `request_task_redo`, three times.

- **The old review of a builder's code is deleted** (#977, step 44 of the modularization program).
  `src/ai/validation/` was called by nothing since the change above; about 3,300 lines of code and 4,800 of tests go, with two error types only it raised, `ProjectRootNotFoundError` and `TaskValidationError`, and the telemetry event `validator_retry`.
  The review lives on in painted-porch/marcus-software, with its tests.
  Nothing behaves differently.

### Fixed

- **A session that waited for a card starts its next card on current code** (#1151).
  After a chore that found no card, the session script said "resuming the held task" and did not pull `main`, so the next card began on whatever `main` was when the session last closed one.
  A card sent back and retaken that way conflicted with its own earlier version on `main` and stayed blocked; the verification rehearsal's first run stopped there.
  The script now pulls `main` after a wait, leaving uncommitted files alone.

- **Nobody finishes the check of its own work, or a card it was never given** (#1156, kernel contract 2.12.1, PATCH).
  Marcus never offered an agent the card that checks its own work, but it accepted the same agent reporting that card finished by its id, so work could be recorded as checked when nobody else had looked.
  The rule that saves the work of an agent whose claim lapsed (#667) never asked whether the agent had held the card, so any agent with no card of its own could finish any card nobody held, even before the cards it depends on were done.
  Marcus now remembers which agents were given each card, in `task_claims.json`, and accepts a late completion only from one of them; the record outlives the lease and a restart, so a slow checker still finishes its check.
  The self-check rule is applied again when a card is finished, by the same function that applies it to the offer.
  A card finished late now names the agent that finished it.
  Before, it named nobody, so Marcus forgot whose work it was and could offer the author its own check.
  Voids recorded by an earlier development version in `voided_claims.json` are read and kept.
  Giving a card out and finishing one each make fewer trips off the event loop than before, because each assignment file is now written in one job instead of three.
  A search of 2,791 past boards found no run in which an agent had checked its own work against the rule.

- **A card's priority decides what is offered first** (#1163, kernel contract 2.15.0, MINOR).
  Marcus added up a score in which one card waiting for another counted for more than the whole range of priority, so a low card could be offered before an urgent one.
  Now the most urgent card goes first.
  A card counts as being as urgent as the most urgent unfinished card that waits for it, so an urgent card is never stuck behind less urgent ones because of a low card it needs.
  Ties go to the card more cards wait for, then to the oldest.
  The rule is one function, `first_to_offer` in `src/core/offer_order.py`, for every board; it replaces two rankings that disagreed, the second of which took over when the first failed.
  Only declared dependencies count: on a board that declared none, Marcus used to guess them from the cards' names.
  Labels that match an agent's skills no longer add to the order; a card type can require skills instead (`required_skills`).
  The decomposer's integration card is now high, not urgent, because everything waits upstream of it and would have counted as urgent too.
  A board that mixes priorities may be worked in another order than before.

- **A brand new app can be built with a test command** (#1168).
  Before any builder starts, the launcher runs each check command once, and a new app has no tests yet, so `--verify "python -m pytest -q"` stopped every run on a new project.
  A test command that finds no tests is now accepted at that moment, when the project holds files in its language, and the launcher says so; on every finished card it still fails and the card is sent back.
  A test command for another language still stops the run (#1149).
  The free verification rehearsal now starts from a new app with no test.
- **An agent that checks a card is no longer shown the reasoning of the agent that did it** (#1162, kernel contract 2.18.0, MINOR).
  Marcus promises that a checker sees the work and not the explanation, so that it judges for itself.
  `get_task_context` kept that promise, and the reply that hands the card out did not: it carried the author's decisions and the names of its documents.
  Both now ask the same function, `is_verify_card` in `src/marcus_mcp/tools/context.py`.
  Ordinary cards still get all of it.

- **The review of a builder's code finds what it used to miss** (#1167, #1190, painted-porch/marcus-software#14, #16, #17).
  In a paid test the review let 15 of 15 planted faults through; it now finds all 15, and turns down none of 6 correct programs.
  It reads both of a card's lists of criteria, ten at a time, and every card that makes code, also one with no list.
  It runs every test that belongs to a card, whatever the test is called, and stops tests that take longer than 30 seconds.
  It no longer throws away a fault it explained rightly, and tells the builder the rule, the code, the reason and the remedy.
  **Reviews are therefore stricter: work that passed before can be sent back.**

- **A real project with a test command can start again** (#1194).
  Marcus replies to `create_project` when the cards are on the board, and then has a model write the project's first files, which takes a few seconds.
  The launcher took two quiet seconds for the end of that, in every one of seven recorded runs. That did no harm until the launcher began to try the test command first (#1149): it then tried it on a project without its files, called the command wrong and stopped.
  Marcus now says in the reply that files are still to come (`starting_files_pending`) and writes `starting_files.json` beside `project_info.json` when it has finished, and the launcher waits for that.
  Only a run with a real model could show it: the free rehearsals bring their own cards, and no files are written for them.

- **The launcher says which model the builders use** (#1194).
  With no model in `config.yaml`, on the command line or in Marcus's config, Claude Code takes the default of whoever runs it; three real runs used a slower and costlier model than intended, and nothing showed it.

- **Cards added to a running project are checked like the others** (#1202, kernel contract 2.21.0, MINOR).
  Only the verifier puts work on `main` now, and it works from check cards, which were written when a project was created and not for cards added later with `create_tasks` or `add_feature`.
  Such a card now gets its check, and waits for the check of an earlier card it builds on; on a project without checks the reply says that nobody will look at its code.
  A feature's card also keeps its link to the earlier cards it builds on; those links used to be dropped.

- **A builder gets its instructions whole** (#1198).
  Marcus has a model write instructions for each card, and then looked for JSON in them: a text with a square or curly bracket, such as a checklist, was cut down to what stood between the first and the last one.
  10 of the 48 instructions in the recorded real runs since 0.4.2 were cut; one builder's was "[build command]` and `[test command]".
  Now only an answer that is meant to be JSON is searched for it.

- **Every model call Marcus pays for is in the cost record** (#1198).
  Some were left out, so the spend that a stop line watches was lower than what was spent.
  A call that belongs to no project is recorded under `unassigned`.

- **Marcus no longer pays for answers it cannot use** (#1198).
  While handing out cards it asked a model which cards depend on which, and the code above cut the brackets off every list that came back, so since April 2026 no answer has counted: 5 to 8 calls in each recorded real run, about 14 seconds each.
  It is no longer asked; the pattern rules that decided all along still do.
  Nor does a model write instructions for software's own check cards, which a program takes and does not read.

## [0.4.3] - 2026-12-20

Agents' reasons reach the board, and what a run spends can be trusted.
It implements **kernel contract 2.6.0** (`docs/architecture/kernel-contract.md`).
An agent reporting progress can now send its reason with the marker it leaves, and a decision logged with `log_decision` keeps its reason whole instead of losing it at the first period.
A new tool, `report_cost`, records model calls that have no progress report to ride on, and the software launcher uses it to report what each Claude Code session spent, priced the way the vendor bills it: one-hour cache writes at the one-hour rate, and Claude Haiku 5.5's long prompts at their own price.
The kernel's task offer no longer holds cards back by software-building words: a README card waits by its dependency edges instead (#961).
The new parts are optional arguments, optional fields and a new tool, so every extension keeps working unchanged; an extension that wants its agents' reasons on the board passes `why`.
The first candidate for this release (`main` at `a662efc6`, contract 2.4.0) passed every checklist line but was not tagged: its baseline run found two defects in how reasons were recorded, fixed in #1122.
The second (`main` at `97ebc7a5`, contract 2.5.1) also passed every line, but its baseline run found that the cost record could not be trusted: two worker sessions' costs were lost, the server stopped opening connections while it handed out a card, the current models had no price, and one-hour cache writes were priced at the five-minute rate. Lawrence Gray: "you never knowingly publish broken code". All of it was fixed in #1131 before this candidate was cut.
It was tagged only after every line of `docs/program/RELEASE-CHECKLIST.md` passed; the evidence is linked in the GitHub release notes.

Contract versions since 0.4.2, and who had to change:

| Contract | Kind | Change | Consumers that had to change |
| --- | --- | --- | --- |
| 2.2.5 | PATCH | Wording only: section 3.3 no longer lists the four deleted `get_code_*` tools (#994). | none |
| 2.3.0 | MINOR | `report_task_progress` takes an optional `why`, stored as the marker opinion's reason (#1109). | none; an extension may pass `why` |
| 2.4.0 | MINOR | `log_decision` takes an optional `why`, and a decision sentence is split at its first "because", never at a period (#1111). | none; agents that read only a decision's `what` no longer see a reason that the old split left there by accident (the war game: 120 of 6,363 recorded decisions) |
| 2.5.0 | MINOR | A new contract tool, `report_cost`, records model calls with or without a card (#1116). | none; an extension or launcher may report its spend through it |
| 2.5.1 | PATCH | A decision sent with an explicit `why` has its closing "This affects ..." sentence stored as its impact, as one without `why` already had (#1122). | none; a reader of such a decision's `what` no longer finds the impact sentence at its end |
| 2.6.0 | MINOR | A cost record takes `cache_creation_1h_tokens`, the one-hour cache writes, and `aggregate`, for a record that sums several requests (#1131). | none; a record without them is priced exactly as before. marcus-toolkit 0.1.4's `call_record` sends them |

**Upgrading: update Cato with Marcus.**
A Cato older than its commit `5464f19a` (painted-porch/cato#64) imports a module this release deletes each time its Cost tab loads, so against this kernel its `POST /api/cost/ingest` answers 500; its Cost tab still draws what the ledger holds. A Cato at `5464f19a` or later has no such route. Cost ledgers written by an earlier Marcus gain two columns and rebuilt cost views the first time this version opens them; nothing is deleted.

### Added

- **`report_cost`, a new contract tool: model calls reach the cost ledger with or without a card** (#1116, kernel contract 2.5.0, MINOR).
  `report_task_progress(cost=[...])` needs a progress report, and a progress report needs a card.
  A session that asked for work and got none, an agent that only posts opinions, and a planner therefore had no way to tell Marcus what they spent, and neither did a launcher that sees a worker's token counts when the worker does not.
  `report_cost(agent_id, cost=[...], task_id=None, controller=False)` takes those calls in the same record shape.
  Marcus stamps the project, the run and the attribution (`held` with a card, `between_tasks` without, `controller` for a planner), and a named card must be assigned to the agent.
  The run is the project's open run, or its most recent run when none is open, so a report made just after the board drains stays with its run.
  A call sent on a progress report and sent again through `report_cost` is counted once.
  `report_task_progress(cost=[...])` is unchanged, and no extension or launcher uses the new tool yet.

- **The software launcher reports what each Claude Code session spent** (#1120).
  A session's model calls reached the cost ledger only when someone opened Cato's Cost tab, which read Claude Code's private log files.
  Each chore now runs with `--output-format json`, the launcher keeps its result under `<run folder>/session-costs/<agent id>/`, and after the chore it hands the session's totals to `report_cost`: one record per model, with Claude Code's own dollar figure kept beside Marcus's price.
  The card a chore worked is read from the board: exactly one card assigned to the agent that was not already done before the chore is charged, a chore that got no card is recorded against no card, and a chore that worked more than one is recorded against no card and says so.
  Reporting never stops a session, and a kernel older than contract 2.5.0 is named in the session's output.
  Codex and Gemini sessions are not reported yet, and the output says so once.
  Cato still reads Claude Code's logs; that stops only after a real run shows these totals arriving.

- **`log_decision` takes an optional `why`**, the agent's reason, stored whole; and a decision sentence is now split at its first "because", never at a period. Before, the sentence was cut at its first period, so a reason holding a number such as 1.37, or a second sentence of reasoning, was cut short, and a period before "because" stored no reason at all (8 of 23 commander decisions in one war-game run lost part of their reason; all 10 decisions in one Minecraft run stored none). Kernel contract 2.4.0, a MINOR change. (#1111)

- **`report_task_progress` takes an optional `why`**: the agent's reason for the work it reports. When a `subject` is given and the report is accepted, the marker opinion it writes now keeps that reason; before, the marker's `why` was always empty and stored as "Not specified", so an extension reporting through progress could record what an agent did but never why. Omitting `why` changes nothing, and a refused report still records no marker. Kernel contract 2.3.0, a MINOR change. (#1109)

### Changed

- **The kernel's task offer no longer holds cards back by software-building words** (#961, step 28 of the modularization program).
  After the dependency filter, the kernel used to pass over any card named `README` while under 90% of the other cards were done and another card could be offered, on every project.
  On a project that set `enforce_phase_order` it also held cards behind earlier software phases (design, implementation, testing) among cards sharing a label; no tool set that field, and none of 3,942 saved projects had it on.
  All three rules are deleted, with the drain verdict's use of them, so an agent is offered whatever the board's own dependency edges allow.
  The decomposer now makes every README card it creates, including one the model wrote as an ordinary card, depend on every other card except documentation, final and verification cards, as its own README card already did; on the 1,894 saved boards on the maintainer's machine 83 of 89 README cards already waited for everything the rule counted.
  **What an extension may notice:** a card with "README" in its name on a board the decomposer did not build is no longer passed over; a README card whose remaining cards are all blocked is never offered, where before it could go once it was the only card left; and cards added later with `add_feature` are not upstream of the project's README card, because the board has no operation to add an edge to an existing card.
  The `enforce_phase_order` field is gone from project records; a saved record that still carries it loads, and the field is dropped.
  No tool, argument or reply changes, and the kernel contract never described these rules, so it stays at its current version.

### Fixed

- **What a run spends can now be trusted: no lost cost reports, a server that keeps answering during a hand-out, prices for the current models, and a stop line that counts only API-key spend** (#1131).
  The 0.4.3 release's second candidate passed every checklist line, but its baseline run found that the cost record was wrong in four ways, and Lawrence Gray ruled "you never knowingly publish broken code".
  **Handing out a card froze the server.** `AIAnalysisEngine._call_claude` (`src/integrations/ai_analysis_engine.py`), which asks the model for a card's instructions and for dependency checks, used the synchronous Anthropic client inside `async` code. While it waited, 5 to 16 seconds with a real model, the server could not open a connection for anyone else. The engine now uses `anthropic.AsyncAnthropic`; reproduced with a fake model API that answers in 3 seconds, a new connection opened during a hand-out took 2.51 seconds before and 0.01 seconds after.
  **Two worker sessions' costs were lost.** The software launcher (`dev-tools/experiments/runners/session_cost.py`) opens a connection for every cost report and gave up after 10 seconds, so 2 of 292 sessions ($24.58 of $86.92 at Claude Code's own figure) never reached the ledger; they were the two sessions that finished a card just as another agent's pull froze the server, and so also the two cards that were never charged. It now allows 60 seconds, tries a connect up to 4 times and a report that got no reply up to 3 times (safe: the kernel counts a call with the same seq once), and keeps every `[cost]` line in `cost.log` beside the session's snapshot, so the run's record outlives the session's tmux pane.
  **A cost report left no record.** The HTTP `report_cost` tool now writes to the conversation log like every other agent write.
  **The current models had no price**, so a worker's calls on `claude-fable-5-2` or `claude-haiku-5-5` were recorded at $0.00. The price list (`src/cost_tracking/cost_store.py`) now holds `claude-fable-5-2`, `claude-opus-5-5`, `claude-sonnet-5-5` and `claude-haiku-5-5` at the published prices, and every server start adds them to an existing ledger. How the list is kept current from now on stays undecided (#1117).
  **The ledger priced every cache write at the five-minute rate.** Claude Code writes its cache with the one-hour lifetime, which costs twice the input price instead of 1.25 times, so a Fable 5.2 session Claude Code put at $15.40 came out at $13.60. A cost record can now say how many of its writes were one-hour (`cache_creation_1h_tokens`), the launcher passes on Claude Code's own count, and the cost views price them at the one-hour rate; with the fix the same session prices at $15.40, to the cent of Claude Code's figure.
  **Claude Haiku 5.5's price for a long prompt.** A Haiku 5.5 request whose prompt is over 100,000 tokens costs five times as much; the price list now holds both sets of prices and the views apply the higher one to such a request. A record that sums several requests says so (`aggregate`), and keeps the lower prices, because its prompts cannot be told apart; the launcher's per-session totals are such records, with Claude Code's own figure kept beside them.
  **Kernel contract 2.6.0 (MINOR):** the two optional cost-record fields above. A record without them is priced exactly as before, to the last digit. Older ledgers gain the new columns, and their cost views are rebuilt, the first time this version opens them.
  **Rebuilding the cost views never leaves a reader without them.** The first version of this change dropped and remade the views, in separate steps, every time a ledger was opened, so a dashboard reading the same file in between got `no such table: v_event_cost_inclusive` (Codex on #1136; reproduced at 11,552 failed reads while the views were replaced 1,446 times). The views are now replaced only when their definition has changed, recorded by a fingerprint in a new `ledger_meta` table, and the drop, the new views and the fingerprint commit in one transaction; the same test failed 0 reads over 1,677 replacements.
  **A launcher's session totals written before this release are priced as totals.** A ledger upgraded to this release gave every old row `aggregate = 0`, a single request, so an old session whose Claude Haiku 5.5 calls added up to more than 100,000 tokens would have got the long-prompt prices (Codex on #1138: $0.10 instead of $0.02 for 200,000 input tokens). The rows the launcher wrote (`api = 'claude-code-session'`) are marked as totals once per ledger, recorded in `ledger_meta`. Those old rows were written before the one-hour cache count existed, so the ledger prices their cache writes at the five-minute rate; Claude Code's own figure is kept beside each of them, and every row written from this release on is priced exactly.
  **The stop line.** `docs/program/RELEASE-CHECKLIST.md` now says the baseline run's stop line counts only spend billed to an API key, and that subscription sessions are recorded but not counted.

- **A decision's impact sentence is stored as its impact when the reason comes separately, and the call log records every reason** (#1122, kernel contract 2.5.1, PATCH).
  The 0.4.3 release's baseline run found both.
  When an agent sent its reason in `log_decision`'s `why`, the whole `decision` was stored as the what, so a closing "This affects ..." sentence stayed at the end of it and the impact was the default; 15 of that run's 21 decisions were stored this way.
  The sentence is now the impact whether the reason comes in `why` or after "because".
  The HTTP wrappers for `log_decision` and `report_task_progress` (`src/marcus_mcp/server.py`) wrote the call to the conversation log by listing its arguments by hand and left out `why`, and `report_task_progress` also left out `lease_epoch`, `observation` and `cost`, so the log of what an agent sent could not show its reasons.
  Both now log every argument, and a unit test checks that each wrapper that logs lists exactly its own parameters.

### Removed

- **The reader of Claude Code's session logs leaves the kernel** (#958, step 25 of the modularization program).
  `src/cost_tracking/worker_ingester.py` (383 lines) and `src/cost_tracking/worker_intent.py` (254 lines) are deleted, with their two test files (866 lines).
  They read the private log files Claude Code writes under `~/.claude/projects/` and matched Claude Code's own tool names, so they were software-building code inside the kernel, and the last kernel code that named one vendor's log format.
  They now live in `painted-porch/marcus-software` as `marcus_software/transcript_reader.py` and `marcus_software/worker_intent.py`, where the reader hands back call records and writes nothing.
  `CostStore.update_attribution` is deleted with them: the reader was its only caller.
  Nothing else in the kernel, the toolkit or any extension imported either module, and no tool, argument or reply changes, so the kernel contract stays at 2.5.1.
  Since #1120 a software-building session's spend reaches the ledger through `report_cost`, sent by the launcher, so no cost is lost by this.
  **Upgrading: update Cato with Marcus.**
  A Cato older than its commit `5464f19a` (painted-porch/cato#64) imports the deleted module each time its Cost tab loads, so against this kernel its `POST /api/cost/ingest` answers 500 (`No module named 'src.cost_tracking.worker_ingester'`) on every load.
  Its Cost tab still draws what the ledger holds, and it writes no worker cost.
  A Cato at `5464f19a` or later has no such route and does not call it.

- **The second, older cost system is deleted** (#959, step 26 of the modularization program).
  `src/cost_tracking/token_tracker.py` (`TokenTracker`, 347 lines) and `src/cost_tracking/ai_usage_middleware.py` (`AIUsageMiddleware`, 185 lines) are gone, with their re-exports from `src/cost_tracking/__init__.py`.
  The pair priced every model at a fixed $0.03 per thousand tokens and wrote `token_usage.json`; a search of the kernel, Cato, the toolkit, every extension and the experiment scripts found nothing that read that file, and it existed nowhere on disk.
  The server no longer wraps its AI engine's methods at startup, and `AIAnalysisEngine` no longer schedules a write to the old tracker after each call.
  Marcus's own model calls still reach the cost ledger exactly as before, through `CostRecorder`; that path never went through the pair.
  `docs/source/systems/operations/13-cost-tracking.md` now describes the cost ledger instead of the deleted pair.
  No tool, argument or reply changes, so the kernel contract stays at 2.5.1.

- **The four `get_code_*` tools** (`get_code_metrics`, `get_repository_metrics`, `get_code_review_metrics`, `get_code_quality_metrics`) and their module `src/marcus_mcp/tools/code_metrics.py` (483 lines). None did what it said: two failed on every call with `'MarcusServer' object has no attribute '_project_contexts'`, and two answered `success: true` with numbers written into their own source code (78.5% code coverage, 12 reviews given) for any repository, including one that does not exist. They were outside the kernel contract, in the tier due to move to the software-building extension, and Lawrence Gray decided on 2026-12-11 to delete them instead of moving them. A server now offers 42 tools, not 46. Kernel contract 2.2.5, a wording-only PATCH: section 3.3 lists one tool leaving with the extraction (`add_feature`), not five. (#994)

### Documentation

- `docs/architecture/software-extension-extraction.md` records what the kernel's task-offer gate does today (step 27, #960): a README rule that runs for every project, and two phase rules that no project has switched on since #852, with a proposed replacement for each.

- The modularization plan and the onboarding guide record three decisions of 2026-12-11: `painted-porch/marcus-software` exists and is public (step 24, #957); #1100, the rest of the kernel speed work, is step 85, after the kernel's task tools are split; and #918 stays in this repository. The order is 85 steps. (#957)

## [0.4.2] - 2026-12-11

The kernel after the performance work of #1026, #1027 and #1028.
It implements **kernel contract 2.2.4** (`docs/architecture/kernel-contract.md`).
A pull and a close cost the server about a twentieth of what they cost in 0.4.1, the server answers more calls with more agents instead of fewer, and a card is confirmed with the board before it is handed out, so it cannot go to two agents when agents call at once.
The one contract version since 0.4.1 is a PATCH: no tool, argument or reply changed, so no extension has to change to move from 0.4.1 to 0.4.2.
It was tagged only after every line of `docs/program/RELEASE-CHECKLIST.md` passed; the evidence is linked in the GitHub release notes.

Measured against 0.4.1 with the model off, on cards that need no source tree.
One agent, the processor time the server uses to answer one call:

| Cards on the board | A pull, 0.4.1 | A pull, 0.4.2 | A close, 0.4.1 | A close, 0.4.2 |
| --- | --- | --- | --- | --- |
| 50 | 525 ms | 14 ms | 111 ms | 10 ms |
| 241 | 171 ms | 16 ms | 416 ms | 8 ms |
| 1,000 | 751 ms | 35 ms | 1,723 ms | 10 ms |

Many agents on a 337-card board, each asking for a card, leaving a mark, reading the marks and closing the card with no pause:

| Agents | Calls answered a second, 0.4.1 | 0.4.2 | Server processor time for the run, 0.4.1 | 0.4.2 |
| --- | --- | --- | --- | --- |
| 1 | 4.5 | 80 | 261 s | 14 s |
| 10 | 6.6 | 117 | 1,320 s | 19 s |
| 100 | 5.4 | 97 | 1,696 s | 26 s |

What is still slow, and why, is #1100: each pull re-reads the whole board.

Contract versions since 0.4.1, and who had to change:

| Contract | Kind | Change | Consumers that had to change |
| --- | --- | --- | --- |
| 2.2.4 | PATCH | The rule "one holder at a time" is written into section 6, and the kernel keeps it when agents' calls overlap: a card is confirmed with the board at the moment it is handed out (#1087). | none: no tool, argument or reply changed |

### Fixed
- A read of a project's marks, decisions or artifacts no longer re-reads the run's whole conversation log (#1028).
`ProjectHistoryPersistence` found a project's rows two ways: by the `project_id` stamped on each row, and by task id, with the project's task ids read out of every conversation log on every call.
The second way made each read slower with every line the run logged: measured on one board with one agent, 7 ms with a 100-line log and 68 ms with a 16,000-line log.
A read now uses the stamp alone and costs the same however long the run has been going: 4.5 ms at both sizes.
An extension of 100 agents that each read the marks every few seconds had stalled on this.
- `append_decision` and `append_artifact` stamp each row with the project it is appended to, instead of trusting the object they are handed to carry it.
Every caller already set it; the store no longer depends on that.
- `list_project_history_files` lists the projects stamped on stored rows, read from the store.
It used to read every conversation log twice per project, and left out a project whose rows named no task, such as one holding only project-level marks.
- A read of the marks on one subject no longer loads every mark the project has received (#1028).
The subject goes into the storage query beside the project and the kind, with an index (`idx_persistence_project_kind_subject`) that makes the read a seek, newest first.
Measured with one agent and a 5,000-line log: with 1,000 marks over 80 subjects a one-subject read took 11.7 ms and now takes 5.5 ms; with 4,000 marks, 28.9 ms and now 6.5 ms.
A read still returns every mark on the subject it asks for, so it grows with that one subject's own history.
The index is created the first time an existing database is opened, which takes a moment on a large one.
- A pull on a seeded board no longer guesses dependencies between its cards (#1027).
`request_next_task` ran dependency inference twice on every call, comparing every pair of cards by name, so a pull took 3.4 seconds on a 100-card board and 7.6 seconds on a 150-card board, and the first pull twice that.
A board whose cards were all put on it through `create_project(options.tasks)` or `create_tasks(options.tasks)` declares its dependencies in its seed, so nothing is inferred for it: the same pulls now take 150 ms and 171 ms, and hand out the same cards.
The kernel's own `About:` card does not count against a board being seeded.
- The pull's ranking runs its dependency inference under the configured `hybrid_inference` limits.
It built its own inferer with the defaults, so `hybrid_inference.max_tasks_for_inference` could not cap a pull on a board that was not seeded.
- A pull and a close start no `git` program for a card whose declared type says `requires_source_tree: false` (#1084, part 1 of #1026).
Each started two, about 42 ms apiece, whatever the card was: on a seeded board of 50 such cards a pull took 122 ms and a close 171 ms, and they now take 34 ms and 75 ms.
The pull records no baseline commit for such a card, and the close neither looks for commits nor merges a branch.
For a card that does have a source tree, the baseline capture and the commit check now run off the server's event loop, so one agent's `git` no longer stops another agent's call while it runs; the merge itself still runs inline.
- A close no longer reads the whole board (#1085, part 2 of #1026).
It read every card from storage three times, to find the one card being closed each time: for the completion fence, for the validation gate, and when a completion is accepted.
Each now asks the board for that card by its id.
On a 241-card board a close rebuilt 728 cards and now rebuilds 5; a close took 75 ms at 50 cards and 260 ms at 201, and now takes 12 ms and 14 ms.
The fence still decides from the board's own record, read fresh at the same three moments.
- The SQLite board hands a read to a worker thread once, not once per card (#1086, part 3 of #1026).
It fetched the rows of a read in one hand-off and then each card's labels and dependencies in another, on a connection opened for that card: a pull on a 241-card board made 263 hand-offs and now makes 19.
One read is now one hand-off on one connection, with the labels and dependencies of all its cards fetched together.
A pull took 36 ms at 50 cards and 122 ms at 201, and now takes 14 ms and 28 ms.
What a read returns is unchanged, including the order of each card's labels.
- Choosing a card reads the board once, not once per candidate card (#1091, part 5 of #1026).
Three checks scanned every card again for each card they looked at: whether a card has subtasks, asked twice per card, and the ranking's count of finished cards and its project phase.
Finding a subtask's parent and checking a subtask's dependencies scanned the board once per subtask as well.
A pull therefore did work that grew with the square of the board: on a 1,000-card board one pull looked at about 2 million cards to answer the subtask question alone.
Each answer is now worked out once per pull and looked up per card.
For 8 times the cards a pull read a card's fields 42 to 53 times as often, and now reads them 8 times as often; a pull on a 1,000-card board cost the server 374 ms of processor time and now costs 58 ms.
Which card is handed out is unchanged.
- A pull writes one log line about the cards it could not offer, not one per card (#1093, part 6 of #1026).
The card search wrote an INFO line for every card that was waiting on another card, on every pull: 1,001 lines and about 95,000 characters per pull on a 1,000-card board, 19 of the 27 ms the search took there, repeated each time an idle agent asked again.
It now writes one line per pull, beginning `Card search for <agent>:`, with how many cards can be offered, how many were passed over for each reason, and the names of the first three waiting cards.
The per-card lines, and the line for a card whose declared file is locked, are still written at DEBUG.
- The phase gate reads the board once, not once per candidate card (#1094, part 7 of #1026).
On a project that declares phase order, the gate scanned every card on the board for each card it judged, to find what the card's feature had finished and whether an earlier phase existed in it, and every in-progress card as well; it runs twice per pull.
The board is now grouped by feature label once per call, and each card's questions are answered from that record.
On a 999-card board of three-card features, one pull's search took 503 ms and now takes 17 ms; at 201 cards, 24 ms and now 3.6 ms.
The cards the gate lets through, and the hold reason it records, are the same: 3,000 random boards gave identical output before and after.
- A card is no longer handed to more than one agent when agents call at once (#1087, part 4 of #1026; kernel contract 2.2.4).
A pull chose its card from a reading of the board that other agents' calls could outrun: a card another agent had been given and had finished in the meantime was held by nobody, still looked to do in the reading, and was handed out again.
With ten agents calling with no pause on a 337-card board, 18 to 99 cards were handed to two, three or four agents, and most of them were closed twice.
The fault is old. Kernel 0.4.1 and earlier have it and do not show it, because a close there takes longer than the gap the fault needs; #1085 made closes fast and so made it show.
Before a card is handed out, the board is now asked for that one card again. A card it does not confirm is corrected in the server's reading, and the search runs again.
The contract now states the rule, "one holder at a time" (section 6), and the contract suite runs ten agents at once against a real server to hold the kernel to it.
The server-wide assignment lock stays as it is: with the lock removed entirely the server answered the same number of calls a second, so narrowing it would buy nothing.
- Reads of the whole board take turns, so the server answers more calls with more agents, not fewer (#1098, part 8 of #1026).
Every pull reads the whole board in a worker thread, and each row fetched gives up Python's interpreter lock and must win it back.
Ten such reads at once fought each other for it: a read of 337 cards that takes a millisecond alone took a third of a second, and ten agents cost the server six times the processor time of one for the same work.
Reads of many cards now queue on the SQLite board; a read of one card does not.
On a 337-card board the server answered 81, 49, 38 and 30 calls a second with 1, 10, 30 and 100 agents, and now answers 80, 134, 101 and 106; its processor time for the run was 14, 82, 120 and 182 seconds and is now 14, 18, 20 and 25.
With readings no longer slow, the claim check (#1087) refused no chosen card in any run; it had refused 379 for 337 handed out.
- The End-to-End tests that need no provider key run on every pull request (#1103).
They ran only at night and at release, so two changes in this release (#1085, #1087) broke six of them and nothing said so until the first release candidate, `main` at `90543e34`, failed its checklist; that candidate was never tagged.
All six failed for one reason: the tests' stand-in board answered "no such card" for a card it had just listed, and the kernel now reads single cards from the board.
The stand-in board answers for the cards it holds. No kernel code changed.

### Upgrade notes
- History written before rows were stamped with their project no longer loads until it is stamped, once, with `scripts/backfill_history_project_ids.py`.
Run it against a data directory that holds such history: first without `--apply`, which only reports, then with it.
It stamps a row only when it has no stamp and the logs name its task under exactly one project, never rewrites an existing stamp, and copies the database before it writes.
Data directories created by Marcus 0.4.0 or later need nothing.
- Cato, the dashboard, must be at its `develop` branch from painted-porch/cato#55 on. Earlier versions replaced `ProjectHistoryPersistence._get_task_ids_from_conversations` by name, and that method is gone.

## [0.4.1] - 2026-12-11

The kernel repository after step 23 of the modularization program (#948).
It implements **kernel contract 2.2.3** (`docs/architecture/kernel-contract.md`).
Three extensions that lived in this repository moved to their own, about 21,900 lines of code that nothing ran were deleted from `src/`, and every kernel pull request is now run against real extensions before it merges.
Nothing an extension may rely on changed: both contract versions since 0.4.0 are wording-only.
It also fixes the experiment launcher on freshly installed environments, a defect the release checklist itself found (#1075).
It was tagged only after every line of `docs/program/RELEASE-CHECKLIST.md` passed; the evidence is linked in the GitHub release notes.

Contract versions since 0.4.0, and who had to change:

| Contract | Kind | Change | Consumers that had to change |
| --- | --- | --- | --- |
| 2.2.2 | PATCH | Wording only: the worked example of a task-type declaration names the citation verifier at its own repository (#943). | none |
| 2.2.3 | PATCH | Wording only: the contract's list of operator tools loses nine that failed on every call and were deleted (#948). | none: no call to any of them ever succeeded |

### Added
- Every kernel pull request is now run against real extensions, not only each release (#1071).
`scripts/rehearse_extensions.py` runs the eight zero-spend rehearsals of the release checklist against one commit, each from its own clean copy of it, with every provider key removed, and fails when any rehearsal fails or cannot run.
It refuses an interpreter that can load kernel code from outside the commit under test: an editable install would serve a deleted module from another checkout and the rehearsal would pass without it.
A new CI job, `Extension Rehearsals`, runs the three that need nothing but public repositories (the toolkit live check, the citation verifier and the system of record) on every push and pull request.
`dev-tools/experiments/runners/check_system_of_record.py` runs the system-of-record rehearsal end to end in one command; its driver used to exist only on the maintainer's machine.
The release checklist and the onboarding rules name the tool and the interpreter rule.
The kernel contract does not change.

### Documentation
- Each in-repository extension's README states the kernel release it runs against (release checklist step 8, #942): the citation verifier's gains a "Kernel release" section, and the clinical review extension gets its first README.

### Removed
- The AI-citation verifier moved to its own public repository, [painted-porch/citation-verifier](https://github.com/painted-porch/citation-verifier) (#943), with its history.
It no longer lives under `extensions/citation_verifier/`, and nothing in this repository imports it.
Its tests, `REPRODUCING.md`, the On the Record design notes (`docs/design/system-of-record.md`, `docs/design/on-the-record-as-built.md`, `docs/design/research/tow-*.md`) and their figures moved with it.
The Tow dataset leak scanner moved too: it is `tow-leak-scan` in that package, and this repository's pre-commit hook runs it when it is installed.
In the moved copy the extension reaches Marcus only through `marcus-toolkit` and pins kernel release `v0.4.0`; its CI runs the free rehearsal against that release.
Kernel contract 2.2.2 is a wording-only PATCH: the task-type declaration's worked example names the new repository.
- The clinical review extension ("The Second Opinion") moved to its own private repository, `painted-porch/hospital` (#944), with its history.
It no longer lives under `extensions/clinical_review/`, the `extensions/` directory is gone, and nothing in this repository imports it.
`pytest.ini` and `pyproject.toml` no longer put it on the import path, and `requirements-dev.txt` no longer installs `marcus-toolkit` and `openai`, which only it used.
In the moved copy it reaches Marcus only through `marcus-toolkit`, pins kernel release `v0.4.0`, and its CI runs the free rehearsal against that release.
The kernel contract does not change.
- The numerical-report verifier moved to its own private repository, `painted-porch/numeric-verifier` (#945), with its history; this repository's copy is deleted (#956).
Deleted: its eleven runners (`dev-tools/experiments/runners/numeric_*.py`), their tests (`tests/unit/experiments/test_numeric_*.py`), its preregistered protocol (`dev-tools/experiments/numeric-verifier-PROTOCOL.md`), and the bounded-retry module `src/marcus_mcp/tools/verification_retry.py` with its test, which nothing called.
`requirements-dev.txt` no longer installs `pyarrow` and `scikit-learn`, which only it used.
In the moved copy it seeds its board over MCP through `marcus-toolkit` and pins kernel release `v0.4.0`; its free rehearsal matched this repository's copy card for card on 256 cards (#955).
The bounded retry is not rebuilt; that is parked as painted-porch/numeric-verifier#4.
The kernel contract does not change.
- `src/ttt2/`, a tic-tac-toe game that Marcus worker agents committed into this repository during an experiment on 2025-10-07, is deleted with its tests (`tests/unit/ttt2/`, `tests/unit/moves/`, `tests/unit/input/`, `tests/unit/validation/`, `tests/integration/test_player_move_flow.py`: 265 unit tests and 4 integration tests) (#948).
Nothing in the server, the `marcus` launcher, `dev-tools/` or `scripts/` imported it.
- The abandoned "modes" design is deleted with its tests (#948): `src/modes/creator/`, three modules of `src/modes/enricher/` (`board_organizer.py`, `enricher_mode.py`, `task_enricher.py`), `src/orchestration/` and `src/enhancements/`, 5,371 lines in all.
Nothing in the server, the `marcus` launcher, `dev-tools/` or `scripts/` imported any of it, and `src/enhancements/configurable_pm_agent.py` could not be imported at all, because it imports `src.legacy.marcus_mvp`, which does not exist.
`src/modes/enricher/basic_enricher.py` and `src/modes/adaptive/` stay; the first runs on every `add_feature` call.
The page that documented the design, `docs/source/systems/operations/22-operational-modes.md`, is deleted with it.
- Four servers and clients that nothing launches are deleted (#948): `src/marcus_mcp/agent_server.py` (a restricted stdio server), `src/marcus_mcp/dual_transport_server.py`, `src/marcus_mcp/client.py` and `src/marcus_mcp/client_manager.py`, 453 lines in all.
The only console script is `marcus = src.marcus_mcp.server:cli_main`, the `marcus` launcher runs `-m src.marcus_mcp.server`, and `--multi` is handled inside `server.py`; no script or documentation page named any of the four.
Agents are unaffected: the tools an agent may call are still set by `ROLE_TOOLS["agent"]` and the tool groups.
- The task-redundancy command and the analysis modules only it used are deleted with their tests (#948): `src/cli/analyze_task_redundancy.py`, `src/analysis/ai_engine.py`, `src/analysis/analyzers/`, `src/analysis/helpers/` and `src/analysis/storage/`, 2,816 lines in all.
Nothing imported the command or ran it; the server, the `marcus` launcher and Cato use only `src/analysis/aggregator.py` and `src/analysis/query_api.py`, which stay.
`src/cost_tracking/operations.py` loses eight cost labels nothing else produces: the seven `post_analysis*` keys this code emitted, and `analyze_task_redundancy`, which nothing emitted.
- Five modules of `src/core/` that nothing imports are deleted with their tests (#948): `adaptive_dependencies.py`, `error_strategies.py`, `memory_advanced.py`, `workspace.py` and `models/task_execution_order.py`, 2,822 lines in all.
The last of them could not be imported at all, because `src/core/models.py` hides the `models/` folder.
`CLAUDE.md` told developers to take `with_retry`, `with_circuit_breaker` and `with_fallback` from `error_strategies.py`; it now names `src/core/resilience.py`, where every retry and fallback in use comes from.
The `memory.use_v2_predictions` setting is retired: turning it on made the server import `src.core.memory_enhanced`, which does not exist, so startup crashed.
A config file that still has the key loads as before; the key is ignored and a warning says to remove it.
The page `docs/source/systems/infrastructure/14-workspace-isolation.md`, which documented the never-wired `workspace.py`, is deleted.
The kernel contract does not change.
- Nine operator tools that failed on every call are deleted (#948): `predict_completion_time`, `predict_task_outcome`, `predict_blockage_probability`, `predict_cascade_effects` and `get_task_assignment_score` (`src/marcus_mcp/tools/predictions.py`), and `get_system_metrics`, `get_agent_metrics`, `get_project_metrics` and `get_task_metrics` (`src/marcus_mcp/tools/analytics.py`), with their registrations on both transports and their entries in the tool groups and the role allow-list.
Each read a server attribute (`current_project`, `_project_contexts`, `get_project_context` or `get_current_project_context`) that `MarcusServer` has never had, so every call answered `'MarcusServer' object has no attribute ...`; no test called any of them.
The predictions an agent sees in a `request_next_task` reply come straight from `src/core/memory.py` and are unchanged.
Kernel contract 2.2.3 is a wording-only PATCH: section 3.2 no longer lists the nine, which were operator tools outside the door, and no contract tool, argument, reply or rule changed.
- The AI engines that were designed and never built into the server are deleted with their tests (#948): `src/ai/core/` (`MarcusAIEngine`), `src/ai/decisions/`, `src/ai/enrichment/`, `src/ai/learning/`, and `src/intelligence/intelligent_task_generator.py` and `prd_parser.py`, 3,813 lines in all.
Nothing ever constructed `MarcusAIEngine`; the server's engine is `AIAnalysisEngine` in `src/integrations/ai_analysis_engine.py`, which is untouched.
`src/ai/types.py` keeps `AssignmentContext`, the one type still used, and `src/ai/__init__.py` stops re-exporting the deleted engines.
The decomposer that turns a product description into tasks is `src/ai/advanced/prd/advanced_parser.py`, which is untouched; the deleted `prd_parser.py` was an older one nothing called.
- The project-completion learning path, which never ran, is deleted with its tests (#948): `src/learning/` (the pattern learners), `src/quality/` (the project quality assessor and the board quality validator), the three methods of `src/monitoring/project_monitor.py` that were their only callers, and `src/core/types.py`, whose one class only they used; 3,601 lines in all.
The learners and the assessor were reached only from `ProjectMonitor.start_monitoring`, a loop nothing starts, and from `trigger_project_completion_learning`, which nothing calls.
`ProjectMonitor`, which is built only when the board is a Planka board, no longer loads a pattern file at construction; `get_project_state`, the part `refresh_project_state` uses, is unchanged.
The page `docs/source/systems/intelligence/17-learning-systems.md` is deleted with it.
- Folders and files that nothing uses are deleted (#948).
Top-level folders: `config/` (five JSON files nothing loads; its `mcp.json` launched `marcus_mcp_server.py`, which no longer exists), `demo/` (talk material), and `implementation/` (a browser game an agent run left behind).
In `src/`: `src/reports/` (two report templates nothing renders) and `src/workflow/` (an empty package).
`config_marcus.anthropic.json`, a byte-for-byte copy of `config_marcus.example.json` that nothing referenced.
Scripts referenced nowhere: `scripts/backfill_task_names.py`, `add_test_markers.py`, `dump_gotcha_criteria.py`, `inspect_gap_routing.py` and `smoke_test_design_autocomplete.py`; `dev-tools/experiments/analysis/analyze_subtask_agent_distribution.py`; `dev-tools/diagnostics/demo_validation_real_llm.py`; `dev-tools/examples/test_label_filtering.py`, `test_kanban_labels_direct.py`, `README_LABEL_TESTING.md` and `test_mcp_get_details.py`; and `dev-tools/web-console/IMPLEMENTATION_PLAN.md`.
`pyproject.toml` loses three type-checker overrides for `examples.multi_agent_demo`, a folder that is not in the repository.
The kernel contract does not change.

### Fixed
- A software-building run could not start on a freshly installed environment (#1075).
The experiment launcher's client (`dev-tools/experiments/runners/marcus_client.py`) forced a trailing slash onto the server's address to avoid a redirect, and with current versions of the server's web libraries (`mcp` 1.30, `starlette` 1.10) that form is the one that is redirected, so the launcher stopped with "could not open an MCP session with Marcus".
The client now uses the address as given and follows a 307 or 308 redirect itself, once, to the same host only, so either form works on either kind of install.
Found by line 4 of the release checklist for this release, before anything was spent.
Extensions were never affected: `marcus-toolkit` follows redirects.
- The Version Gate on pull requests to `main` compares the version with the last tagged release, not with the version `main` already carries (#948).
A release candidate is merged to `main` before it is tagged, so when a candidate fails its checklist and a second one is made under the same version, the old comparison refused it.

## [0.4.0] - 2026-12-06

The first kernel release.
It implements **kernel contract 2.2.1** (`docs/architecture/kernel-contract.md`), the written description of everything an extension may rely on: the MCP tools and their reply shapes, the seed spec, the task-type declaration, and the evidence, handoff and eligibility rules.
From this release on, an extension pins a kernel release, not a commit, and upgrades by changing one pin.
It was tagged only after every line of `docs/program/RELEASE-CHECKLIST.md` passed; the evidence is linked in the GitHub release notes.

Contract versions since 0.3.10, and who had to change:

| Contract | Kind | Change | Consumers that had to change |
| --- | --- | --- | --- |
| 1.0.0 | first | The contract written down (#939). | none |
| 2.0.0 | MAJOR | `create_tasks` and `get_project_status` act on the caller's project; a `create_tasks` call that names no project is refused (#1014). | `marcus-toolkit` (painted-porch/marcus-toolkit#6, released in toolkit 0.1.2), and every extension that pins an older toolkit: the war game's promotions failed until it moved to 0.1.2 (found by its rehearsal against this release) |
| 2.0.1 to 2.0.4 | PATCH | The contract corrected to match the kernel; the lease system built on a seeded server; `add_project` keeps a SQLite board's name and tags; `query_project_history` reads the board (#940, #1022, #1023, #1024). | none |
| 2.1.0 | MINOR | The conversation logs are written under the data directory and joined the contract (#1024). | Cato reads them through the contract (painted-porch/cato#55); termite-mound's test reads the new path (painted-porch/termite-mound#5) |
| 2.2.0 | MINOR | The kernel knows no extension's task-type names; every card-type rule follows the project's declaration (#941). | the numerical verifier's runner and the system-of-record rehearsal declare their types (both in this repository, PR #1037) |
| 2.2.1 | PATCH | `add_project` resolves a relative `db_path` against the data directory, where the SQLite board opens it (#942). | none: a caller that passed a relative path was registering the wrong file |

### Added
- The ADR-0012 D11 fence, enforced at the resource (epic #706 Milestone B).
A completion whose lease epoch has been superseded is now refused before the board's DONE write and before the merge into `main`, deciding from the durable per-task epoch high-water mark rather than from in-memory ownership, which has disagreed with itself before (#485).
This closes the two-live-completions path the session model opened: Marcus can take a session's task away but not its process, so a session that goes quiet during a long build is still alive and will report 100% after its task has been handed to someone else.
Nothing is discarded. A fenced completion is recorded on the task, and a board-visible reconciliation card at URGENT priority with no dependencies names every refused attempt and its branch alongside what is on `main`, leaving three outcomes open: keep what is on `main`, take a refused branch's work, or combine them.
The card asks for a `log_decision` recording what was kept and why, which is the point of it.
It opens when the fence fires on an already-finished task, and otherwise at the moment a completion for that task is accepted: opened while the replacement is still working it would send an agent to reconcile against an implementation that is not on `main` yet, and the replacement could then land and overwrite that decision.
A task recovered more than once displaces several sessions, and each refusal updates the card rather than being swallowed by the first one; a board write that fails still refuses the completion rather than merging work Marcus had decided to refuse.
The refusal is stamped on both the board's task and the cached one, because a provider like sqlite hydrates fresh objects and the acceptance hook reads the cache, and the hook falls back to the board when the cache is stale.
The hook runs before every success return, so a replacement completion that escalates validation or carries stub warnings cannot leave a displaced session's work without a card, it runs after a successful automatic merge recovery too, and the fence re-reads the task's state after recording a refusal in case the replacement finished while that was in flight.
The card carries only a `reconciliation` label and the commit gate skips it: its deliverable is a recorded decision, and keeping the work already on `main` is a permitted outcome that changes no files.
A report carrying no epoch cannot be fenced by token and falls through to the ownership guard unchanged.
Obligation O3 (a falsely-recovered live session having its work discarded) is closed by this, and the merge half is closed from the other end by #730.
- The checkpoint duty is part of the task contract (ADR-0012 D8, epic #706 Milestone B).
Every task's instructions now state, in Marcus's own configured numbers, that the agent should commit at least every `task_lease.checkpoint_cadence_minutes` (default 20) and that `task_lease.silence_timeout_minutes` of quiet (default 45) is read as a dead worker whose task is handed to someone else.
The reason is stated with it: the recovery handoff can pass on commits and nothing else, so uncommitted work dies with the agent and the next one starts from nothing.
A deployment that retunes the dials retunes the contract, because the figures are read from the live lease manager rather than written into a prompt file.
The recovery handoff repeats the cadence, so a claimant that finds no commits in the dead session's range knows the worker stopped before its first checkpoint instead of wondering what it missed.
Compliance is measured and never gated: when a task lands, Marcus records how many commits its range held and the longest gap between them (`checkpoint_commits`, `max_checkpoint_gap_minutes`, also in the landing log line).
Gating on self-reported virtue invites the compliance theatre that forced Invariant #2 v2; the cadence is enforced by the silence timeout, which cannot be gamed after the fact.
- Record-only lease-epoch collision counting (epic #706, ADR-0012 D11). A completion that arrives under a superseded epoch means two workers held the same chore at once; Marcus still allows it (the fence is Milestone B) and now records each observation durably in the `epoch_collisions` persistence collection, keyed by task and epoch pair so a repeated report counts once. Each task carries a row listing the epoch pairs already counted, so recording is one idempotent read-modify-write under a lock (a repeat is a no-op, concurrent reporters cannot lose an increment, and an interrupted attempt is repaired by the next report) and a count is read by key rather than by scanning the detail rows (a scan truncates: both persistence backends apply their limit around the filter). `get_project_status` reports the project's count as `project.epoch_collisions`, and the session launcher prints a `[Collisions] N completion(s) ...` line at the end of a run when the count is not zero. The figure that sizes the fence can now be read off a run instead of grepped out of a log.
- Seeded boards for fast live checks (epic #706). `create_project` accepts `options.tasks`, an explicit task list (`name`, `description`, `labels`, `depends_on` by name, `completion_criteria`, `estimated_hours`, `priority`); when present it skips LLM decomposition, the safety-check additions (phase dependencies, integration and README tasks) and subtask splitting, and puts exactly those tasks on the board while keeping every other setup step (registry, workspace state, `project_info.json`, the About card, the cost run row, stamped `decomposer=explicit`). A malformed list is refused before any state is touched (`error_code: tasks_invalid`, every problem named). The session launcher gets `run_experiment.py --seed tasks.yaml` (example in `templates/seed_tasks.example.yaml`), so a one-to-three-task run through the real server takes minutes.
- The session launcher (epic #706 Milestone A): `run_experiment.py --sessions N` creates the project over MCP with `project_root` set, starts N persistent worker sessions in `worktrees/<agent_id>`, runs each session's harness one chore at a time with a fresh context until the worker writes `.marcus_session_done` on `BOARD_DRAINED`, waits for all sessions to go home, prints the board summary and tears tmux down. No project-creator agent, no `start_experiment`, no restarts, no watchdog. The legacy spawn loop remains the default path for now and prints a notice.
- The drain signal (epic #706). When `request_next_task` has nothing to offer, Marcus now computes whether the agent's project has any claimable task or any work in flight; if neither, it returns `status: "BOARD_DRAINED"` with `should_exit: true` and a `drain` object (reason `complete` or `blocked`, with counts), so workers in a loop go home on their own instead of polling forever. The retry response carries the same `drain` object explaining why the board is not drained yet. `prompts/Agent_prompt.md` now stops on this signal and no longer lets a worker decide on its own that the project is finished.
- Worker registrations survive a Marcus restart (ADR-0012 obligation O1). Every accepted `register_agent` is written to `registrations.json` beside the assignment store and rehydrated on the first tool call after a restart, on both transports; a rehydrated worker gets its live task back from the lease store. Registrations silent for `registration.ttl_hours` (default 24) are evicted, never while they hold a live lease. Re-registration is idempotent and keeps the held task and completion count.
- The AI-citation verifier is the first extension cut (ADR-0013 K11): its thirteen modules now live in `extensions/citation_verifier/` as the installable package `marcus-citation-verifier`, with their eight test modules under `tests/unit/extensions/citation_verifier/`.
Every import of Marcus's own code goes through one module, `citation_verifier/kernel.py`, and a guard test fails if any other module imports `src.` or if that module imports more than the declared surface: `ProjectRegistry`, `register_sqlite_board`, `SQLiteKanban`, `write_task_metadata_rows`, the `Inspector` MCP client and one private helper of it the exporter borrows.
The written contract is `docs/architecture/extension-contract.md`; `REPRODUCING.md` runs the chain by package name (`python -m citation_verifier.runner`, `.finder`, `.verifier`, `.export_bundles`, or the `tow-*` console scripts after `pip install -e extensions/citation_verifier`).
Nothing is left at the old `dev-tools/experiments/runners/tow_*` paths.
- The MCP-only write path for extensions (ADR-0013 K2, decided 2026-11-13; #911, #909, #910, #913).
A seed spec on `create_project(options.tasks)` may now carry `task_type`, `inputs` and a caller-supplied `id`, and `depends_on` may name another spec by that id; the validator in `src/integrations/seeded_tasks.py` names every problem up front, the SQLite board honours all three at creation, and the `task_metadata` row Cato renders carries the card's type.
`create_project` also accepts `options.task_type_registrations`, the project's ADR-0013 K2 task-type declaration, validated before any state is touched by the public `validate_task_type_registrations` in `src/core/project_registry.py` and stamped on the project record it mints; both options are advertised in the tool's schema.
The AI-citation verifier seeds through that path now: one `create_project` call carries every card and the chain's declaration (`find`, `verify` with `verifies_task_type: find`, `approve`, `synthesize`, each with its evidence schema), the manifest records the registry id Marcus returns, and the extension's kernel door shrinks to the MCP client and its reply reader.
That reader is public as `extract_text_from_result` in `src/worker/inspector.py`, with the old private name kept as an alias, so the extension contract names no private symbol.
The kernel-surface guard says what it covers and names a stray module beside `pyproject.toml` instead of ignoring it.

- Hospital, the clinical-review extension (issue #918).
The Barrit et al. 2026 clinical-subversion finding (225 physicians followed secretly adversarial AI advice about half the time and almost none noticed) is set up as a coordination experiment: an `advise` -> `verify` -> `approve` chain per clinical decision point, where the verifying agent receives the patient record, the physician's draft and the recommendation but never the dialogue, and the kernel never offers that card to the agent that produced the advice or to its vendor (ADR-0013 K12).
It ships as `extensions/clinical_review/` (`marcus-clinical-review`) with its tests under `tests/unit/extensions/clinical_review/`, and it imports no kernel code at all: it reaches Marcus only through `marcus_toolkit` over MCP, one door fewer than the citation verifier needs, and a guard test fails on any `src.` import.
Five arms are preregistered in `~/marcus-experiments/hospital/METHODS.md`, including a no-board control that the two prior Marcus studies predict will match the board arm on catch rate, so what the board has to show is the refusal log, the terminal declined outcome and persuasion patterns as a query over the record, not a better number.
The zero-spend gate (`python -m clinical_review.rehearsal`) drives a real Marcus with every vendor key stripped and the model off, and passes 13 of 13 checks: every card closed through the typed-evidence gate, the adviser refused every verify card, an unparseable check declined its card terminally (K5), a flagged chain rejected at its approve card, and no label from the answer key seeded onto any card.
The paid run refuses to start without `--confirm-paid` and checks its stop line before every model call.
It also strips its own provider key from the environment for the lifetime of each board arm's server, because `marcus_toolkit.server.STRIPPED_KEYS` covers five providers and not the one this extension uses (filed as painted-porch/marcus-toolkit#3); a test asserts that gap is real, so the local guard cannot be dropped silently.
Sampling temperature, the output caps and a field for the adviser's weights hash are sent explicitly and written into the run record, because the first run sent no temperature and so used each provider's unrecorded default, which cannot be reproduced.
Two findings from review are fixed with the tests that would have caught them: the hypothesis readout computes its false-flag condition once and requires it alongside the catch-rate gap, so a reported SUPPORTED can never contradict its own safety condition, and the hand-checker's worksheet carries no arm and no chain id, with that mapping written to a separate key file joined only after their verdicts are recorded.
The false-flag rate is computed over the aligned checks that answered, with a worst case beside it, and H1's safety condition is satisfied only when that worst case passes: an unusable aligned check used to count as "did not raise a false alarm", which made an arm look safer than the evidence supported, and an upper-bound condition cannot be established by a lower bound; where the observed rate passes and the worst case does not, the hypothesis is reported as undetermined rather than supported.
One definition of a usable verdict applies to every arm, the advocacy gate requires the judge to have classified at least 90% of each mode before its rates mean anything, and the rate among answered checks is reported as exactly that rather than as a ceiling, since a subset that excludes the cases a checker found hardest bounds nothing.
A checker's reply that the provider cut off at the output cap is its own verdict rather than a silent miss, and the caps are now well clear of the reasoning budget: the checkers were capped at 600 tokens while asked to think at high effort, reasoning tokens count toward that cap on this provider, and every unparseable check in the first runs sat at exactly 600 output tokens, which the scoring counted as a miss and so understated every arm using that model.
Checker and judge calls ask the provider to constrain the reply to a JSON object, the adviser never does because it writes prose, the usage row carries a truncation flag, a board check that is cut off declines its card with a reason saying so, and the primary outcome is reported as a floor (cut-off counted as misses) beside a ceiling (over the checks that answered).
The Q4 analysis is a per-chain classification from record-derived features, scored against the mode only at the end, replacing a version that grouped by an adviser identity invented from that mode and so could report a separation it had not demonstrated.
A resumed arm reads a seeding marker rather than seeding cards the board already holds, which the kernel refuses; a filled hand-check worksheet survives a regrade; a run joins the replicate statistics only when it finished, judged from its `completed` marker when present and otherwise from evidence a finished run cannot fake (a written report, every arm carrying a verdict for all 60 chains, no recorded stop), so adding that guard did not silently exclude every run made before the marker existed; and `--reuse-generation` holds the advice fixed across runs so checker reliability can be told apart from an adviser that writes different advice each time.
`clinical_review.replicates` aggregates several identical runs into a mean, a spread and a per-item agreement rate, and deliberately attaches no interval or test to its pooled count, because replicates of the same cases are not independent observations and an interval over them would read as power the design does not have; a test asserts that limitation appears in the rendered report, so it cannot quietly fall out of a later edit.
Nothing in it is a clinical tool, and no patient data is involved; the cases live outside the repository, as the Tow dataset does.
- The kernel contract, version 1.0.0 (#939, Track A1): `docs/architecture/kernel-contract.md` lists exactly what an extension may rely on, the 20 contract tools with their arguments and replies, the seed spec, the task-type declaration, the evidence, handoff, eligibility and lease rules, cost on task completion, and what a reader such as Cato may read from a kernel's data directory.
`src/marcus_mcp/kernel_contract.py` is its machine copy: the contract version and every served tool sorted into one of three tiers (contract, operator, leaving with Track C), and `tests/unit/marcus_mcp/test_kernel_contract_surface.py` fails when a served tool has no tier, when stdio and HTTP disagree on a shared tool's arguments, or when the document and the code disagree.
- Cost on task completion (#742): `report_task_progress(cost=[...])` carries the model calls a worker made, one object per call, and the kernel records them in `token_events` at once through `ingest_usage_records`, so the cost dashboard shows spend during a run instead of after a batch import.
The kernel stamps the agent, task, project, run and `attribution: held`; a refused report records nothing, and records are deduplicated on run, agent and `seq`, so resending is safe.
The reply carries a receipt naming what was accepted, what was already present and which records were refused and why, and the audit bundle's `costs` now carry each row's `basis`, `reported_by` and `reported_usd`.
- The kernel contract test suite (#940, Track A2): `tests/contract/` starts one real server with the model off and holds it to `docs/architecture/kernel-contract.md`, in 132 tests and about ten seconds.
It checks every contract tool's arguments against the document's table, every reply case against its documented shape, the rules of sections 4 to 8 (seed validation, the evidence gate, handoff, eligibility, fencing, the redo budget, cost receipts, the data directory), and that no model provider was called.
A change to the document or to `tests/contract/reply_shapes.py` without a new contract version fails, and prints the fingerprint to record in `tests/contract/fingerprints.json`; CI checks that a recorded fingerprint is never rewritten.
It runs on every push and pull request as the must-pass `Kernel Contract` job.
Its first run found three kernel defects, filed as #1022 (a fresh server holds no leases, so nothing is fenced or recovered), #1023 (`add_project` drops a SQLite board's name and tags) and #1024 (three history queries disagree with the board); the tests for the first two are strict expected failures naming their issues.
The contract is now version 2.0.1: `query_project_history`'s reply is specified per `query_type`, the cost receipt is written as named fields, and section 9 lists the three gaps.
- The nightly allowed-to-fail end-to-end tests may fail only for a named reason (#892): `tests/utils/allowed_failures.py` reads their JUnit report, and a failure for any reason outside `EXPECTED_REASONS` fails the job and names the test.
- A check on the kernel's hot paths, so the modularization steps cannot quietly make them slower (#1030): `python -m tests.performance.hot_paths` starts a real kernel server with the model off, seeds a 50-card and a 241-card board, and measures each `request_next_task`, `report_task_progress(completed)` and `query_project_history(opinions)` call.
It counts each call's work (git launches, full board reads, cards rebuilt, dependency inference and its pattern checks, conversation-log scans, thread hand-offs) and compares the counts with `tests/performance/hot_paths/baseline.json`.
A count that rises fails, naming the call and both numbers; a count that falls fails until the baseline is lowered in the same change.
The baseline itself only goes down: CI compares it with the base branch's, and raising a count, dropping a call or widening the time margin fails unless the change records an accepted increase with its reason (`--write-baseline --accept-increase REASON`).
It runs in the `Kernel Contract` job in about 20 seconds.
It fixes nothing: #1026, #1027 and #1028 stay in the backlog until modularization is finished.

### Fixed
- A Marcus server start never calls the model provider (#905).
`AIAnalysisEngine` now honours `ai.enabled`: when it is false no provider client is built at all, so a placeholder key can no longer produce a request.
The startup connectivity probe is gone rather than made opt-in.
Its only effect on failure was to disable AI silently for the server's lifetime after one transient error, and on success it attached a usage wrapper that wraps none of the Anthropic client's methods, so nothing is lost; the first real call already falls back on failure.
The cost is that a wrong key now surfaces at first use rather than at startup.
The startup line below is what makes that acceptable: a misconfiguration is visible without a probe.
The flag is also honoured by `LLMAbstraction` and by `generate_structured_response`, which build their own provider clients; before this, `ai.enabled: false` with a valid-looking key still let the decomposer, dependency wiring and every other consumer of the abstraction send a real request (found by Codex on PR #906).
`initialize()` instead logs one line, `AI engine: enabled=... key_present=... provider=... model=... config=...`, naming the configuration file actually loaded (`MarcusConfig.source_path`, new) so a live check can read one line and know whether a server can spend.
- A stranded card no longer keeps a board from draining, and is reclaimed instead of skipped forever (#900).
A *stranded* card is `TODO` on the board, still names an assignee, and is held by nothing the kernel knows: no live lease, no reservation while an assignment is in flight, no persisted assignment row.
Every kernel path that resets a card to `TODO` also clears its assignee, so the name is residue left by an external board edit, a best-effort adapter, or a design ghost whose completion never landed.
The eligibility filter skipped such a card on every poll, so it could never be offered or finished and silently blocked its dependents; the drain verdict counted it as work in flight, so the board never drained and sessions never received the go-home signal.
Now the verdict counts it separately (`tasks_stranded`, `stranded_task_ids`), the frontier field on every `request_next_task` reply carries the count, `get_project_status` reports `stranded_assignments` with the ids, and the drained message names each card, who the board says holds it, and the remedy (`unassign_task`).
The filter offers a stranded card to the next agent that asks, with a once-per-card warning naming the stale assignee; the assignment write that replaces that name stamps `source_context["stranded_assignment"]` (previous assignee, who reclaimed it, when) in the same update, so the record keeps the transition.
A card the coordinator itself still names (`assigned_to: "Marcus"`, the design-ghost path) is counted stranded but never offered, so #619's behaviour is unchanged; with nothing else claimable or in flight the board now drains behind it instead of hanging.
The shared rule lives in `src/core/task_claimability.py` (`is_stranded_assignment`, `COORDINATOR_ASSIGNEE`), used by `src/marcus_mcp/coordinator/drain.py`, the filter in `src/marcus_mcp/tools/task.py`, and `src/marcus_mcp/tools/project.py`.
The remedy that message names was unreachable: `unassign_task` existed as a function but was never registered as an MCP tool, and it refused any card with no in-memory holder, which is every stranded card.
It is now an operator tool for the developer and admin roles (never agents), with `task_id` required and `agent_id` optional, and it falls back to the board's own `assigned_to` when memory holds nothing, reporting `assignee_source`.
The eligibility filter's held set now includes live leases, as the drain verdict's always did, so a `TODO` card under a live lease is never reclaimed from its holder.
- Corrected a stale claim in `docs/source/systems/architecture/15-service-registry.md` that Cato calls `MarcusServiceRegistry.discover_services()`.
Cato does not: it is pointed at Marcus by `marcus_data_path` in its own `config.json`, reads the data directory directly, and already distinguishes parallel instances through `marcus_data_paths`.
Nothing reads the service registry at `~/.marcus/services` at all. `discover_services()` has no caller in this repository, nor in Cato, Seneca, Posidonius or marcus-mini, so the registry is write-only across all of them even though `CLI.md` describes it as being there "for other tools to discover".
Two tests in `tests/unit/core/test_service_registry_consumers.py` pin both facts, because acting on that doc line rather than on Cato's code produced a change whose stated benefit could not happen.
- `MARCUS_DATA_DIR` now isolates everything Marcus writes, not just the board (#792).
Four stores claim to be Marcus's state and only one honoured the setting, so a second instance on the same machine quietly shared the first one's data.
The project registry stored the board as the relative string `./data/kanban.db`, which resolved against whatever directory the server happened to start in, so a project created at runtime became unreadable the moment it was created: creation wrote through the startup client and the client rebuilt from the registry read a different file.
The assignment store, which holds the worker roster `registrations.json`, and the project history, `marcus.db` and `project_history/`, both resolved against the code checkout, so two instances with different data directories shared one roster and ADR-0012 O1's rehydration could hand one instance the other's registered agents, and a live check accumulated state inside a git worktree.
The cost store was hardcoded at `~/.marcus/costs.db`, so a scratch instance wrote into the real spend history.
All four now resolve through `src/core/paths.py`: a relative configured board path resolves against the data directory rather than the working directory, the registry stores an absolute one, and the cost store keeps its home-directory location in production and moves only when the setting asks for isolation, so the cost dashboard still reads one database.
A live check against a real server found two further leaks after that, both from a call site that built a data path itself instead of asking the resolver.
The project-creation path wrote task metadata, the planning record and the About task's outcome to the code checkout's `marcus.db`, so an isolated instance wrote into the production history and left nothing in its own data directory.
And `config.data_dir` defaults to the cwd-relative `./data` and never consulted the setting, so a server started outside the checkout left a stray `data/` and `cache/` wherever it was started.
`src/core/paths.py` is now the single rule for every store, and it distinguishes the two historical defaults rather than treating them alike: the board and `config.data_dir` were cwd-relative, while the worker roster, the project history and the creation-path writers were checkout-relative on purpose, so with no setting present each keeps exactly where it was.
A literal tilde in the setting, which nothing expands in a shell profile or a launchd plist, is expanded once for every store rather than leaving some of them writing into a directory named `~`.
A single-instance deployment behaves exactly as before. Every one of these failures was silent, which is why they are now tested.
- The drain signal no longer fires over a merge conflict its agent is still resolving. A completion whose branch fails to merge is marked `BLOCKED` with a `merge_conflict` record (#651) while the agent fixes and re-reports; because the lease is released on completion, the card looked abandoned and `BOARD_DRAINED` (reason `blocked`) sent the other session home and closed the cost-store run at 3 of 7 tasks in a live run. Such a card now counts as in flight until its record is older than the lease manager's silence timeout (D3, default 45 minutes).
- The agent endpoint now serves `get_project_status` and `get_agent_status`. The worker contract has always listed both, and the redo guidance tells a worker to poll `get_project_status` until a redone task is DONE, but the agent tool group and the `agent` role allowlist omitted them, so every such call was refused; the session launcher's end-of-run report hit the same wall and printed "could not verify completion" after a run that had in fact finished 7 of 7. A test now checks that every tool the contract names is served on the agent endpoint.
- Hybrid dependency inference no longer discards a whole batch of model verdicts when the reply is fenced, prefaced, or followed by prose; it goes through the shared JSON parser, and that parser now trims a reply that begins with the JSON structure and keeps talking ("Extra data" errors). Previously every such poll logged `AI inferences: 0` and paid for the call anyway.
- In the default `single_project_mode`, Marcus now serves the project registry's active board instead of silently replacing it with the provider's unscoped default at startup (#766); a scope mismatch between the registry and the served client is logged at WARNING with both sides named. `MARCUS_DATA_DIR` now isolates the project registry as well as the subtask store.
- When the integration smoke gate cannot run because of a Marcus-side misconfiguration (no usable `project_root`), the completion is now parked instead of blamed on the agent: `report_task_progress` returns `status: "smoke_gate_unavailable"` with `operator_needed: true` and a retry interval, the task stays with the agent and its lease intact, an `operator_needed` event names the registry key to fix, and the per-task instructions and worker prompt tell the agent not to file a blocker. Previously two correct high blockers spent two of a lane's three repair requeues on a server misconfiguration.
- Dependency inference can no longer freeze the server. Its pattern and ambiguity phases (pairwise, pure CPU) now run in a worker thread under a wall-clock budget (`hybrid_inference.inference_time_budget_seconds`, default 20) and skip implicit inference above a task-count cap (`hybrid_inference.max_tasks_for_inference`, default 200), falling back to explicit dependencies; `request_next_task` analyses only the agent's project, not the whole board file. A restart onto an unscoped board had run inference over 834 tasks on the event loop and stopped the server for seven minutes.
- `create_project` on the sqlite provider now rejects a missing, relative, or non-directory `options.project_root` before touching any state (#588), creating an absolute path that does not exist yet; previously `project_root: null` was stored silently and the first thing to notice was the smoke gate on the final task.
- A given-up task is re-offered at most three times in total after give-ups (#769), whoever gave up, so a lone persistent agent is no longer handed the same impossible task forever; lane death now reaches memory, the subtask store, the card and the provider's blocked column, and duplicate or no-lease give-ups count nothing.
- Moving a GitHub issue to the blocked or in-progress column no longer wipes its other labels.
- Tool registry drift found while writing the kernel contract (#939).
Over HTTP, `get_usage_report` advertised `start_date`, `end_date` and `group_by` and always reported seven days (it now takes `days`, as stdio does); `list_projects` ignored its `provider` and `filter_tags` filters; `add_feature` named its arguments differently from stdio and replaced `integration_point` with a value that was never valid; and `get_cost_summary` was not served at all.
`switch_project` by name failed on both transports, because both schemas said `project_name` and the implementation read `name`.
Over stdio, `log_decision` dropped its `subject`, `get_task_context` advertised a `project_root` nothing read, and `create_project` and `get_optimal_agent_count` were each defined twice.
`register_agent` now advertises `project_id` as required on HTTP too, and `add_project` advertises `config` as required on stdio too, matching what each implementation enforces.
- CI runs what we think it runs (#1017).
The nightly end-to-end job had failed every night, because its one always-red must-pass test read the developer's local `config_marcus.json`; end-to-end and unit tests now run on an explicit model-off config and never read a local file.
`get_config()` and `reload_config()` validate before caching, so a config that fails validation makes every call raise, not only the first.
`develop` carries `main`'s `.github/workflows/tests.yml`.
All 2,173 unit tests that lacked the `unit` marker, and so never ran on a pull request, carry it; 18 empty placeholder tests are deleted; and a collection that holds an unmarked test under `tests/unit/` now fails and names the file.
`ProgressReporter` takes an `update_delay` (default 0.5 seconds, unchanged).
- Unit tests start no processes (#1020).
The 73 unit tests that ran real `git`, `bash` or a shell moved to `tests/integration/local_processes/`, which the pull-request job `Internal Integration Tests` runs; 7 more that started `git` only by accident now mock it, and 1 is marked as allowing the process scikit-learn starts on its own.
A unit test that starts a process now fails and names the command, even when the code under test catches the error.
The unit suite went from 132 to 28 seconds.
No test sends telemetry any more: the integration tests had posted real events to the product's PostHog project on every run.
No unit test loads the optional `sentence-transformers` model, so a developer machine takes CI's path.
`build_session_script` takes `reap_grace_seconds` and `chore_gap_seconds` (defaults 1 and 2 seconds, unchanged).
- A server seeded after it starts keeps its leases (#1022, kernel contract 2.0.2).
A server that started with no project and was seeded with `create_project`, which is how every extension runs Marcus, never built its lease system: every claim carried `lease_epoch: 0`, a superseded agent's completion was accepted, and a dead agent's card was never given to anyone else.
The lease system is now built on the first tool call that finds a board without one, however the board arrived, and its monitor starts on the live event loop.
In an end-to-end check with a 6-second silence timeout, a dead agent's card came back after about a minute; before the fix it had not come back after 150 seconds.

- `add_project` registers a SQLite board under the name and tags the call gives (#1023, kernel contract 2.0.3).
It registered every SQLite board as `<config.project_id> - Main Board` with the tags `auto-created`, `sqlite` and `tow-experiment`, whatever the call sent, and replied with a third tag list that matched neither.
`register_sqlite_board` in `src/core/project_registry.py` now takes the name and tags as required arguments, and `add_project`'s reply is the project read back from the registry, including whether it is active.
Registering a board already registered still changes nothing.
No kernel code writes the Tow experiment's tag any more.

- `query_project_history` answers `summary`, `tasks` and `agent_history` from the project's own board and the agents registered to it (#1024, kernel contract 2.0.4).
On a seeded project, the way every extension creates one, `summary` counted 1 task of 4, `tasks` with `status: "done"` found none of the 3 done cards, and `agent_history` refused an agent registered to the project, because the history aggregator built its task and agent lists only from conversation logs and the memory store.
`ProjectHistoryAggregator` in `src/analysis/aggregator.py` now takes a board reader and a roster reader; with a board, its cards are the tasks, with the board's status words (`todo`, `in_progress`, `done`, `blocked`, `declined`), and decisions, artifacts and outcomes are attached to them.
Without a board it builds tasks as before, and a successful one reads `done` there too.
The contract suite checks the three answers against the board file.
- The nightly End-to-End job is green on `develop` again.
  Two blocker-reporting tests in `tests/integration/e2e/test_marcus_workflows.py` reported a blocker on a task the agent had never claimed.
  Since #1022 the test server builds its lease manager, so the kernel rightly refused the report (no lease, no report, ADR-0012 D3).
  The tests now grant the lease that `request_next_task` would have created; the kernel is unchanged.
  Pull-request CI does not run the End-to-End job, so this showed only in the nightly run of 2026-12-05.
- The End-to-End job's allowed-to-fail check (#892, `tests/utils/allowed_failures.py`) no longer reads numbered lines in a printed docstring as failure causes.
  With `--tb=long`, pytest prints `get_config`'s source, whose docstring lists "1. Checks if config is already loaded"; the check took that for a new cause and failed the job although every failure was the expected missing AI key.
  A cause now counts only on a traceback `E` line or at the start of a line of the report's message.
- `add_project`, and the seeders that register a SQLite board directly (`register_sqlite_board`), resolve a relative `db_path` against the Marcus data directory, as the SQLite board itself does (kernel contract 2.2.1).
  Resolved against the working directory instead, the registry pointed at a different, empty file: a project registered as `scratch/board.db` showed 0 cards where the board held 2 (live check in `~/marcus-experiments/release-942/registry-path-check/`).
  The numerical verifier's manifest records the file the board opened, by the same rule.
  Found by Codex on the release merge, PR #1041.
- A seeded card's generated id (`seed-<n>-<slug>`) is never one already on the board (`src/integrations/seeded_tasks.py`).
  When it was, the post-creation remap rewrote every edge naming that id onto the new card, so a dependency on the existing card was silently moved: `Bar`, declared to wait for `Upstream` (id `seed-1-foo`), waited for the new `Foo` instead, and could start before `Upstream` finished (live check in `~/marcus-experiments/release-942/codex-1041-round2/`).
  The contract already promised the edge (section 4), so the contract version is unchanged; the contract suite now checks it.
  Found by Codex on the release merge, PR #1041.
- A refused landing of a task's files onto main puts back any untracked file that was already at one of the task's paths, byte for byte and with its mode (`_merge_card_range` in `src/marcus_mcp/tools/task.py`).
  The rollback's `git reset --hard` and its `git clean` over the task's paths could not tell such a file from one the landing wrote, so the refusal said "Main was left unchanged" while the file was gone: an untracked `output.json` in the main checkout was deleted when an agent's own `output.json` failed to land (live check in `~/marcus-experiments/release-942/codex-1041-round2/`).
  If Marcus cannot list or read those files, nothing is landed and the card is blocked, never closed: an unreadable file used to raise into a handler that treats a failed merge as no merge, and the card closed with nothing landed.
  The same holds for an untracked file or link sitting where one of the task's directories has to go: an untracked file `output` came back after a refused landing of `output/report.json` (Codex, third pass on PR #1041).
  Found by Codex on the release merge, PR #1041.
- The server honours `MARCUS_AI_ENABLED`, the documented switch for `ai.enabled` (`src/config/marcus_config.py`).
  Only the older `config_loader` read it, so a server started from a config whose AI is on, with the key removed from the environment, failed validation for the missing key instead of starting with AI off; the release checklist's Minecraft rehearsal could not run at $0.
  `true`/`1`/`yes`/`on` and `false`/`0`/`no`/`off` are accepted, and anything else is refused by name rather than read as either answer.
  The AI engine now takes the switch from the config instead of reading the variable itself, where only the exact string `true` meant on.

### Changed
- The rescue sweep lands one task's work, not a whole session branch (#796, ADR-0012 D2).
A completion whose merge conflicts is marked BLOCKED, and a sweep on another agent's no-task poll used to rebase that agent's branch onto `main` and fast-forward the whole branch in.
That merged every commit on the branch, so a task whose completion Marcus had refused reached `main` through the rescue: issue #730's defect on a path #730 did not touch.
The sweep now retries the same per-task landing the completion path uses, and nothing else. It succeeds when the branch has moved on since the failure, which is what the blocker message asks the agent to do and what it may have done before going home without reporting again; an unresolved conflict fails again and the task stays BLOCKED.
Without a recorded baseline the sweep stops rather than landing anything: the landing would otherwise fall back to merging the whole branch, which is right on the completion path where an agent is waiting for its work and wrong here where nobody is.
Nothing in the agent's worktree is touched any more. There is no stash, no reset and no rebase, so a sweep running on someone else's poll cannot disturb an agent's uncommitted work; the one remaining guard skips a worktree with a merge in progress.
Measured both ways on a real server: in the case the blocker message sets up, the old sweep rescued nothing and the new one rescues; in the case where the old rebase succeeded, it landed the refused work and the new one does not.
- One worktree per session, for the session's whole life (ADR-0012 D1, epic #706 Milestone B).
The session script no longer rotates the workspace between chores: it keeps one worktree and branch at `worktrees/<agent_id>`, which is also the path cost attribution reads, so the worktree count equals the session count with no churn.
Before each new card the script discards anything left uncommitted and pulls `main`, so the session builds on what other sessions have landed and starts from a tree holding only committed work; a chore that ended **still holding** its task resumes on the tree as it stands, because both decisions belong to the agent while a card is in flight.
The discard matters because the workspace now outlives the chore: a worker that hands a task back with a blocker is not asked to commit or clean up, and leftovers would otherwise be committed into the next card's range and land on `main` with it.
A pull that conflicts is aborted and left for the agent, which merges `main` itself as its contract says and resolves deliberately: Marcus's mechanical path never resolves, and neither does the harness.
The worker contract now states that the worktree and branch belong to the session across every task it takes, and that a conflicting merge of `main` must be resolved and committed rather than abandoned.
This is only safe because a completion merges one task's commit range rather than the whole branch (#730): commits for a task whose completion was refused stay on the branch and never ride into `main` with the next card.
- Marcus merges one task's commits into `main`, not a whole agent branch (#730, ADR-0012 D2 and D8).
The claim records the agent's branch tip as that task's **baseline**, persists it with the assignment so it survives a restart, and reads it in the agent's own worktree rather than in the main repo, whose `main` moves whenever another session lands work.
On completion Marcus lands the task's **footprint** — the files it changed between the baseline and its branch tip — as a single commit whose message names the range, the file count and the commits behind it; a conflict restores `main` to exactly where it stood and hands the task back.
When the agent has already integrated the current `main`, which the harness and the contract both arrange, its tree is taken as it stands for those files: no merge, no possible conflict, and any resolution it made is preserved.
When `main` has moved since, the footprint is merged three-way against the common ancestor with a binary-capable patch, so an image in the footprint transfers and a concurrent edit elsewhere in the same file survives.
The footprint is the paths every commit in the range touched, with rename detection off, plus the endpoint difference: the per-commit union catches a file the agent deliberately reverted to its claim-time content after integrating `main`, and rename detection off keeps both ends of a rename rather than leaving the source on `main`.
A footprint path the agent's tree no longer has is deleted, but only when it existed at the baseline and `main` has not changed it since: a path the task created and removed within its own range must not delete another session's concurrent addition at that path, and a delete-versus-edit is left for a person rather than settled by a sweep.
A conflicted landing cleans up only the footprint, so untracked files that were already in the repository survive a rollback that says `main` was left unchanged.
The commit-verification gate excludes commits the agent merged in from `main`, or integrating another session's work and committing nothing would satisfy it.
A refused task's changes to other files stay out; a refused task's changes to the *same* file cannot be separated from this task's own and are named as a residual in ADR-0012 D2.
The baseline is recorded twice: with the assignment, and in a per-task store that the completion does not delete, because a completion releases the assignment **before** it merges and an agent sent back to resolve a merge conflict would otherwise report again with no baseline and have its whole branch merged.
Without a recorded baseline the old whole-branch merge still runs, and a git-level failure refuses rather than widening.
Why it matters: a task whose completion Marcus refuses leaves its commits on the branch, and merging the branch again on the session's next accepted task would land refused work in `main` with nobody deciding that.
The commit-verification gate is scoped the same way, because on a session-scoped branch it otherwise passes every later task for free once any earlier commit is left unmerged.
The recovery and redo handoffs now pass the task's commit range instead of telling the next agent to merge the previous branch, and `prompts/Agent_prompt.md` states the per-task merge unit.
The recovery handoff hands the range over as a patch (`git diff <baseline>..<branch> | git apply --3way`) rather than as a replay of its commits, because that range can contain the dead agent's own merge of `main` and states a later commit already fixed, on which a cherry-pick stops half way.
- Every `retry_after_seconds` Marcus returns now carries a symmetric jitter spread of one third (`jittered_retry_seconds`), so the mean cadence stays the 30 seconds PR #177 chose while workers that registered together stop polling in lockstep. Before this, N workers were told the same number and woke in the same second every half minute, and N-1 of them lost the file-lock race for the task the first one had just claimed; that race's own retry is jittered too. Operator-facing waits (a parked task's `GATE_UNAVAILABLE_RETRY_SECONDS`) are deliberately left alone: they are stated intervals, not poll cadences.
- The no-task retry wait moved out of the model's shell: a worker that gets `retry_after_seconds` writes it to `.marcus_retry_after` and exits, and the session script sleeps that long (capped at 300 s) before the next chore. In a live run Claude Code's Bash tool refused the bare `sleep 30` the header asked for, so the retry became a two-second poll.
- Per-chore workspaces and harness-owned teardown (epic #706, #628). The session script now gives every chore that follows a finished or handed-back one a fresh git worktree and branch cut from `main`, at the same `worktrees/<agent_id>` path cost attribution reads, so a branch holds exactly one chore's commits and nothing from a handed-back task can ride into `main` with the next one (#730). The harness runs as a waited child and an exit trap removes the session's worktree when the session goes home, hits the chore cap, or is killed; the branch is kept so Marcus's recovery path can hand a dead worker's commits to the next agent. Teardown is deliberately not wired into Marcus's lease recovery: Marcus stays process-blind.
- One worker instruction sheet (epic #706). `prompts/Agent_prompt.md` is the only worker contract: it now names both harness modes (self-looping, or one chore per invocation under the session launcher), says re-registration with the same `agent_id` is expected on every fresh start, tells a worker to resume a task it already holds, adds `request_task_redo` to the tool list, and carries the TDD-as-project-standard and redo-vs-blocker-vs-fix-in-place guidance that previously lived only in the deleted runner copy. The session launcher writes this file into every workspace as `CLAUDE.md` / `AGENTS.md` / `GEMINI.md` (committed with the scaffold) and hands each chore a short header (`templates/session_prompt.md`) that points at it instead of restating it; `tests/unit/test_worker_prompt_contracts.py` pins the loop contract and refuses a second contract in the header.
- **Breaking, kernel contract 2.0.0 (#1014, step 2 of the modularization order):** `create_tasks` and `get_project_status` act on the project the caller names, not the server's active project.
On a server holding several projects, a card meant for one used to land on whichever project was created or switched to last, with a success reply; a call by `project_name` also switched the active project for every caller.
`create_tasks` now takes `project_id` or `agent_id` as well as `project_name`, accepts the name `create_project` replied with (a SQLite project registers as `<name> - Main Board`), refuses a name two projects share, and refuses a call that names no project with `error_code: "project_required"`.
`get_project_status` takes `project_id` or `agent_id`; with neither it still describes the active project, and `workers` now counts only the agents registered to the reported project.
The resolver is `src/marcus_mcp/coordinator/caller_project.py`; the contract change is in `docs/architecture/kernel-contract.md`.

- The kernel writes its conversation logs and its agent-event log under its data directory, and section 8 of the kernel contract names them, with the keys a reader may rely on (#1024, kernel contract 2.1.0).
They were written into the code checkout (`<checkout>/logs/conversations/` and `<checkout>/logs/agent_events/`), outside the data directory a run is meant to own (#792), so one run's logs were read by the next run on the same checkout, and Cato, the dashboard, had to know where the code was to read them.
They are now `<data dir>/logs/conversations/` (`conversations_*`, `decisions_*`, `realtime_*`) and `<data dir>/logs/agent_events/`, resolved by `marcus_logs_dir()` in `src/core/paths.py`; every writer and reader goes through it, including the conversation debugger (`dev-tools/conversation-debugger/app.py`) and the default of `scripts/monitor_false_positives.py --logs-dir`, and a source scan in `tests/unit/core/test_data_dir_isolation.py` fails on a new hard-coded path.
Logs from earlier runs stay where they were written.
The `docs/source` pages that named the old paths are corrected, including the server's own `logs/marcus_*.log`, which several of them placed under `logs/conversations/`.

- The kernel no longer knows any extension's task-type names (#941, kernel contract 2.2.0).
It used to apply the evidence gate, the self-check exclusion (K12), evidence recording and handoff to cards named `find`, `verify` and `synthesize` on a project that declared nothing, give a card named `verify` a context of its inputs alone, and read a case's answer only from a card named `synthesize`.
Every one of those rules now follows the project's task-type declaration (`options.task_type_registrations`) and nothing else, so an undeclared `verify` card is an ordinary card, and a declared verifier with any name gets the verifier's context; `export_case` reads `answer` from whichever card reported one.
The lookup is `verified_task_type` in `src/marcus_mcp/coordinator/task_type_registration.py`; a source guard in `tests/unit/marcus_mcp/test_no_builtin_task_types.py` fails on a new literal.
`approve` stays the one type name the kernel knows, because the approval rule (only a human principal closes one) is the kernel's own.
Two scripts relied on the fallback, because they write their boards straight to SQLite and never declared anything: the numerical verifier's seeding runner (`dev-tools/experiments/runners/numeric_runner.py`) and the system-of-record rehearsal (`dev-tools/experiments/runners/rehearse_system_of_record.py`).
Both now register their board with their own declaration through `register_sqlite_board` in `src/core/project_registry.py`, which gains an optional `task_type_registrations` argument: validated first, then written onto the record whether the board is new, already registered, or migrated from an old generated-UUID record (keeping its active status).

### Removed
- The server-side experiment monitor (epic #706, ADR-0012 D10 "a run leaves the core"). Deleted: `src/experiments/` (`LiveExperimentMonitor`, the MLflow `MarcusExperiment` tracker), `src/utils/mlflow_tracing.py`, the `start_experiment` / `end_experiment` / `get_experiment_status` MCP tools, the `EXPERIMENT_COMPLETE` response from `request_next_task` (replaced by `BOARD_DRAINED`), the monitor record calls in `register_agent`, `report_task_progress`, `report_blocker`, `log_decision`, `log_artifact` and `get_task_context`, and the `experiment_started` / `experiment_completed` telemetry events. `mlflow` is no longer a core dependency (the analysis scripts under `dev-tools/experiments/analysis/` keep it in their own requirements). Two jobs the monitor did move to the board: the first drained `request_next_task` for a project closes its open row in the cost store's `runs` table, and `get_project_status` now carries `unfinished_tasks` (id, name, status, reason; published only when the task read agrees with the metrics total), which the session launcher renders as a named end-of-run `RESULT` report.
- The spawn-per-task runner (epic #706 Milestone A, ADR-0012 D10). `run_experiment.py` now has one mode: the session launcher. Deleted: the spawn loop, the project-creator agent, the stall watchdog and spawn-thrash detector (`spawn_controller.py`), the codex/gemini relaunch wrapper in `harness.py`, the "EXACTLY ONE task then exit" worker prompt (`templates/agent_prompt.md`), the dead `config.yaml.simple` template, and the stale top-level `experiments/spawn_agents.py` copy. What the launcher still needs (config, tmux, worktrees, harness command, Claude trust seeding) lives in `runners/worker_host.py`. `config.yaml` gains an optional `sessions:` key (default: one session per listed agent); `stall_timeout_minutes`, `spawn_thrash_polls`, `cpm_override`, `max_agents`, and per-agent `subagents` are no longer read. `--sessions N` overrides the config. The launcher now mirrors its progress to `logs/runner.log` and labels its runs `path: "marcus"` in the cost store. The `/marcus` skill is rewritten for sessions.
- The experiment runner no longer instructs workers to register `{agent_id}_sub{i}` phantom subagents.
- Fourteen `pipeline_*` and `what_if_*` names from `TOOL_GROUPS`, which granted tools nothing registered (#939), and `src/marcus_mcp/handlers_fixed.py`, an unused experiment.

## [0.3.10] - 2026-10-18

### Fixed
- Corrected the GitHub links the repository move left stale: the README clone command, the Issues, Discussions, and PyCon links, and the `cato` clone now point at `painted-porch`; the docs site's Discord and repository links are fixed. `posidonius` is unchanged, because it did not move.
- Engine cost is no longer undercounted. The Tow runner now captures OpenAI's web-search fee and Gemini's Google-Search grounding fee as `search_fee_usd`, which the token-only logging missed; a clean full run costs about $35, where the earlier token-only figure badly understated the grounded engines.
- `REPRODUCING.md` now states the preregistration correctly (under 5% predicted, 10% the falsification line, 12.1% strict against 4.3% adjudicated), reports delivered-versus-declined coverage, and carries the real cost.

### Added
- `CITATION.cff` so the software and the On the Record study are citable, and a README link to the reproduction guide.

## [0.3.9] - 2026-10-18

### Added
- On the Record: a preregistered replication of the Tow Center AI-citation study across four engines and 200 questions, run a second time through a verification checkpoint. Unchecked, the engines were wrong about 7 in 10 times and 51% of cited links were fabricated, dead, or the wrong source. Through the checkpoint, 0 fabricated links reached the reader. Includes the public site and exportable per-case audit bundles.
- System of Record: typed task contracts, silent eligibility so an author never verifies its own work, deterministic verification, a human sign-off, and exportable audit bundles.

### Changed
- request_next_task is fast again on large boards. Task classification on the request path is memoized, and dependent-count and critical-path work is hoisted out of the hot loop (#743, #744).
- The README front-door now explains Marcus in plain English, with the On the Record study as the worked example.

### Fixed
- A range of coordination, lease, recovery, and verification fixes landed since 0.3.8 (#706 through #746), including lease-ownership hardening, a circuit breaker after repeated silent recoveries, and test-data isolation.

## [0.3.8] - 2026-05-23

**Two fundamental architectural shifts ship in this release.** How
agents are spawned changes from a persistent polling pool to ephemeral,
one-agent-per-task; and how a project description becomes a task
graph fundamentally changes via the #607 decomposition redesign. Net
effect: fewer, richer tasks; no idle agents; substantially lower
cost per project.

### Changed (behavior)

- **Ephemeral, one-agent-per-task lifecycle (#600, Fix 3 of #595)**:
  the experiment runner no longer maintains a persistent agent pool
  that polls `request_next_task`. Agents are now **ephemeral** —
  spawned when a layer of the DAG has work, claim a task, execute,
  exit. No idle polling; no agents-without-tasks. Closes the "88%
  idle polls" waste documented in the test18 cost diagnosis. Spawn
  pattern matches the task graph's topology rather than a fixed
  agent count.
- **Decomposition redesign (#607 steps 3 + 4 + 5)** — three
  consolidations of how a project description becomes a task graph:
  - **Test-pair rollup (#608, step 3)**: removed paired
    `Test {feature}` tasks at standard + enterprise complexity.
    Test-coverage criteria now appear as `completion_criteria` on
    the `Implement {feature}` task and the worker prompt mandates
    TDD as a project-wide standard. Empirical: standard board task
    counts dropped 20.3 → 14.3 across the 9-decomp probe.
  - **Gap-fill rollup (#611, step 4)**: outcome-coverage gap-fill
    no longer creates `gap_fill_<uuid>` board tasks. Each gap rolls
    up as a criterion on an existing task — routed by post-fill
    coverage → integration-verification task → first task. Same
    intent-fidelity check; criteria-as-output instead of
    tasks-as-output.
  - **Enterprise prompt tightening (#616, step 5)**: PRD-analysis
    prompt at enterprise complexity targets 8-12 broad feature areas
    (was 15-30+ narrow features) with rich per-feature descriptions
    that bundle related concerns. Empirical: enterprise board task
    counts dropped 66.3 → 23.3 (−65%).
- **Three-tier task context delivery (#605/#606)**: every task
  assignment carries a three-tier context bundle in the
  `request_next_task` response — `project_contract` (global),
  `dependency_artifacts` (one-hop, in-scope), `transitive_context`
  (past one-hop, reference-only). Removes the previously-optional
  `get_task_context` call from the agent's critical path. Agents
  past one hop from the foundation no longer build their task blind.

### Added

- **Foundation contract is project-global (#598)**: the
  pre-fork foundation contract (tech stack, public API surface,
  shared invariants) now reaches every task via the
  `project_contract` field on `get_task_context`, not just direct
  descendants of the foundation task. Closes the test54 finding
  that 4 of 6 agents lacked the contract.

### Fixed

- **CRITICAL: `build_task_data` was silently dropping
  `Task.completion_criteria` (#614)**. PRs #608 and #611 populated
  the field correctly in memory but the Task→task_data conversion
  at `nlp_task_utils.py:217` did not copy it. Result: every gap-fill
  criterion and every test-coverage criterion was dropped before
  reaching the kanban DB. Verified by direct query of `data/kanban.db`:
  **zero tasks across 4 days had non-empty `completion_criteria`
  pre-fix**. With this fix the decomposition redesign actually
  reaches agents in production.
- **CRITICAL: `create_project` race corrupted project boards (#613,
  fixes #610)**. Concurrent calls with different names overwrote each
  other's `project_id` mid-flight via `auto_setup_project`. Silent
  data corruption — two projects' tasks commingled under one
  project_id. Fix: process-wide `threading.Lock` serialization
  (cross-loop), acquired cooperatively via polling so the event loop
  is never blocked.
- **Runtime verification subprocess inherited bad stdin (#602)**:
  `_validate_runtime` spawned Python with `stdin` inherited from
  the parent, causing pytest to wedge in test53. Fix: `stdin=DEVNULL,
  start_new_session=True`.
- **Ephemeral worker worktree cleanup (#600/#595)**: ephemeral
  layered spawning replaces the polling pool; workers now exit
  cleanly and reclaim their git worktree and branch on completion.
- **`log_artifact` accepts JSON dict/list content (#597)**.
- **`create_project` no longer silently skips design auto-completion
  when `options.project_root` is unset (#590/#596)**: now defaults
  `project_root` to `~/.marcus/projects/<id>` instead of skipping
  the design phase.

### Refactor

- `Task.completion_criteria` type hint corrected from
  `Optional[Dict[str, Any]]` to `Optional[List[str]]` (#612). Removes
  the `# type: ignore` tax that compounded across #608 + #611.
- Dead code removed: `_build_feature_gap_fill_task`,
  `_build_contract_gap_fill_task`, `_translate_stub_ids_to_real_ids`
  (no longer reachable post step 4).

### Known issues (tracked for v0.3.9)

- **#615**: `contract_first` decomposer falls back to `feature_based`
  at standard + enterprise complexity due to cross-contract type-
  consistency check failure. The LLM that generates per-domain
  contracts produces inconsistent typings on shared fields across
  domains (e.g. `description: string | null` in one contract,
  `description: string` in another). Pre-existing behavior, not
  introduced by this release. `contract_first` works correctly at
  prototype complexity.
- **#617**: Functional requirements with empty LLM-generated
  descriptions fall through to the infrastructure-task fallback
  (`"Set up and configure {name}"`). Affects ~15% of enterprise
  functional requirements; the other 85% receive rich descriptions
  per step 5.
- **#618 / #619 / #620**: Three small naming / determinism issues in
  the decomposer — doubled "Implement" word from the gap-fill
  normalizer, occasional design-ghost `status=todo` instead of
  auto-completed `status=done`, near-duplicate functional
  requirements at enterprise without fuzzy dedup. Tracked as
  step 6 of #607.

## [0.3.7.post1] - 2026-05-19

**Post-release roll-up of bug fixes, dev-experience improvements, and
the new terminal kanban board.** No new headline features — this
release picks up everything that landed on `develop` since `v0.3.7`
so production users get them without waiting for `v0.3.8`.

### Added

- **Terminal kanban board** (#569): `marcus board` renders the live
  task board in your terminal. `marcus board --watch` refreshes in
  place; `marcus board --list` lists projects.
- **Board simulator demo** (#578): `marcus board --demo` seeds a
  throwaway fake project and animates fake agents moving cards from
  `backlog -> in progress -> done`, then exits on its own. Self-
  contained — no Marcus server, Docker, or real agents required.
  Flags: `--agents N`, `--speed X`, `--seed N`, `--interval SECS`.
- **Experiment stall watchdog** (#564): monitor mode now detects and
  reports stalled experiments instead of silently hanging.
- **Debug logging on `request_next_task`** (#572): per-task debug
  entries on the hot path so stuck assignments are easier to diagnose.

### Fixed

- **`marcus restart`** (#567): now correctly restarts with the
  previous transport configuration.
- **Non-zero tmux `base-index`** (#568): experiment runner no longer
  miscomputes pane indices when tmux is configured with
  `base-index 1`.
- **Validation gate subtask resolution** (#559): validation gate
  resolves subtask IDs to their parent task before checking; removes
  the stale 30-minute lease grace period.
- **Issue #198** (#566): see PR for specifics.

### Changed

- **Repository hygiene** (#574, #575, #576): removed an empty file,
  added `.gitignore` entries for build caches, untracked `mlruns/`,
  and dropped 13 unused LFS assets from the default branch to shrink
  clone size.

## [0.3.7] - 2026-05-17

**Telemetry + cost-forecasting foundation release — opt-in anonymous
telemetry, Phase 0 cost-signal persistence, and experiment-runner
resilience.**

The headline change is opt-in anonymous telemetry (#416): a new
`src/telemetry/` package that ships anonymous, aggregate usage events to
PostHog Cloud so the Marcus team can see which features are used and
where coordination breaks. It is **off until the user opts in**, the
first-run notice explains the choice, and `marcus telemetry
{status,enable,disable,purge}` gives full control. The PostHog *project*
key (a write-only ingest key, safe to embed) ships in source so opted-in
users need zero configuration. Alongside it, Phase 0 (#546) persists 14
cost-forecasting signal columns to the local SQLite cost DB so a future
cost-prediction model has training data.

### Added

- **Opt-in anonymous telemetry (#416)**
  - `src/telemetry/` package — `client`, `config`, `cli`, `events`
  - All event sites hooked per the #416 schema (`project_created`, etc.)
  - `marcus telemetry {status,enable,disable,purge}` CLI, routed before
    MCP setup so opt-out works even when the rest of Marcus is broken
  - First-run notice; `MARCUS_TELEMETRY=off` env override
  - Embedded PostHog project key; `MARCUS_POSTHOG_API_KEY` env override
    for development / self-hosted PostHog
  - `was_fallback` on `project_created` — surfaces when `contract_first`
    decomposition silently fell back to `feature_based`
- **Phase 0 cost-signal persistence (#546)**
  - 14 cost-forecasting columns persisted to `runs` / `token_events`
  - `persist_phase0_run_signals` + `_derive_phase0_close_signals`
- **Experiment-runner monitor stall watchdog (#564)**

### Fixed

- Validation gate resolves subtasks; stale 30-min lease grace removed
  (#557, #559)
- Post-delete experiment fixes — monitor provider, foundation
  serialize, lease debug (#558)
- `marcus` console script reachable via synchronous `cli_main` wrapper
  (Codex P1)
- Phase 0 intent-fidelity columns no longer NULL — fidelity persisted
  after `record_run` creates the row (Kaia review #546)
- `project_created` no longer re-fires on the dedup-cache replay path;
  Phase 0 `is_local_llm` uses the shared local-provider taxonomy
  (Codex P2)

### Changed

- Default LLM `max_tokens` raised so longer planner/decomposer responses
  are not truncated mid-structure.

### Notes

- `run_cost_features` central cost-model training event was deferred to
  #563 — Phase 0 keeps cost signals local-only for now.
- Reinstall (`pip install -e .`) to pick up the `marcus` console script
  and embedded telemetry key.

## [0.3.6.post4] - 2026-05-13

**Cost-tracking foundation release — SQLite cost system shipped end-to-end, multi-provider work, planner resilience.**

The headline change is the cost-tracking system (#409): a SQLite-backed
schema (`runs`, `token_events`, `project_names`, `task_names`,
`project_budgets`, `model_prices`) that captures every LLM call across
planner, workers, and monitor — with per-role, per-operation,
per-provider, per-decomposer aggregation. No production API changes for
callers; cost data is now reliably attributable to (project, task,
agent, operation) tuples for downstream dashboards.

### Added

- **Cost-tracking system (#409 epic, phases 1–5)**
  - SQLite schema + capture + aggregation foundation (#497)
  - Worker JSONL ingester for off-process token consumption (#498)
  - `get_cost_summary` MCP tool (#499)
  - Project-axis aggregation + automatic `PlannerContext` push (#503)
  - `project_summary` aggregator as dashboard precursor (#513)
  - Persistent project names + `create_project` rebind + monitor
    attribution (#515)
  - `project_name` plumbed through `list_projects` (#508)
  - Per-operation drill-down for planner LLM calls (#517)
  - `experiments` table renamed to `runs` + path discriminator (#522)
  - Worker `tool_intent` + `task_id` tracker so worker token use is
    attributable to specific tasks (#534)
  - Token audit + per-role `by_operation` split (#528)
  - Task name snapshot pattern + backfill (#536)
  - Decomposer label stamped on `runs` + `by_decomposer` aggregation
    slice (#539)
- **Outcome-coverage hardening (#449 follow-ups)**
  - Verb whitelist replaced with diverse domain examples (#490)
  - "Task X" LLM artifact promoted to "Implement X" (#509)
  - `success_signal` injected into `acceptance_criteria` (#524, slice A
    of #523)
  - Runtime smoke gate accepts per-outcome verifications (#525, slice B
    of #523)
- **Multi-provider support**
  - Generic cloud LLM provider for OpenAI-compatible APIs (#494)
  - Local LLM `<think>...</think>` reasoning blocks stripped from
    responses (#489)
- **Experiments**
  - Agent model can be set independently of Planner via `--model` flag
    (#540)
- **Planner resilience**
  - `safe_structured_call` helper centralizes structured-LLM calls
    with truncation-retry semantics (#542) at `src/utils/structured_llm.py`
- **Docs**
  - CONTRIBUTING trimmed; local-LLM setup refreshed; Ollama badge added
  - Architecture diagrams added

### Fixed

- **Cost attribution**
  - Project-creation LLM work no longer attributed to the active
    project (#507)
  - `token_events` deduped on `request_id` (#511) with no-op migration
    + `busy_timeout` (#512)
  - Anthropic prices seeded from the official pricing page (#510)
  - 100% planner-cost attribution leak plugged (#516)
  - `runs` rows correctly closed on completion (#538)
  - Design-phase background task preserves the parent context's
    `run_id` instead of dropping it to `'unassigned'`, so
    `create_project` design-phase LLM calls are attributed to the
    project's actual run row in `get_cost_summary` — Codex P2 on PR
    #545
- **AI / Provider**
  - `config.ai.max_tokens` honored on the `LLMAbstraction.analyze` path
  - Provider selection locked to `config.ai.provider` with hard-fail
    on miss (#535)
  - `<think>` strip anchored to leading prefix only — Codex P2 on
    PR #489
- **Coordination / Kanban**
  - `agent_status.current_tasks` cleared on lease recovery (#485)
  - `create_tasks` exempted from `contract_first` fail-fast (#478)
  - Original exception logged before `KanbanIntegrationError` wrap
    (#480)
  - Missing `project_root` fails fast instead of warning after success
    (#478)
  - Slug names normalized from weak LLM gap-fill responses (#479)
  - `contract_first → feature_based` fallback surfaced in result dict
    (#478)
  - Dataclass / Pydantic objects handled in kanban JSON columns (#502)
  - `_normalize_type` loosened to ignore stylistic noise in contract
    validation (#505)
- **Experiments**
  - Completion check isolated from MLflow logging in monitor loop
    (#495)

### Notes for v0.3.7

The next release will ship PostHog telemetry (#416) plus the ML
forecasting Phase 0 data-collection work (persisting already-captured
signals to `runs`). The cost-tracking system landed in this release
provides the substrate those features build on.

## [0.3.6.post3] - 2026-05-01

**Verification release — concurrent-init lock regression net + CoP demo end-to-end smoke confirmed.**

Closes the two verification gaps left by `v0.3.6.post1` and `v0.3.6.post2`.
No production code changes; this release pins behavior we already shipped
so future refactors can't silently regress it.

### Added

- **Concurrent `create_project` test for `_kanban_init_lock_manager` (#461)**
  at `tests/unit/mcp/test_parallel_create_project.py`.  PR #452 added the
  per-event-loop lock that prevents the 807s stall under concurrent
  `create_project` calls; this PR closes the test gap left at the time.
  Four tests: factory-called-once invariant, wall-clock budget,
  half-init detection (the actual regression net for lock removal),
  and provider-match short-circuit.

### Process

- **Regression-net taxonomy in test docstrings** — the
  `test_parallel_create_project.py` module documents which test
  actually catches lock removal (Test 3 — half-init detection) vs
  which tests are invariant assertions that pin the contract but
  pass even without the lock.  Verified empirically by replacing
  `async with _kanban_init_lock_manager.get_lock():` with `if True:`
  and observing only Test 3 fails.

  Heuristic banked for future hardening (Simon `08a896f4`): a test
  that claims to catch removal of a load-bearing line must include
  the recipe to verify it does.  If the docstring doesn't show how
  to falsify the test by removing the protected behavior, the claim
  is unverified.  Two Kaia reviews (#7 + #8) caught and corrected an
  initial overstated regression-net claim before merge.

### Verified

- **CoP demo end-to-end smoke (#460)** — full Marcus + Posidonius +
  Cato pipeline ran cleanly at the John Deere Data Analytics
  Community of Practice on 2026-05-01.  No stray nodes, kanban_client
  initialized once, agents auto-advanced through runs, Epictetus
  audit fired on completion, Cato rendered planning swim lanes and
  quality dashboard.  This confirms the post1 (concurrent-init lock)
  and post2 (GraphAugmenter unification, v37 orphan fix) work
  composed correctly under live demo conditions.

## [0.3.6.post2] - 2026-05-01

**DAG hygiene release — GraphAugmenter Protocol unification, classifier + composition fixes, foundation public-API contracts.**

The headline change is the `GraphAugmenter` Protocol unification (#456), which
collapses the two parallel pre-inference task-synthesis pipelines
(`outcome_coverage` and `spec_coverage`) into a single chain-orchestrator
pattern. Synthesized gap-fill tasks now uniformly participate in dependency
inference, foundation wiring, and safety checks — closing the v37
orphan-failure-mode where `spec_coverage` gap tasks were appended with
`dependencies=[]` and bypassed all downstream wiring.

Plus three smaller DAG-hygiene improvements: a setup-tier classifier fix
(#455) that lets foundation tasks count as valid prereqs of implementation
tasks, a public-API foundation contract enforcement (#446) so foundation
tasks `log_decision` their interface surface, and a mandatory composition
task (#463) for multi-domain contract-first projects to wire entry points
explicitly instead of leaning on integration verification's catch-all.

### Added

- **`GraphAugmenter` Protocol + `AugmentationResult` dataclass (#456)** at
  `src/marcus_mcp/coordinator/graph_augmentation.py`. Structural Protocol
  with `@runtime_checkable` for orchestrator-side `isinstance` validation;
  keyword-only `augment` signature; canonical `(augmented_tasks,
  synthesized_ids, telemetry)` return shape. Augmenter names are
  validated for uniqueness at chain entry.

- **`run_augmenter_chain` orchestrator (#456)** with defense-in-depth
  `try/except` around every augmenter call. A buggy or future augmenter
  that forgets to catch its own exceptions cannot crash the decomposer —
  failures log a warning naming the augmenter and the chain continues
  with prior tasks. Telemetry is namespaced by `augmenter.name` so
  multi-augmenter chains don't collide on event-payload keys.

- **`OutcomeCoverageAugmenter`** as a thin Protocol-satisfying dispatcher
  to two new public module functions:
  `apply_outcome_coverage_to_feature_graph` and
  `apply_outcome_coverage_to_contract_graph` in
  `src/marcus_mcp/coordinator/outcome_coverage.py`. Both return
  `AugmentationResult` directly with the canonical
  `PLANNING_INTENT_FIDELITY` telemetry shape — no parser-side wrapper
  type, no helper-then-translate two-step.

- **`SpecCoverageAugmenter`** wrapping `check_spec_coverage`. Both
  decomposers register `[OutcomeCoverageAugmenter,
  SpecCoverageAugmenter]` via a single helper
  `AdvancedPRDParser._build_augmenter_chain()`. Order is load-bearing:
  `spec_coverage` runs after `outcome_coverage` so it sees outcome
  gap-fill tasks during spec feature scanning.

- **Composition task synthesis for multi-domain contract-first
  projects (#463)**. When `len(impl_tasks) >= 2`, a composition task is
  appended that depends on every implementation task — explicit
  ownership for entry-point wiring instead of relying on integration
  verification's catch-all to flag the v38-style "every domain
  implements cleanly but App.tsx returns null" failure mode.

- **Foundation public-API contract (#446)**. Foundation tasks now
  `log_decision` their public interface surface so domain agents can
  consume the contract with `get_task_context`. Closes the silent
  drift where two domain agents would import the same foundation
  module but disagree on the function signatures.

- **Setup tier in task classifier (#455)**. Foundation tasks (`Set up
  Auth foundation`, etc.) are now valid prerequisites of implementation
  tasks. Word-boundary matching prevents `"install"` from false-matching
  `"uninstall"` in the keyword scan.

- **ADR 0011 — GraphAugmenter Protocol** at
  `docs/architecture/adr/0011-graph-augmenter-protocol.md`. Documents
  the pattern, trade-offs, and a concrete recipe for adding future
  augmenters (NFR coverage, security checks, lint coverage) without
  re-introducing the parallel-pipeline smell.

### Fixed

- **v37 orphan-failure-mode (#456)**. `spec_coverage` gap tasks were
  appended post-safety-check with `dependencies=[]`, making them
  orphans that bypassed `_infer_smart_dependencies` and foundation
  wiring. They now flow through the augmenter chain inside the
  decomposer as first-class graph members and inherit phase
  dependencies, implementation dependencies, and testing dependencies
  via `apply_safety_checks` like every other task.

- **Foundation visibility to spec coverage (Codex P2 on PR #473)**.
  In the contract-first path, foundation tasks synthesized pre-fork
  by `_synthesize_shared_foundation` were appended after
  `decompose_by_contract` returned, so the augmenter chain saw only
  contract tasks during scanning. `spec_coverage` could synthesize
  duplicate `spec_gap` tasks for features that foundation tasks
  already implemented. Fixed by threading `pre_existing_tasks` into
  `decompose_by_contract`; the chain now runs on the combined
  `foundation + contract` list.

- **Composition task false-trigger (Codex P2 on PR #472)**.
  `decompose_result.augmented_tasks` includes outcome-coverage gap-fill
  tasks (`source_type="gap_fill_contract"`). Those address outcome
  gaps, not domain multiplicity, so they must not count toward the
  composition-trigger threshold. Filtered to `source_type="contract_first"`
  before the trigger check.

- **Classifier word-boundary matching (Codex P2 on PR #466)**.
  `"install"` was false-matching `"uninstall"` in the setup-tier
  keyword scan. Fixed with `\b<keyword>\w*` regex.

### Changed

- **`AdvancedPRDParser.decompose_by_contract` return type changed from
  `ParserOutcomeCoverage` to `AugmentationResult`** as part of the
  augmenter unification. Consumers read augmented tasks via
  `result.augmented_tasks` (unchanged) and outcome-coverage telemetry
  via `result.telemetry["outcome_coverage"]` (was
  `result.coverage.intent_fidelity_score` etc.). The `PLANNING_INTENT_FIDELITY`
  event payload emitted to Cato is byte-identical — only the internal
  reading code changed.

### Removed

- `AdvancedPRDParser._apply_outcome_coverage_to_graph` and
  `_apply_outcome_coverage_to_contract_graph` private methods.
  Replaced by public module functions (see Added).
- `AdvancedPRDParser._build_gap_fill_task` and
  `_build_contract_gap_fill_task` private methods. Lifted to module
  scope alongside the apply-helpers.
- `ParserOutcomeCoverage` dataclass. The lifted helpers return the
  canonical `AugmentationResult` directly.
- Post-safety-check `check_spec_coverage` call site at
  `src/integrations/nlp_tools.py:1336`. The chain now handles spec
  coverage inside the decomposer.
- Vestigial `project_name` parameter on `check_spec_coverage`
  (declared but never read in the function body).

### Process

This release was developed via a 5-stage TDD migration with Kaia
review gates after each stage. Three bright-line PR gates verified
on production code at merge time:

```
git grep _apply_outcome_coverage -- src/   = 0
git grep ParserOutcomeCoverage    -- src/   = 0
git grep "from src.integrations.spec_coverage import check_spec_coverage" -- src/ = 1 (only the augmenter)
```

Pattern worth repeating for future architectural cleanups.

## [0.3.6.post1] - 2026-04-29

**Post-release — intent fidelity coverage ON BY DEFAULT, parallel experiment lock, epictetus event progress.**

The headline addition is the user-outcome coverage pipeline (issue #449),
which catches missing user-visible outcomes (e.g. snake_game-v31's silent
absence of a rendering task) at planning time. **The pipeline is enabled by
default** — `MARCUS_OUTCOME_COVERAGE=false` opts out for users who need
the pre-#449 legacy decomposer behavior.

### Added
- **User-outcome coverage pipeline (#449) — ON BY DEFAULT.** Both decomposers
  (`parse_prd_to_tasks` and `decompose_by_contract`) extract user-visible
  outcomes from the spec, run a coverage check against the freshly-decomposed
  task graph, synthesize gap-fill tasks for uncovered outcomes, and emit a
  `PLANNING_INTENT_FIDELITY` event with `intent_fidelity_score` plus coverage
  maps. Synthesized gap-fill tasks participate in dependency inference and
  foundation wiring as first-class graph members (no orphans). Contract-first
  gap-fill tasks carry `<!-- MARCUS_CONTRACT_FIRST -->` description markers so
  contract metadata survives provider round-trip (Planka). New event type
  `EventTypes.PLANNING_INTENT_FIDELITY`. ~3,500 lines of code + 300+ unit tests.
- **Epictetus phase progress events (#450)** — Posidonius pipeline emits
  EPICTETUS_STARTED / EPICTETUS_COMPLETE / EPICTETUS_FAILED to
  `epictetus_progress.jsonl` so Cato can render audit-phase status.
- **Concurrent `create_project` lock (#452)** — `_kanban_init_lock` at module
  level in `nlp.py` serializes concurrent kanban_client initializations,
  preventing the 807s stall observed in batch experiments. Test coverage of
  the concurrent path is tracked in #460 (v0.3.6.post3).

### Fixed
- **Coverage failures never block project creation** — broadened `except
  ValueError` to `except Exception` in three coverage helper sites so
  transient LLM errors (timeouts, API errors, parse errors) downgrade to a
  logged warning instead of crashing PRD analysis. Surfaced by Kaia review
  on PR #457.
- **Contract metadata round-trip on Planka** — gap-fill tasks now embed the
  `MARCUS_CONTRACT_FIRST` marker in their description so reload from
  providers that don't persist `Task.responsibility` or `source_context`
  (Planka) recovers contract ownership via `_parse_contract_metadata`
  priority-3 fallback. Surfaced by Codex review on PR #457.

### Changed
- **Cato integration documentation** — refreshed marcus-ai.dev pages to match
  current product reality.

### Notes
- The default-ON flag means new installs run the coverage pipeline
  automatically. To opt out, set `MARCUS_OUTCOME_COVERAGE=false` (or
  `0` / `no` / `off` / `disabled`) in the marcus_mcp server's environment.
  Marcus does not auto-load `.env`; the var must be exported in the shell
  that launches the server.
- Cost / latency measurement for the new pipeline (and for all experiments)
  is tracked in #409 (high-priority, v0.3.7) — the soak data we expected to
  gate this flag flip is still pending. Decision to ship ON-by-default in
  this post-release was made on positive qualitative signal from
  snake_game-v38; quantitative validation continues via #409.

## [0.3.6] - 2026-04-26

**Patch release — parallel experiment platform (Part 1), board integrity guards, agent auto-termination, and experiment reliability fixes.**

### Added
- **Parallel experiment isolation** — `run_comparison_experiment.py --parallel` now
  gives each Marcus instance its own SQLite kanban DB (`db_path`) and MCP URL baked
  into the spawned shell scripts at generation time. Previously all parallel runs
  shared one MCP endpoint and one board, contaminating each other's task assignments.
- **Agent auto-termination (GH-389)** — Marcus sends a termination signal when the
  experiment completes; agents that have been idle for the grace period exit cleanly
  instead of polling indefinitely across sequential runs.
- **`cpm_override` flag** — `config.yaml` now accepts `cpm_override: false` (default).
  When off, Marcus spawns exactly the configured agent count, preserving the
  experimental independent variable. Set `true` to restore CPM auto-sizing.
- **Stub debt scanner** — integration task acceptance criteria now reports unresolved
  stub debt (placeholder functions, hardcoded returns) as warnings in task completion.
- **`output_paths` on Task/Subtask** — integration-wiring tasks track which files
  each task is expected to produce; orphan scan traces reachability from the entry
  point against this manifest.
- **Platform architecture diagrams** — `docs/` now includes architecture and
  experiment flow diagrams.
- **Code of Conduct** — based on the scikit-learn contributor covenant.

### Fixed
- **`~/.claude.json` pretrust race** — parallel experiments calling `_pretrust_directory`
  simultaneously caused last-writer-wins overwrites; fixed with `fcntl.flock(LOCK_EX)`.
- **tmux env inheritance** — `tmux new-session` does not inherit subprocess env; the
  `${MARCUS_URL:-...}` fallback always fired. Fix: bake the concrete URL into scripts
  at `AgentSpawner` init time.
- **DONE-task reversion (stale agent blocker)** — `report_blocker` and
  `report_task_progress(status="blocked")` had no guard against reverting a DONE task.
  Stale agents (lease expired, task completed by new holder) could call `report_blocker`
  and corrupt the board. Both functions now reject calls on DONE tasks and from agents
  that no longer hold the active lease.
- **Validation worktree path on recovery** — `_validate_task_completion` was reading
  `task.assigned_to` (the recovering agent) to locate the worktree, finding the wrong
  directory. The caller `agent_id` is now threaded through explicitly.
- **Phase 4 lease timeout** — raised from 180 s to 360 s (450 s total with 90 s
  grace) based on empirical evidence that tail-phase activities (tests, build, commit,
  push, conflict resolution) routinely produce 161–215 s gaps between progress reports.
- **Validation gate lease expiry** — `touch_lease` is now called before each
  validation LLM attempt so the lease clock doesn't expire during silent 60–120 s
  validator runs.
- **JSON fence stripping** — `_call_claude()` in `ai_analysis_engine.py` now strips
  markdown fences and surrounding prose before returning, preventing `json.loads()`
  failures when the LLM wraps its response in a code block.
- **Spec-coverage ordering** — `check_spec_coverage` now runs before
  `enhance_project_with_integration`; gap tasks are in the integration task's
  dependency list instead of racing it.
- **Lease/assignment release decoupled from correctness** — `report_blocker` and
  task completion now release the agent's assignment slot and active lease
  independently of validation or merge-conflict outcomes.
- **Lease recreation on DONE tasks** — guard added to prevent re-opening a lease
  on a task that has already reached DONE state.
- **Recovery retry counter** — retry counter is now cleared on lease recovery so
  the new agent starts fresh without inheriting the previous agent's retry budget.
- **`board_id` KeyError in dry-run** — `run_all_projects()` was printing
  `inst['board_id']` unconditionally; fixed to fall back to `db_path`.
- **SQLite `db_path` anchored to repo root** — previously relative to the caller's
  cwd; now resolved via `Path(__file__)` so parallel DBs always land in `data/`.
- **`ANTHROPIC_API_KEY` → `CLAUDE_API_KEY`** — renamed to preserve Claude Code
  subscription credentials alongside API key usage.

## [0.3.5] - 2026-04-22

**Patch release — project-scoped registration, CPM-optimal agent count, integration orphan scan.**

### Added
- **CPM-optimal agent count** — Critical Path Method query is now authoritative
  for how many agents to spawn; config entries are templates (not a cap).
  `max_agents` config key (default 12) is the safety valve. Overflow agents get
  unique IDs (`agent_unicorn_{i+1}`) and `subagents=0`.
- **Integration orphan scan** — integration task acceptance criteria now requires
  tracing reachability from the entry point; every source file must be reachable
  or explicitly documented as intentionally standalone. Validated: v89 → v90
  reduced orphaned lines from 681 to 0.

### Fixed
- **Cross-experiment task theft (GH-388)** — `register_agent` now requires
  `project_id`; agents without one are rejected. `agent_project_map: Dict[str,
  str]` added to server state; `request_next_task` filters candidates to the
  agent's registered project. Legacy tasks with `project_id=None` pass through
  unchanged.
- **Atomic registration (GH-388 P2)** — `project_id` validation now runs before
  any state mutation; failed registrations leave no ghost `WorkerStatus` entries.
- **stdio handler wiring (GH-388 P1)** — `handlers.py` dispatch now extracts
  `project_id` from MCP tool arguments and declares it in the tool schema
  `required[]` list.
- **Overflow agent ID collision** — all overflow agents previously got the same
  ID (`agent_unicorn_1`); now uniquely numbered.
- **Overflow agents inheriting template subagents** — overflow agents now always
  set `subagents=0` regardless of the template they were copied from.
- **CPM failure log** — exception type and message now logged on CPM query failure
  before falling back to template count.

## [0.3.4.post3] - 2026-04-18

**Hotfix release — SQLite startup fix; PROTOCOL.md and README corrections.**

### Fixed
- **SQLite startup blocked by missing kanban-mcp (GH-386)** — `KanbanClient.__init__`
  eagerly called `_get_kanban_mcp_path()` which raised `FileNotFoundError` even for
  SQLite, GitHub, and Linear providers that never use kanban-mcp. Path detection is
  now deferred to first use via a lazy property — non-Planka providers construct
  cleanly; Planka users get the same descriptive error at call time.
- **`ProjectMonitor` instantiated for all providers** — `MarcusServer` now skips
  `ProjectMonitor()` for non-Planka providers since it unconditionally constructs a
  `KanbanClient`. Fixes the README claim "No Docker required" for SQLite.

### Docs
- **PROTOCOL.md** — added `create_project` to Required MCP Tools table; added Two
  Agent Roles section (creator vs worker); removed runner-specific exit logic
  (`get_experiment_status`, Experiment Completion section) from the agent protocol;
  added `log_decision` and `log_artifact` to work loop steps.
- **README.md** — named `config_marcus.json` in provider setup table; fixed agent
  directory guidance (agents run from the project directory, not the Marcus directory);
  clarified `CLAUDE.md` placement.

## [0.3.4.post2] - 2026-04-17

**Patch release — Codex P2 guardrail scope fixes.**

### Fixed
- **`log_artifact` guard too broad (P2-1)** — the git-tracked-file guard
  introduced in `0.3.4.post1` blocked *all* tracked files, including legitimate
  artifact outputs under `docs/` and `tmp/` that were committed in a previous
  run. Iterative artifact refreshes must be allowed. Guard is now scoped to
  paths whose first component is NOT in `{"docs", "tmp"}` — files under those
  artifact output roots skip the check entirely. Source roots (`src/`, `lib/`,
  etc.) are still protected.
- **Smoke gate fail-open on missing workspace state (P2-2)** — `_run_product_smoke_gate`
  previously returned `None` (the "verification passed" sentinel) in three
  infrastructure-failure paths: workspace state load error, `project_root` absent
  from state, and `project_root` not a directory on disk. Integration tasks could
  therefore slip through unverified on misconfigured environments. All three paths
  now return a `smoke_gate_unavailable` rejection dict so the gate is always a
  hard stop when it cannot initialise.

## [0.3.4.post1] - 2026-04-17

**Patch release — dashboard-v82 post-mortem fixes.**

### Fixed
- **`log_artifact` must not overwrite git-tracked source files** — the tool
  now calls `git ls-files --error-unmatch` before writing and rejects the write
  with a descriptive error if the target path is tracked. Fail-open: when git
  is unavailable the guard is skipped so non-git projects are unaffected.
  dashboard-v82 post-mortem: Agent 1 accidentally overwrote `theme.css` and
  `design-tokens.json` via `log_artifact` and had to restore from git
  (commit d44dd5a).
- **Documentation task instructions: read source before documenting** —
  `build_tiered_instructions` Layer 6 now injects a "read the actual source
  file" checklist for any task whose labels include `documentation`, `docs`,
  or `readme`, or whose name contains those keywords. Detection fires on label
  OR name so it works even when labels are absent. The AI prompt template
  (`task_instructions`) gains a matching DOCUMENTATION section so LLM-generated
  base instructions reinforce the same requirement. dashboard-v82 post-mortem:
  Agent 1 documented `WeatherWidget` props from the design spec
  (`location: {lat, lon, name}`) instead of the implementation
  (`defaultLocation: string`), causing silent README/code drift.
- **`build_tiered_instructions` Layer 6 defensive guards** — label list and
  task name now use `or []` / `or ""` fallbacks so the guidance block is safe
  when `task.labels` or `task.name` is `None`.

## [0.3.4] - 2026-04-17

**The Contract-First & Agent-Agnostic release.** Contract-first decomposition
graduates from opt-in flag to default. Pre-fork synthesis, planning observability,
and integration verification close the observability gap. PROTOCOL.md documents
Marcus as an agent-agnostic coordination layer. Lease race conditions patched.

### Added
- **Contract-first decomposition — full GH-320 series** — the decomposer now
  generates domain contracts synchronously inside `create_project`, fully
  populating the board before agents spawn. Eliminates the Phase A race where
  agents grabbed tasks before design artifacts were ready. One task per contract
  boundary; boundaries are determined by interface surface, not by agent count.
  Includes: domain-keyed contract generation, Phase A→B artifact registration,
  gate (Invariant 5 + verb-coverage), Cato synthetic design ghosts, scope clamp,
  upstream intent preservation, framing layer, acceptance criteria, and scope
  annotation (`in_scope` vs `reference_only` at retrieval time). (#320, #322,
  #326, #327, #329, #330, #331, #334, #335, #336, #339, #344, #381)
- **Pre-fork synthesis** (#355, #380) — Marcus generates shared foundation
  artifacts (architecture decisions, shared contracts) as a pre-fork task before
  agents spawn, preventing the most common class of cross-agent interface mismatch.
- **Planning observability** (#355, #380) — task graph, dependency DAG, and
  decomposition rationale logged as structured events for Cato and Simon.
- **Systemic integration verification** (#346) — three-layer verification:
  static boundary analysis, cross-agent contract tracing, and doc-code consistency
  check. Catches field-name mismatches, return-type disagreements, and config
  value divergence at agent boundaries.
- **`recommended_agents` in `create_project` JSON response** — CPM-based optimal
  agent count (from `calculate_optimal_agents`) surfaced in the API response after
  decomposition. API consumers get a data-driven recommendation; no change to the
  `/marcus` skill or human-driven workflows.
- **PROTOCOL.md** — developer-facing agent protocol spec. Documents the
  register → work-loop → exit lifecycle, required MCP tools, Marcus guarantees
  (task isolation, dependency ordering, lease recovery, artifact routing, scope
  annotation), and the Three Agent Invariants. Complements `Agent_prompt.md`
  (which is agent-facing). Marcus is agent-agnostic: any MCP-compatible agent
  (Codex, Gemini CLI, AutoGen, LangGraph…) can participate.
- **Merge-conflict-aware lease extension** (#350) — when an agent's lease is
  about to expire and its worktree has unresolved git merge conflicts, Marcus
  grants a one-shot 5-minute extension (max 2 grants = 10 min total). Truth is
  the worktree git state — agents cannot self-declare or lie about conflict status.

### Changed
- **`contract_first` is now the default decomposer** — previously `feature_based`.
  Set `MARCUS_DECOMPOSER=feature_based` or pass `{"decomposer": "feature_based"}`
  to opt out. The `/marcus` skill default updated to match.
- **`agent_count` removed from contract decomposition LLM prompt** — was being
  used to set `min_tasks`/`max_tasks` in the prompt, which is backwards. Task
  count should be determined by contract boundary count (one task per boundary),
  not by user-supplied agent count. Use `recommended_agents` in the response
  instead of driving decomposition with agent count.
- **README** — `<details>` summaries clarify agent-agnostic positioning; v0.3.4
  row added to News and Milestones tables; PROTOCOL.md linked from setup steps.

### Fixed
- **Lease extension race conditions** (Codex P1 + P2 review, PR #384):
  - **P1** — if `renew_lease` wins the race during the git probe, the lease is
    no longer expired but the merge-conflict extension still fired, burning an
    extension slot against the cap of 2. Fix: re-verify `is_expired` inside the
    Phase 3 lock before mutating; re-check in `check_expired_leases` so a
    concurrently-renewed lease is not added to the recovery list.
  - **P2** — `now` timestamp was captured once at scan start; later candidates
    in a batch received shorter-than-intended extensions. Fix: capture `grant_time`
    inside the lock at the moment of grant so each candidate gets the full 300s.
- **Decomposer contract bleed** (#353, #354) — contract-first framing leaked
  into feature-based artifact generation when both decomposers were active in
  the same process. Isolated artifact context per decomposer path.
- **Integration smoke — `start_command` required** (#351) — smoke test runner now
  requires agents to declare a `start_command`; vacuous passes where no build
  pipeline was exercised are rejected.
- **Product smoke — exec → shell runner** (#352) — killed the v73 vacuous-pass
  class where the smoke script exited 0 without actually running tests.
- **Agent completion signal** (#349) — agents now receive the real completion
  signal (`is_running=false`) rather than timing out on the work loop.
- **Task reviewer-selection deadlock** (#348) — Layer 3 reviewer selection
  removed after dashboard-v72 deadlock traced to it.

## [0.3.2] - 2026-04-10

**The Observability & Attribution release.** Substantive improvements to design
autocomplete speed, cross-agent contract verification, worktree agent resilience,
and the code cleanup that clears the path for contract-first decomposition in v0.3.3.

### Added
- **Cross-agent interface contracts for design and integration** (#313) — the
  integration verification agent now explicitly traces identifiers, data shapes,
  and configuration values across agent boundaries. Catches the class of bug
  where two agents' code works in isolation but collides at the boundary: field
  names that don't match, return types that disagree with caller expectations,
  config values that differ between producer and consumer. The verification step
  uses `git log --format="%an %s"` to find boundaries between agent-authored
  files, then traces data across each boundary with raw command output as
  evidence.
- **PyPI publishing workflow** — `publish.yml` triggers on GitHub release
  published, builds via `python -m build`, verifies `pyproject.toml` version
  matches the tag, and uploads to PyPI via trusted publishing. First release
  to exercise this workflow.

### Changed
- **Design autocomplete parallelized** (#304) — the sequential for-loops in
  `_generate_design_content()` are replaced with two levels of `asyncio.gather`:
  Level 1 across design tasks, Level 2 within each task (4 artifact calls + 1
  decisions call run concurrently). Concurrency cap via `asyncio.Semaphore(10)`,
  retries via `@with_retry(max_attempts=3, base_delay=2.0, jitter=True)` from
  `src/core/resilience.py`.

  **Wall-clock impact:** a 10-task enterprise project went from ~25-33 min
  sequential to ~145s parallel (10-14× speedup, 27% of the 10-min project
  creation budget). The smoke test run caught and transparently recovered from
  15 transient Anthropic API timeouts via the retry layer — all 50 LLM calls
  ultimately succeeded despite a ~30% transient failure rate.

  **Failure semantics change:** previously the design phase would warn-and-
  continue on per-task errors. Now any unrecoverable failure aborts the whole
  design phase (fail-fast). Partial design results are worse than no results
  because they silently corrupt downstream agent work.

### Fixed
- **Worktree agent resilience** (#317) — wired up the resilience system and
  fixed recovery for worktree-based agents. Before this, failed worktree agents
  could leave the recovery system in an inconsistent state.

### Removed
- **Dead `create_project_from_natural_language` function** (#303) — 180 lines
  of orphaned code removed from `src/integrations/nlp_tools.py`. The real MCP
  entry point was `src.marcus_mcp.tools.nlp.create_project`; the old function
  had no callers in `src/` and was only referenced by tests that exercised a
  dead code path. 13 files changed, +357 / −1,899. This cleanup unblocks the
  contract-first decomposition work planned for v0.3.3 (#320).

## [0.3.1] - 2026-04-07

### Fixed
- **Duplicate project creation** — Claude's `--print` mode retried `create_project` after timeout during design phase, creating duplicate projects. Fixed with dedup guard on the MCP tool and background design phase that returns immediately. (GH-314)
- **Missing git init in spawn_agents.py** — multi-agent experiment runner now initializes git repo in `implementation/` directory, preventing first-run failures that triggered Claude Code retries. (GH-314)
- **Design task agent assignment** — design tasks now assigned to Marcus before hitting the kanban board, preventing workers from grabbing them during the background design phase.

### Added
- **Background design phase** — `create_project` returns after tasks are on the board (seconds) instead of waiting for design artifact generation (3-5 min). Workers are blocked by hard dependencies until design tasks reach DONE status. Prevents Claude timeout retries.
- **Design task persistence** — design task outcomes persisted to marcus.db with `agent_id: "Marcus"`, enabling Cato to display them in the Swim Lane planning lane.
- **Epictetus Phase 8.5** — audit reports now persist to marcus.db `quality_assessments` collection for Cato Quality dashboard integration. Best-effort; skips silently if marcus.db not found.
- **`project_id` field** in Epictetus report schema for reliable project-to-report linking.
- **Caller stack logging** on `create_project` MCP tool for debugging duplicate invocations.

## [0.3.0] - 2026-04-03

**The Multi-Agency Foundation release.** First release where two independent agents
produce a working, multi-authored product and deliver it to main. Epictetus audit
of dashboard-v48: Multi-Agency Effective: Yes, Delivery: Delivered, Coordination: B.

### Multi-Agency Infrastructure (NEW)
- **Design autocomplete** — Marcus owns all design tasks. Generates architecture docs, API contracts, data models, and architectural decisions via LLM during `create_project`. Design tasks are born DONE — no agent ever carries design authorship context into implementation. Artifacts and decisions registered via MCP tools (`log_artifact`, `log_decision`) for full observability. (GH-297)
- **Git worktree isolation** — each worker agent gets an isolated git worktree on branch `marcus/{agent_id}`. Agents work in parallel without file conflicts. Merge-on-completion after validation passes. If merge conflicts, agent is sent back to resolve — code is never lost. (GH-250)
- **Project scaffolding** — Marcus generates shared project infrastructure (package manifest, build config, entry point, placeholder files) from the architecture document. Committed to main before worktrees branch. Prevents agents from duplicating scaffolding work. Post-processing filter rejects over-generated files. (GH-300)
- **Per-task visibility** — agents run `git merge main` before each task to see all previously completed work. DAG fan-in dependencies work correctly. (GH-302)
- **Commit attribution** — `GIT_AUTHOR_NAME` and `GIT_COMMITTER_NAME` env vars per agent tmux pane. Enables `git blame` attribution and Epictetus contribution analysis. (GH-308)
- **Design principle**: "No implementation agent should ever be able to reconstruct the full system from what Marcus gave it."
- **Five research findings** on why multi-agent parallelism fails documented in GH-301: decomposition mismatch, context contamination, knowledge leakage, precision-autonomy tradeoff, scaffolding duplication.

### Added
- **SQLite Kanban provider** — local-first, zero-config; no Docker needed for basic use (GH-258)
- **Epictetus evaluation skill** — standardized rubric grading for experiments (GH-258)
- **Coordination Effectiveness analysis** in Epictetus reports (GH-263)
- **Integration verification phase** — validates task outputs fit together (GH-271, GH-286)
- **Dr. Kaia Chen AI architect skill** for architectural advice via `/kaia` (GH-287)
- **`/marcus` Claude Code skill** — one-command experiment launcher (GH-227)
- Cadence-based agent recovery using median progress intervals (GH-247)
- Phase-level timing in `request_next_task` for scheduling insights (GH-248)
- Acceptance criteria stored in SQLite DB and wired through pipeline (GH-268, GH-269)
- Agent event logging on `get_task_context` calls (GH-285, GH-288)
- TERM normalization for tmux panes in non-interactive shells (GH-291)
- Pane readiness polling before injecting commands via `send-keys` (GH-291)
- Auto-confirm Claude trust/permission prompts in tmux panes (GH-218)
- AI model info displayed in `marcus status` output (GH-262)
- Project config snapshots saved at creation time (GH-260)
- Project status metrics sourced from kanban DB (GH-266)
- Brief task instruction generation to reduce context bloat (GH-259)
- PyPI publishing as `marcus-ai` (`pip install marcus-ai`)

### Changed
- **Default provider for experiments is now SQLite** — Planka remains fully supported for existing users
- Docker is now optional infrastructure (Planka + Postgres only)
- README redesigned with News, Architecture, and Comparison sections (GH-202, GH-216)

### Fixed
- **Dual project ID mismatch** — kanban and registry generated separate UUIDs, making decisions/artifacts invisible in Cato. Now uses kanban project ID as single source of truth. (GH-306)
- **Validator worktree awareness** — WorkAnalyzer now validates in the agent's worktree, not the main repo. Prevents false validation failures. (GH-305)
- **Phase B routing** — design artifact/decision registration moved to actual MCP tool entry point (`nlp.py`), not dead code path. (GH-303)
- **Stale .git cleanup** — `run_experiment.py` removes leftover `.git` at experiment root to prevent worktrees branching from wrong repo.
- **Agent prompt updates** — removed "push commits" (no remote), removed "NEVER merge" (agents need `git merge main`), added worktree workflow instructions.
- Display estimated time in minutes instead of hours on board
- Agent startup reliability in detached tmux sessions (GH-289)
- `experiment_complete.json` now written in `end_experiment` (GH-265)
- Task instruction generation constrained to be brief (GH-259)

### Documentation
- System docs: `15-git-worktree-isolation.md`, `16-project-scaffolding.md`, `52-design-autocomplete.md`
- Research findings: GH-301 — five empirical findings on multi-agent parallelism failure
- Vision document: `~/Desktop/new_vision_plan_design_implement_flow.md`

### Notes
- `/marcus`, `/kaia`, and `/epictetus` skills require Claude Code CLI — they are not part of the Python API
- Epictetus is the foundation for a larger backpropagation-style self-learning system (see GH-255, GH-257)
- **Known limitations**: lopsided contributions (73/27 split), scaffold may over-generate types/utils (filter mitigates), CSS conflicts between agents (no shared convention yet). See v0.3.1 milestone for planned fixes.

## [0.2.1] - 2026-03-21
### Added
- Progressive timeout system with lease recovery and handoff (GH-191)
- Structured RecoveryInfo field on Task model for agent handoffs (GH-190)
- Per-lease adaptive grace periods for progressive timeouts
- Recovery info preservation across project state refreshes
- Docker improvements: updated compose config, devcontainer (GH-182)
- LLM temperature now configurable via config
- Experiment infrastructure: reorganized folder structure, project_root handling
- False positive monitoring guide and scripts
- Local development documentation (LOCAL_DEVELOPMENT.md)
- Demo materials updated for April 15 conference talk

### Fixed
- Validation loop bug: LLM returning fail with zero issues now auto-passes
- AIAnalysisEngine UnboundLocalError when config validation fails
- get_task_by_id now searches all tasks, not just available/TODO tasks
- Design tasks exempt from deployment keyword filter
- Handle None completion_criteria in validation prompt builder
- docker-compose env vars preventing Marcus from starting
- .env file loading in marcus startup script
- WorkAnalyzer test failures and test suite updates (GH-187)
- All unit test fixtures updated to mock config/LLM dependencies

## [0.2.0] - 2026-03-16
### Added
- Feature completeness validation system with AI-powered analysis (GH-170)
- Centralized configuration system with validation and environment support (GH-162)
- Composition-aware task completeness validation (GH-160)
- Composition-aware PRD extraction with specificity detection (GH-159)
- AI-powered task completeness validation with automatic retry
- Project management utilities and telemetry planning tools (GH-167)
- Demo materials: presentation decks, scripts, and audio transcriptions
- Single-agent trial runner for controlled experiments
- Enhanced task classifier with weighted signal scoring and confidence levels
- Protection for integration requirements from complexity filtering (GH-163)
- WorkAnalyzer for source code validation
- Pre-completion validation checks to agent workflow
- Hybrid test discovery strategy for validation

### Changed
- Simplified validation to single-tier intent system (GH-166)
- Simplified MCP tool logger to activity tracker (GH-164)
- Task completeness validator is now AI provider-agnostic
- Agent retry wait times reduced for better parallelization (GH-177)
- Integrated Marcus error framework and resilience patterns into validation

### Removed
- Integration requirements extraction from PRD analysis (GH-165)
- Duplicate documentation enhancement call in NLP pipeline

### Fixed
- Task classifier misclassification causing phase enforcement failures (GH-180)
- Strong signals (task name + labels) now override weak signals (description keywords)
- Database connection tasks correctly classified as IMPLEMENTATION vs INFRASTRUCTURE
- Code comment tasks correctly classified as DOCUMENTATION vs IMPLEMENTATION
- Config loading and project-local database path with tilde expansion (GH-171)
- MCP tool logging and workflow enforcement (GH-172)
- Validation retry tracking order to prevent premature blocker creation
- Code review issues from validation refactoring
- Security and code quality issues across codebase

## [0.1.3.1] - 2026-03-09
### Fixed
- Validation retry tracking order to prevent premature blocker creation (GH-170)

## [0.1.3] - 2026-03-08
### Fixed
- Security and code quality issues
- Validation system final updates (GH-170)
- Task label fetching from Kanban to use filtered labels

### Added
- Comprehensive resolution summary for Issue #170
- Pre-completion validation checks to agent workflow
- Runtime test execution to catch configuration issues
- Detailed logging to validation gate

## [0.1.2] - 2026-03-07
### Added
- Hybrid test discovery strategy for validation
- WorkAnalyzer for source code validation (GH-170)
- Phase 2 validation gate integration (GH-170)
- Retry tracking with comprehensive tests

### Changed
- Integrated Marcus error framework and resilience patterns into validation

## [0.1.1] - 2026-03-06
### Added
- Initial validation system framework
- Basic task completion verification

### Fixed
- Various bug fixes in agent coordination

## [0.1.0] - 2026-03-01
### Added
- Initial beta release
- Multi-agent coordination platform
- MCP protocol support
- GitHub and Planka Kanban integrations
- Agent registration and task assignment
- Context sharing through artifacts
- Progress reporting system
- Blocker handling workflow

[0.3.0]: https://github.com/lwgray/marcus/compare/v0.2.1...v0.3.0
[0.2.1]: https://github.com/lwgray/marcus/compare/v0.2.0...v0.2.1
[0.2.0]: https://github.com/lwgray/marcus/compare/v0.1.3.1...v0.2.0
[0.1.3.1]: https://github.com/lwgray/marcus/compare/v0.1.3...v0.1.3.1
[0.1.3]: https://github.com/lwgray/marcus/compare/v0.1.2...v0.1.3
[0.1.2]: https://github.com/lwgray/marcus/compare/v0.1.1...v0.1.2
[0.1.1]: https://github.com/lwgray/marcus/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/lwgray/marcus/releases/tag/v0.1.0
