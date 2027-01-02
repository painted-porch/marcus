# The kernel contract

**Contract version: 5.3.0**

## What this is, briefly

Marcus is an open-source coordinator where independent AI agents pull tasks from a shared task board instead of being told what to do by a central scheduler.
It is being split into a small **kernel**, meaning the board and its rules, and **extensions**, meaning separate programs that use the board for one purpose, such as verifying citations, reviewing clinical advice or running agents in Minecraft.
Every extension reaches the kernel the same way: over MCP (Model Context Protocol, the wire protocol for the kernel's tools), usually through `marcus-toolkit`.

This document is the **door** between the two: the exact list of what an extension may rely on.
It names the tools, their arguments, their replies, the shape of a seeded card, the task-type declaration, the rules the kernel enforces on cards, how cost reaches the record, and what a reader such as the Cato dashboard may read from a kernel's data directory.
Anything not written here is not part of the door, even when a server happens to serve it today.

It was written for issue #939 (Track A1 of the modularization program, `docs/program/MODULARIZATION-PLAN.md`).
Version 2.0.0 (issue #1014) makes `create_tasks` and `get_project_status` act on the project the caller names; section 1 lists what changed.
Version 2.0.1 (issue #940) corrects this document where the contract test suite found it did not match the kernel, and lists the defects the suite found as known gaps (section 9).
Version 2.0.2 (issue #1022) closes one of them: a server seeded after it starts now builds its lease system, so the lease and fencing rules of section 6 hold for every extension.
Version 2.0.3 (issue #1023) closes another: `add_project` registers a SQLite board under the name and tags the caller gives.
Version 2.0.4 (issue #1024) closes the last of them: `query_project_history` answers `summary`, `tasks` and `agent_history` from the project's board and its registered agents.
Version 2.1.0 (issue #1024) adds the conversation logs and the agent-event log to what a reader may read from a data directory (section 8); they are now written there instead of into the code checkout.
Version 2.2.0 (issue #941) removes the kernel's built-in task-type names: every rule a card's type selects now follows the project's declaration and nothing else (sections 5 and 6).
Version 2.2.1 (issue #942) writes down where `add_project` finds a SQLite board named by a relative `db_path`: in the data directory, where the board itself opens it (section 3).
Version 2.2.2 (issue #943) changes wording only: the worked example of a task-type declaration now names the citation verifier's own repository, `painted-porch/citation-verifier`, where it moved.
Version 2.2.3 (issue #948) changes wording only: section 3.2 no longer lists nine operator tools, outside the door, that were deleted because every call to them failed.
Version 2.2.4 (issue #1087) writes down that a card has one holder at a time (section 6) and makes the kernel keep it when agents' calls overlap: a card is confirmed with the board at the moment it is handed out.
Version 2.2.5 (issue #994) changes wording only: section 3.3 no longer lists four software-building tools, outside the door, that were deleted because two of them failed on every call and the other two answered with numbers written into their own source code.
Version 2.3.0 (issue #1109) adds an optional `why` to `report_task_progress`, so the marker it writes keeps the agent's reason for the work as well as what it did (section 3).
Version 2.4.0 (issue #1111) adds an optional `why` to `log_decision` and writes down how a decision sentence is split: at the first "because", never at a period, so a reason is kept whole (section 3).
Version 2.5.0 (issue #1116) adds `report_cost`, which records model calls that have no progress report to ride on, with or without a card (sections 3.1 and 7).
Version 2.5.1 (issue #1122) stores a decision's closing impact sentence as its impact when the reason is given separately as `why`, as it already was when the reason followed "because" (section 3).
Version 2.6.0 (issue #1131) adds two optional fields to a cost record: `cache_creation_1h_tokens`, the one-hour cache writes, and `aggregate`, for a record that sums several model requests (section 7).
Version 2.7.0 (issue #1115) lets a card type declare which registered roles may take it and which skills a taker must have, and the kernel enforces it when it offers a card (sections 3, 5 and 6).
Version 2.8.0 (issue #962) adds one key to the handoff: the commit a closing card's claim started from, `baseline_commit.<card id>`, when the kernel recorded one (section 6).
Version 2.9.0 (issue #963) makes sending work back also reset the cards that check it, and names them in the reply as `verifiers_reset` (sections 3 and 6).
Version 2.10.0 (issue #966) adds the `create_project` option `verification_cards`, off by default, with which the software-building decomposer declares its four card types and writes a verify card after every builder's card (section 3).
Version 2.11.0 (issue #967) makes that option also declare its `design` and `documentation` cards, with the evidence their close carries and, when it names `builder_roles`, for those roles alone, so a verifier is never offered a builder's card (section 3).
Version 2.12.0 (issue #1150) lets that option apply to a seeded board too, where before it was refused there (section 3).
Version 2.12.1 (issue #1156) makes the kernel keep two rules when a card is finished as well as when it is offered: only an agent that was given a card may finish it, and nobody finishes the check of its own work (section 6).
Version 2.13.0 (issue #969) says that the kernel puts no work on any branch: with `verification_cards` on, every card a builder works on now gets a check card, whose verifier does that, and a check with nothing to run is declared with an empty command list (sections 3 and 6).
Version 2.14.0 (issue #970) says that a close does not look at git: whether a builder committed anything is the question of the card that checks it (section 6).
Version 2.15.0 (issue #1163) says which card is offered first: the most urgent, counting the priority of what waits for it (sections 4 and 6).
Version 2.16.0 (issue #971) says that the kernel no longer records the commit a claim starts from, so the handoff no longer carries `baseline_commit.<card id>` (section 6).
Version 2.17.0 (issue #972) makes the notes about another agent's work quote what that agent reported, instead of naming a git branch and git commands (sections 3 and 6).
Version 2.18.0 (issue #1162) makes the reply that hands out a check follow the rule `get_task_context` already followed: a checker gets the card's `inputs` and nothing its author said (sections 3 and 6).
Version 2.19.0 (issue #975) writes on each `verify` card, as `checked_card`, what the card it checks asks for, so that a verifier can review the code against it (section 3).
Version 2.20.0 (issue #976) says that the kernel reviews no code when a card closes: a `completed` report is refused only for the reasons this document names (section 3).
Version 2.21.0 (issue #1202) gives cards that `create_tasks` adds the check cards the project's other cards have (section 3).
Version 2.22.0 (issue #978) says what happens to a card whose evidence never comes: at the third refusal it is declined (sections 3 and 6).
Version 2.23.0 (issue #979) adds `request_task_park`, with which an agent keeps its card while a person puts right what stops the work (sections 3 and 6).
Version 3.0.0 (issue #981) takes `start_command`, `readiness_probe` and `verifications` out of `report_task_progress`: the kernel runs nothing that a builder names (section 3).
Version 3.0.1 (issue #1210) says that `progress` closes nothing: only a `completed` report does, and the kernel now keeps to it (section 3).
Version 3.0.2 (issue #1216) says that a card is found in its own project, whichever project is open, and that the reason and the count of redos stay with a card that changes hands (section 3).
Version 3.0.3 (issue #985) says that a project that cannot be registered is refused (section 3).
Version 3.1.0 (issue #988) lets a seeded card carry `acceptance_criteria` (section 4).
Version 3.2.0 (issue #989) lets a seeded card say where it comes from, and lets one with nothing left to do start done (section 4).
Version 4.0.0 (issue #1057) makes a card that names no `task_type` a plain card of type `task`, where it was an `implement` card (section 4).
Version 4.1.0 (issue #990) says that no card is split into subtasks any more, so nothing is offered before the most urgent card on that account (sections 3 and 6).
Version 4.2.0 (issue #991) lets a card that starts done take no time (section 4), and says that `create_project` answers when the designs of a described project are written (section 3).
Version 5.3.0 (issue #1227) refuses an agent's id that another project still uses (section 3).
Version 5.2.0 (issues #1169 and #1227) files what is logged under the project it is about, refuses a decision of an agent nobody knows, and lets `get_desired_agent_count` name a project (sections 3 and 6).
Version 5.1.0 (issue #1227) lets one server serve the agents of all its projects at once, whichever project is active (section 6).
Version 5.0.1 (issue #1174) says that a silent agent's card comes back on its own project's board, whichever project is open (section 6).
Version 5.0.0 (issue #992) makes `options.tasks` required on `create_project` and `create_tasks`: Marcus takes cards and thinks of none itself. `ping` states the contract version (section 3).
Version 4.3.0 (issue #992) lets `log_artifact` say who made an artifact, so that it is filed under that agent's project, and how others are to use it (section 3).
`docs/architecture/extension-contract.md` explains why the door has this shape and what the first extension cut taught; this document says what the door is.

## Who should read this

Read it if you are writing an extension, a worker for one, a dashboard that reads a kernel's files, or a kernel change.
An extension author needs sections 2 to 8.
A kernel author needs section 1 first, because a change to anything here changes the version.

## Glossary

| Term | Meaning |
| --- | --- |
| Kernel | the part of Marcus every project needs: the board, task claiming, leases, eligibility, registration and the MCP server |
| Extension | a program in its own repository that seeds cards on the board and runs its own agents against them; the kernel never calls into it |
| Door | everything in this document |
| Card | one task on the board |
| Seed spec | one entry of `create_project(options.tasks)` or `create_tasks(options.tasks)`: a card put on the board exactly as written |
| Task type | a label on a card, in the project's own words (the citation verifier's are `find`, `verify`, `approve` and `synthesize`); the project's declaration says which kernel rules apply to it |
| Task-type declaration | a project's list of the card types it uses and the evidence each must carry, `options.task_type_registrations` |
| Evidence | the structured result an agent attaches when it closes a card |
| Verify card | a card whose type checks another card's work; the kernel never offers it to the agent, or the vendor, that did that work |
| Lease | the time-limited claim an agent holds on a card while it works |
| Lease epoch | a counter on a card's lease that rises each time the card is claimed again, so a report from an earlier claim can be recognised |
| Registry id | the id Marcus gives a project; agents register against it and it is the `project_id` in every reply |
| Run | one traversal of a project in the cost ledger, opened by `create_project` and closed when the board drains |
| Cato | the dashboard that reads a kernel's data directory |
| Track C | the extraction of software-building code into `painted-porch/marcus-software` (epic #924) |

## 1. How the contract is versioned

The version is the line at the top of this document.
The same number is `KERNEL_CONTRACT_VERSION` in `src/marcus_mcp/kernel_contract.py`, and a unit test fails if the two differ.

The version follows semantic versioning, applied to the door.

| Change | Bump |
| --- | --- |
| A contract tool, an argument or a reply field is removed or renamed | MAJOR |
| An optional argument becomes required, or a field's meaning changes | MAJOR |
| A rule in sections 4 to 8 becomes stricter | MAJOR |
| A contract tool, an optional argument or a reply field is added | MINOR |
| A rule in sections 4 to 8 becomes more permissive | MINOR |
| This document's wording is corrected without changing behaviour | PATCH |

Three rules sit on top of the table.

1. A pull request that changes anything in this document changes the version in the same pull request, here and in `kernel_contract.py`.
2. A kernel release states, in its release notes, the contract version it implements.
3. A proposal that adds to the door, such as views as first-class board entries (the Minecraft deliberation item on the Program board), is written as a change to this document and goes through the usual review; it is not added to the server first and documented later.
4. The contract test suite, `tests/contract/`, enforces rule 1 (issue #940).
   It runs a real server with the model off and holds it to this document: every argument table, every reply, and the rules of sections 4 to 8.
   The reply shapes are also written as data, in `tests/contract/reply_shapes.py`, and the suite holds that file and this document to each other.
   For each version it records a fingerprint of both in `tests/contract/fingerprints.json`; a change to either without a new version fails the suite, which prints the line to record.
   A recorded fingerprint is never rewritten, and CI compares the record with the base branch to make sure of it.

### Version history

| Version | Issue | What changed |
| --- | --- | --- |
| 1.0.0 | #939 | The door written down. |
| 5.3.0 | #1227 | MINOR. `register_agent` refuses an `agent_id` that is at work in another project, with `error_code: "agent_id_in_use"`. Before, the second registration took the id away from the first without a word, and the first agent was given the second project's cards from then on. One run after another with the same names works as before: the id is free once its project is over. |
| 5.2.0 | #1169, #1227 | MINOR. `log_artifact` without an `agent_id` files the artifact under the project of its card, and under the name of the agent that has the card or had it last; before, it went to the server's active project, with the author `unknown`. Only an artifact for a card that is nowhere still does. `log_decision` refuses an agent that is not registered, with `error_code: "agent_not_registered"`; before, it replied with `success` and kept the decision in the active project's records, against section 6. `get_desired_agent_count` takes an optional `project_id` and replies with `project`, the one it describes. |
| 5.1.0 | #1227 | MINOR. `request_next_task` offers an agent the cards of the project it is registered to, whether or not that project is the server's active one; before, the agents of every other project were told that there is no work. Each project has its own board, cards and summary on the server, also after a restart, and a call goes on with its own when another project is opened in the middle of it. `log_decision` comments on the card's own board. Known gap 1 of 5.0.1 is closed and removed; gaps 2 and 3 are renumbered 1 and 2, and gap 3 is new: two boards with the same card ids (#1240). |
| 5.0.1 | #1174 | PATCH. When an agent fell silent while another project was active, and its project kept its board in a file of its own, the kernel wrote "to do" on the active project's board. The card stayed in progress under the silent agent and was never offered again, which broke the rule on leases in section 6. The card is now given back on its own board. If that board cannot be written, the claim is kept and tried again a minute later; before, it was dropped. |
| 5.0.0 | #992 | MAJOR. `create_project` and `create_tasks` refuse a call without `options.tasks` with `error_code: "cards_required"`, and name the command of marcus-software's planner, which turns a description into cards and seeds the board like any extension. An extension that seeds its board is not affected. The tool `add_feature`, which was outside the door, is gone, and with it the tier of tools leaving with Track C. The options `complexity`, `deployment`, `team_size`, `tech_stack` and `deadline` steer nothing and are not checked. MINOR as well: the reply of `ping` carries `contract_version`. |
| 4.3.0 | #992 | MINOR. `log_artifact` takes two optional arguments. `agent_id` names who made the artifact: it is filed under the project that agent is registered to and under its name, and a card of another project is refused. Without it, as before, it is filed under the server's active project, with the author `unknown`; section 6 said otherwise and is corrected. `guidance` says how the agents of dependent cards are to use the artifact, and comes to them as its `usage_guidance`. |
| 4.2.0 | #991 | MINOR. The seed spec takes `estimated_hours: 0` for a card that starts done. The software-building decomposer finishes the designs and first files of a described project before it writes the cards: `create_project` replies when they are there, no card is changed afterwards, and a design that cannot be written refuses the call, where the project was made and its cards waited for ever. Its finished design cards have the type `design-record`, no assignee and, with `verification_cards`, no text about evidence. |
| 4.1.0 | #990 | MINOR. The software-building decomposer splits no card into subtasks, so section 6 has one exception to the order of offers left. `is_subtask` in the reply of `get_task_context` stays and is always false. A comment on a card whose `id` contains `_sub_` goes to that card; it went to the card named by what stands before it, because subtasks had such ids. |
| 4.0.0 | #1057 | MAJOR. A card that names no `task_type` has the type `task`; it had `implement`, the software builder's word, which this document did not say. It matters only to a project that declares `implement` itself and seeds cards without a type: those cards needed its evidence to close and do not now, so name the type on the card. `verification_cards` types such a card as before, and so does the software-building decomposer its own. A card stored before this version keeps the type it was stored with. |
| 3.2.0 | #989 | MINOR. The seed spec takes `source_type` and `source_context`, the caller's own record of where a card comes from, and `status`, `todo` or `done`. A card may start done only when nothing had to be shown for it: its type is not declared and is not `approve`, and everything it depends on is done. |
| 3.1.0 | #988 | MINOR. The seed spec takes `acceptance_criteria`, a list of strings: what the work on the card is checked against. `request_next_task` has always replied with that field, and only Marcus's own planner could fill it. |
| 3.0.3 | #985 | PATCH. When a new project could not be entered in the registry, for example because the disk refused the write, `create_project` replied with `success` and the `project_id` of whichever project was active. That broke section 3, where `project_id` is the new project's. The call is refused now, with `error_code: "project_not_registered"`. |
| 3.0.2 | #1216 | PATCH. When another project was opened while an agent held a card, the kernel no longer found the card. A `completed` report closed it without its evidence and handed nothing on, and `request_task_park`, `request_task_decline` and `get_task_context` answered that it does not exist. So did `request_task_redo`. All but the first did it after a restart too, until somebody asked for work. The reason a card was sent back for, and how often, were kept in the server's memory alone: a restart lost both, and so did a builder that gave the card up or fell silent, so the next one was not told what was wrong and a card could be sent back without end. The SQLite board keeps them now. All of that broke sections 3 and 6, which had it right. A `completed` report whose card cannot be read at all is refused now, with `error: "task_not_found"`; it was accepted unchecked. |
| 3.0.1 | #1210 | PATCH. The kernel closed a card at any report with `progress` 100, also an `in_progress` one. A card that needs evidence was then done without it, the cards behind it were offered, and the `completed` report that carried the evidence was refused as already complete. A status that is none of the three, such as `done`, closed a card too and was never asked for evidence; it is refused now with `error: "invalid_status"`. Both broke section 6, which this document had right; section 3 now says it too. |
| 3.0.0 | #981 | MAJOR. `report_task_progress` no longer takes `start_command`, `readiness_probe` and `verifications`. They were for software building alone, and this document said since 1.0.0 that they would leave. The kernel ran the commands in `verifications` when the builder of an `integration` card sent them, judged some of its evidence by the kind of product, and ignored `start_command`; all of that is gone, with the replies `smoke_verification_failed`, `smoke_verification_escalated` and `smoke_gate_unavailable`, which were never in this document. With `verification_cards` on, an `integration` card's evidence must now carry `start_command` (it may be null), and marcus-software's verifier starts the product with it from its #22. Who had to change: nobody. No extension sent the three arguments, and a caller that still sends one is not refused; the argument is dropped. |
| 2.23.0 | #979 | MINOR. A new tool, `request_task_park`: the agent that holds a card keeps it while a person has to act, says why and what they have to do, and is told when to try again (section 3). Until now only the kernel could do this, for a check it runs itself, and it told nobody but the server's log; a comment on the card says it now, for both. |
| 2.22.0 | #978 | MINOR. The third `completed` report that an agent sends for its card without the evidence the type requires ends the card as `declined`, with a reply of its own (sections 3 and 6). The kernel always ended it there, which this document did not say, but as `blocked` on the board alone: the agent could still close it afterwards, although it had been told that the card was over. An agent whose claim had ended could also end a card that was on offer to others; only the card's holder can now, and only its refusals count. |
| 2.21.0 | #1202 | MINOR. On a project made with `verification_cards`, `create_tasks` writes a check for each builder's card it adds, with the commands the project was created with, and a new card that depends on an earlier builder's card also depends on that card's check. Since 2.13.0 only a check's verifier puts work on `main`, so an added card's work never got there. On a project without checks the reply may carry `warnings`, as `create_project`'s does. A project that was made without the option gets the same cards as before. |
| 2.20.0 | #976 | MINOR. The kernel no longer runs a builder's tests or asks a model about its code when an `implement` card closes. That review was never in this document, although it could refuse a report; with it go the replies `validation_failed`, `validation_escalated` and `validation_unavailable`, which were not in it either. A project that wants code reviewed has a card for it: with `verification_cards` on, the `verify` card, whose verifier (marcus-software from its #15) does it. **Without a verifier nobody reviews the code**, so two things now say when there is none: `create_project` replies with `warnings` when the board holds code cards and no check for them, and with `verification_cards` on, the first card closed whose check no registered agent may take is put in the server log and logged as an `operator_needed` event. `requires_source_tree` is still accepted and kept with the type, and the kernel no longer has a use for it (section 5). |
| 2.19.0 | #975 | MINOR. With `verification_cards` on, every `verify` card's inputs also carry `checked_card`: the name, description, labels, `completion_criteria` and `acceptance_criteria` of the card it checks, as setup wrote them (section 3). A verifier sees its own `inputs` and nothing else, and a check has no criteria of its own, so it had nothing to review the code against. marcus-software's verifier reads it from its #15. The handoff (section 6) carries the key on to the cards after the check, where it describes a card further up. No other card type gets it. |
| 2.18.0 | #1162 | MINOR. `request_next_task` no longer sends a card whose type verifies another the decisions, artifacts and implementations of the cards before it. Section 3 promised that the checked work reaches a verifier "only through what the handoff wrote", and `get_task_context` kept to it, but the reply that hands out the card did not. The fields that carried them were never in this document; `dependency_artifacts`, `transitive_context` and `project_contract` stay in the reply, empty, and `full_context` is left out. Ordinary cards are unchanged. |
| 2.17.0 | #972 | MINOR. Marcus no longer names the branch `marcus/<agent_id>` or a git command in anything it tells an agent. A card that is recovered, sent back or finished twice comes with the earlier agent's id and what it reported; how to find that work is in each worker's own instructions, and an extension whose workers relied on the git commands must give them there (software building's are in `prompts/Agent_prompt.md`). `recovery_info`, whose fields are written down in section 3 for the first time, carries `previous_evidence` and no longer `previous_agent_branch` or `previous_worktree_path`. Neither was ever part of this door, so this is MINOR, and a search of the toolkit, the extensions and Cato found no reader of either. The claim is also no longer lengthened for an agent whose git worktree holds a merge conflict: like any other, it keeps its card by reporting. |
| 2.16.0 | #971 | MINOR. The handoff (section 6) no longer writes `baseline_commit.<closing card id>`, and the kernel no longer runs git when a card is claimed. Where a card's work starts belongs to the extension whose work is commits: marcus-software's verifier finds it in git from its #12, from a name the session script gives each card's first commit. Removing something from the door is MAJOR by the table in section 1; this is numbered MINOR because the key was in no release before this version (2.8.0 added it, and v0.4.3 implements 2.6.0), so no released caller changes, and its one reader does not need it. An agent's evidence may still not write a key beginning `baseline_commit.`. |
| 2.15.0 | #1163 | MINOR. A new rule in section 6 says which of the cards an agent may take is offered first: the most urgent, where a card is as urgent as the most urgent unfinished card that waits for it; then the one more cards wait for; then the oldest. This document listed `priority` before and never said what it did. The kernel had let one waiting card outweigh the whole range of priority, so a low card could go before an urgent one, and it had added a little for labels matching the agent's skills, which no longer counts. No tool, argument or reply changes, and every seed that was accepted still is, but a board that mixes priorities may be worked in another order. |
| 2.14.0 | #970 | MINOR. A completion is no longer refused with `status: "no_commits"` when the branch `marcus/<agent_id>` holds no commit since the card was claimed. That refusal was never part of this door. The kernel now accepts the close and hands the reported commit and the claim's baseline to the card that checks the work, as it does for any close; an extension whose work is commits must reject one that holds none there. marcus-software's verifier does from its #11. An agent working without a checker is no longer told that it forgot to commit. |
| 2.13.0 | #969 | MINOR. The kernel no longer merges a builder's branch into `main` when its card closes; section 6 now says the kernel writes to no branch. The merge was never part of this door, and it ran before anything had checked the work. Putting checked work on `main` belongs to the verifier. So that every builder's card has one, `verification_cards` also writes a `verify-documentation` card after every `documentation` card and a `verify-design` card after every `design` card, except a design card Marcus finishes itself while creating the project; each names its card as `documentation_card` or `design_card` and carries an empty `verification_commands`. `commands` and `product_commands` may now be an empty list, which says there is nothing to run; before, it was refused. A verifier that takes the option's cards must therefore take the two new types and accept an empty list: marcus-software does from its #10. A close can no longer be answered with a merge conflict, and a card is no longer marked blocked for one. The option also declares the type `reconciliation` for the card the kernel opens when two agents finished one card, so that card waits for the accepted work's check and is never offered to the verifier. With the option off, no card and no reply field changes. |
| 2.12.1 | #1156 | PATCH. The kernel now keeps two rules of section 6 when a card is reported complete. A completion from an agent that does not hold the card is accepted only when that agent was given the card earlier; before, any agent with no card of its own could finish any card nobody held, by its id, even before the cards it depends on were done. Such a report is refused with `status: "never_claimed"`. A card whose type verifies another type is also refused to the author of the work it checks, and to an agent of the author's vendor, with `status: "self_check_refused"`: the rule was applied only to the offer. A card finished after its claim ended now names the agent that finished it; before, it named nobody, so the kernel could not tell whose work it was and offered its author the check. An agent whose claim lapsed may still finish its card, after a kernel restart too. No tool, argument or reply field changes. |
| 2.12.0 | #1150 | MINOR. `create_project` no longer refuses `options.verification_cards` with `options.tasks`: a seeded board gets the same check cards, edges and declaration as a board the decomposer writes. A seeded card whose spec names its `task_type` keeps it; an `implement` or `integration` card gets its check and a `design` or `documentation` card its evidence, and a card of any other type is left alone; a card that names no type is typed from its labels and name, as the decomposer's cards are. So verification can be run end to end on a seeded board with no model call. A malformed option is still refused. |
| 2.11.0 | #967 | MINOR. With `options.verification_cards` on, the decomposer also declares the types `design` and `documentation`, which it already gave its design and documentation cards: each must close with evidence carrying `files_changed`, `branch` and `commit`, which the card's description now names, each is never split into subtasks, and with `builder_roles` named each is offered to those roles alone. A verifier takes any card it is offered and no contract tool lets it hand one back, so in a zero-spend live check of the software launcher the verifier took a documentation card, left it, and stopped, and the cards after it waited for the claim to lapse; declaring only the roles was not enough, because a declared type must close with evidence (section 5). This is stricter for those two cards, but the option was in no release before this version, so no released caller changes. With the option off, nothing changes. |
| 2.10.0 | #966 | MINOR. `create_project` takes `options.verification_cards`, off by default: the software-building decomposer then declares the four software card types and writes a verify card after every builder's card (section 3, `create_project`). A malformed option, or the option with `options.tasks`, is refused with `error_code: "verification_cards_invalid"`. With the option off, nothing changes. |
| 2.9.0 | #963 | MINOR. `request_task_redo` also sends back every card that depends on the redone card and whose declared type verifies its type (section 5, `verifies_task_type`), whatever their status, and releases the claim of whoever held one. The reply names them in a new field, `verifiers_reset`. Every earlier claim on each such card is void: only an agent that holds it, or has claimed it since, may complete it, and anyone else's completion is refused with `status: "sent_back_for_recheck"`. A completion in progress when the redo arrives lands wholly before the reset or is refused. A project that declares no verifier type is unchanged. A verifier that sends work back no longer holds its own card afterwards, so it takes the card again, through `request_next_task`, once the work is redone. |
| 2.8.0 | #962 | MINOR. The handoff (section 6) also writes the closing card's baseline commit, the commit its claim started from, into each dependent's `inputs` under `baseline_commit.<closing card id>`. It is written only when the kernel recorded a baseline at claim time, which it does for a card whose project folder is a git repository and whose type does not declare `requires_source_tree: false`. Evidence fields beginning `baseline_commit.` are dropped. Nothing else in the handoff changes. |
| 2.7.0 | #1115 | MINOR. A card type's declaration (section 5) may name `offered_to_roles`, a list of roles of which the agent's registered `role` must be one, and `required_skills`, a list of skills the agent's registered `skills` must all include. The kernel enforces both when it offers a card (section 6), comparing names after trimming and ignoring case. A type that names neither is offered as before, so no existing project changes. |
| 2.6.0 | #1131 | MINOR. A cost record (section 7) takes two optional fields. `cache_creation_1h_tokens` says how many of its cache writes went to the one-hour cache, so they are priced at twice the input price instead of the five-minute 1.25 times; Claude Code writes its cache with the one-hour lifetime, so the ledger had priced every Claude Code session low (one Fable 5.2 session at $13.60 that Claude Code put at $15.40). `aggregate` says the record sums several model requests, so a per-request price tier, such as Claude Haiku 5.5's price for a prompt over 100,000 tokens, is not applied to it. A record without them is priced as before. Found by the 0.4.3 release's second baseline run. |
| 2.5.1 | #1122 | PATCH. A decision logged with an explicit `why` has its closing impact sentence ("This affects", "This impacts", "This requires" or "This will affect") stored as the impact, as one without `why` always had; 2.4.0 stored the whole `decision` as the what, so the sentence stayed at the end of the what and the impact was the default. Found by the 0.4.3 release's baseline run, where 15 of 21 decisions were stored that way. |
| 2.5.0 | #1116 | MINOR. A new contract tool, `report_cost`, records model calls that have no progress report to ride on: a list of calls from a registered agent, with the card optional and a `controller` flag for a planner's calls (sections 3.1 and 7). The kernel stamps the project, the run (the open run, or the project's most recent run when none is open) and the attribution (`held`, `between_tasks` or `controller`); a named card must be assigned to the agent. Both ways in share one duplicate rule, so a call sent on a progress report and again through `report_cost` is one row. `report_task_progress(cost=[...])` is unchanged. |
| 2.4.0 | #1111 | MINOR. `log_decision` takes an optional `why`, the agent's reason stored as given, with `decision` then stored unchanged as the decision. Without `why`, the sentence is split at the first whole word "because", never at a period; before this version it was cut at its first period, so a reason holding a number such as 1.37, or a second sentence, was cut short, and a period before "because" stored no reason at all. A closing sentence beginning "This affects", "This impacts", "This requires" or "This will affect" is still the impact, and a decision with no "because" is stored as before. |
| 2.3.0 | #1109 | MINOR. `report_task_progress` takes an optional `why`: the agent's reason for the work it reports. When a `subject` is given and the report is accepted, it is stored as the marker opinion's `why`; before this version the marker's `why` was always empty (stored as "Not specified"), so no extension reporting through progress could put a reason on the board. Omitting `why` changes nothing, and a refused report still records no marker. |
| 2.2.5 | #994 | PATCH. Wording only. Section 3.3 no longer lists four tools (`get_code_metrics`, `get_repository_metrics`, `get_code_review_metrics`, `get_code_quality_metrics`), and the count of tools leaving with Track C in section 3 is 1, not 5. They were outside the door; two failed on every call and two answered `success: true` with numbers written into their own source code, whatever repository was asked about. They are deleted, not moved to `painted-porch/marcus-software`. No contract tool, argument, reply or rule changed. |
| 2.2.4 | #1087 | PATCH. The kernel now keeps "one holder at a time" (section 6, written down in this version) when agents' calls overlap. `request_next_task` chose a card from a reading of the board that other agents' calls could outrun, so a card another agent had been given and had finished in the meantime could be offered again: with ten agents calling with no pause, 18 to 99 of 337 cards were offered to two, three or four agents. Before a card is handed out, the board is now asked for that card again. No tool, argument or reply changes. |
| 2.2.3 | #948 | PATCH. Wording only. Section 3.2 no longer lists nine operator tools (`predict_completion_time`, `predict_task_outcome`, `predict_blockage_probability`, `predict_cascade_effects`, `get_task_assignment_score`, `get_system_metrics`, `get_agent_metrics`, `get_project_metrics`, `get_task_metrics`), and the operator count in section 3 is 21, not 30. They were outside the door, every call to them failed, and they are deleted. No contract tool, argument, reply or rule changed. |
| 2.2.2 | #943 | PATCH. Wording only. The worked example of a task-type declaration (section 5) names the citation verifier at its own repository, `painted-porch/citation-verifier`, instead of the path it left in this one. No tool, argument, reply or rule changed. |
| 2.2.1 | #942 | PATCH. `add_project` resolves a relative `db_path` against the server's data directory, the rule the SQLite board itself opens a relative path by; it resolved it against the server's working directory, so it could register a different, empty file than the board the extension had written, and refuse the same board named both ways as two boards. An absolute `db_path` is unchanged. Found by Codex on the first release's merge (PR #1041). |
| 2.2.0 | #941 | MINOR. The kernel no longer recognises `find`, `verify` and `synthesize` by name. A type the project does not declare is an ordinary card: no evidence gate, no self-check exclusion, and its evidence is neither recorded nor handed off (sections 5 and 6). A card whose declared type verifies another gets its own `inputs` alone from `get_task_context`, whatever the type is called; the kernel already did this for a type named `verify`, which is what every extension's verifier is called, and section 3 now says so. `export_case`'s `summary.answer` is the `answer` a case's card reported, whatever its type, where before only a card named `synthesize` counted. Known gap 4 of 2.1.0 is closed and removed (section 9). |
| 2.1.0 | #1024 | MINOR. Section 8 names `logs/conversations/` and `logs/agent_events/` and the keys a reader may rely on in them. The kernel writes them under its data directory; before 2.1.0 it wrote them into the code checkout (`<checkout>/logs/`), and a run made with an older kernel keeps them there. |
| 2.0.4 | #1024 | PATCH. `query_project_history` answers `summary`, `tasks`, `blocked_tasks` and `agent_history` from the project's own board and the agents registered to it, as section 3 now says: a task is a card, with the board's status words, and `agent_history` finds an agent registered to the project. `agent_history`'s reply is one object, like `summary`'s. Known gap 5 of 2.0.3 is closed and removed (section 9). |
| 2.0.3 | #1023 | PATCH. `add_project` now registers a SQLite board under the `name` and `tags` the call gives, and its reply is the project as registered, read back from the registry. Registering a board already registered changes nothing; a `config.project_id` already registered against another `db_path` is refused (both as before, now written down in section 3). Known gap 5 of 2.0.2 is closed and removed; gap 6 is renumbered 5 (section 9). |
| 2.0.2 | #1022 | PATCH. The kernel now keeps the lease and fencing rules of section 6 on a server that starts with no project and is seeded with `create_project`, `add_project` or a project switch: it builds its lease system before the first claim. Known gap 5 of 2.0.1 is closed and removed; gaps 6 and 7 are renumbered 5 and 6 (section 9). |
| 2.0.1 | #940 | PATCH. Corrected to match the kernel, as found by the contract test suite: `query_project_history`'s reply for each `query_type` (section 3) and the cost receipt written as named fields (section 7). Known gaps 5 to 7 added (section 9). |
| 2.0.0 | #1014 | MAJOR. `create_tasks` refuses a call that names no project (`error_code: "project_required"`) instead of writing to the server's active project. It gains `project_id` and `agent_id`, accepts the name `create_project` replied with, refuses a name two projects share, and never switches the active project. `get_project_status` gains `project_id` and `agent_id`, and its `workers` counts only the agents registered to the reported project. |

What is outside the door can change in any release without a version bump: the operator tools (section 3.2), any reply field not listed here, and every internal module.
An extension that depends on something outside the door is depending on an accident.

## 2. Transport

**The contract surface is the HTTP server started with `--all-tools`:** `python -m src.marcus_mcp.server --http --all-tools`, which serves MCP at `/mcp/`.
Every extension in the program starts it this way, through `marcus_toolkit.server.ServerUnderTest` or the toolkit's Node client.

The stdio server (`python -m src.marcus_mcp.server` with no `--http`) is a second transport for interactive use.
It serves a subset of the tools, only after the client calls `authenticate`, and for every tool it serves it advertises the same argument names and the same required set as HTTP.
`tests/unit/marcus_mcp/test_kernel_contract_surface.py` holds stdio to that.

A reply is the tool's return value as JSON.
Over HTTP it arrives as the MCP result's `structuredContent`; a tool that returns a list arrives wrapped as `{"result": [...]}`.
A refusal is an ordinary reply with `"success": false` and a reason in `error`, `message` or both; the tool call itself still succeeds at the MCP level.
A reply may carry fields this document does not list; they are outside the door.

## 3. The tools

Every tool the HTTP server registers is in exactly one of two tiers.
The tiers are `CONTRACT_TOOLS` and `OPERATOR_TOOLS` in `src/marcus_mcp/kernel_contract.py`, and a unit test fails if a registered tool is in none of them.

| Tier | Count | What it means for an extension |
| --- | --- | --- |
| Contract | 21 | Rely on it. Specified below; a change bumps the version. |
| Operator | 21 | Kernel code a person running a server uses. Do not depend on it. |

### 3.1 Contract tools

The tools are grouped by what an extension does with them.
Each lists its arguments, exactly as the server advertises them, then its reply and the rules that apply.

#### Connectivity

##### `ping`

| Argument | Type | Required | Default |
| --- | --- | --- | --- |
| `echo` | string | no | `""` |

**Reply:** `success`, `status` (`"online"`), `contract_version` (5.3.0), `provider` (the board provider), `echo`, `timestamp`, `server_info.instance_id`.

**Rules.**
`contract_version` is the version of this document the server implements, for example `"5.3.0"`.
A program that needs a newer one can say so before it does anything else.
A server older than 5.0.0 does not send the field.

#### Registration and the pull loop

##### `register_agent`

| Argument | Type | Required | Default |
| --- | --- | --- | --- |
| `agent_id` | string | yes |  |
| `name` | string | yes |  |
| `role` | string | yes |  |
| `project_id` | string | yes |  |
| `skills` | array of string | no | `[]` |
| `vendor` | string | no | `""` |
| `principal` | string | no | `"agent"` |

**Reply:** `success`, `agent_id`, `project_id`, `message`.

**Rules.**
`project_id` is the registry id of an existing project; a registration without one is refused, and an agent that never registered is offered nothing by `request_next_task`.
The registration is the only source of the project for every later write by this agent (ADR-0013 K6): decisions, opinions, artifacts, cost and the conversation log are all filed under it.
An `agent_id` is one agent's on the whole server, not only in its project, so put something of the project in it when several run side by side.
An id that is at work in another project is refused with `error_code: "agent_id_in_use"` (5.3.0).
It is free again when that project is over or was removed, or when its agent holds no card and has made no call for as long as would have cost it one (45 minutes unless the server is set otherwise).
Registering again in the same project is always allowed, and keeps the card.
`vendor` names who runs the agent's model; offer-time eligibility (section 6) compares it.
`principal` is `"agent"` or `"human"`; an approval card is offered only to a human, and every other card only to an agent.
`role` and `skills` are recorded, and enforced only where a project's task-type declaration asks for it (sections 5 and 6).
They are read each time the agent asks for work, so an agent that registers while a run is going is judged like any other.

##### `get_agent_status`

| Argument | Type | Required | Default |
| --- | --- | --- | --- |
| `agent_id` | string | yes |  |

**Reply:** `success` and `agent` with `id`, `name`, `role`, `skills`, `status`, `current_tasks`, `total_completed` and `performance_score`.

##### `request_next_task`

| Argument | Type | Required | Default |
| --- | --- | --- | --- |
| `agent_id` | string | yes |  |

**Reply when a card is offered:** `success: true`, `task`, `lease_epoch` and `frontier` (`tasks_claimable`, `tasks_in_flight`, `tasks_stranded`).
The `task` carries `id`, `name`, `description`, `task_type`, `inputs`, `labels`, `project_id`, `project_name`, `priority`, `completion_criteria`, `acceptance_criteria`, `injected_checks`, `output_schema` and `instructions`.

**Reply when nothing is offered:** `success: false`, `message`, `retry_after_seconds`, `retry_reason` and `drain` (`drained`, `reason`, `tasks_total`, `tasks_done`, `tasks_blocked`, `tasks_claimable`, `tasks_in_flight`, `tasks_unclaimable`, `tasks_stranded`, `stranded_task_ids`).
**Reply when the board is drained:** `success: false`, `status: "BOARD_DRAINED"`, `should_exit: true`, `drain` and `message`.
It means the agent's project has nothing left that any agent could ever claim, and the worker should exit.

**Rules.**
The agent chooses to ask; the kernel never pushes a card (Agent Invariant 1).
`task.inputs` is the only place a worker receives what the board holds for it: the seed spec's `inputs`, plus what upstream cards handed off when they closed (section 6).
`lease_epoch` identifies this claim; send it back on `report_task_progress` so a report from an earlier claim is recognised.
An eligibility refusal is indistinguishable from an empty board, by design (section 6).
`task.instructions` currently carries software-building text that is outside the door and leaves with Track C (steps 8b.2 and 8b.3); read `description` and `inputs` instead.

##### `report_task_progress`

| Argument | Type | Required | Default |
| --- | --- | --- | --- |
| `agent_id` | string | yes |  |
| `task_id` | string | yes |  |
| `status` | string | yes |  |
| `progress` | integer | no | `0` |
| `message` | string | no | `""` |
| `evidence` | object | no | `null` |
| `lease_epoch` | integer | no | `null` |
| `subject` | string | no | `null` |
| `observation` | string | no | `null` |
| `cost` | array | no | `null` |
| `why` | string | no | `null` |

**Reply when accepted:** `success: true`, `message`, plus `marker` when a `subject` was given and `cost` when a `cost` list was.

**Reply when refused:** `success: false`, `error`, `message`, and for a missing-evidence refusal `status: "evidence_rejected"`, `error: "typed_evidence_missing"`, `task_type`, `missing_fields` and `blocker` (what to send instead); `cost` is present when a `cost` list was.
The refusal that ends the card has `status: "evidence_rejection_escalated"` and `error: "typed_evidence_escalated"` instead, with `terminal: true` and `escalated: true`.

**Rules.**
`status` is `"in_progress"`, `"completed"` or `"blocked"`.
Any other word is refused with `error: "invalid_status"`.
Only `"completed"` closes a card. `progress` is a percentage for people to read, and 100 closes nothing.
The card is looked for in its own project, whichever project is the server's active one; so it is for `request_task_park`, `request_task_decline`, `request_task_redo`, `report_blocker` and `get_task_context`.
A `completed` report whose card cannot be found there is refused with `error: "task_not_found"`, and nothing is closed.
A `completed` report on a card of a declared type must carry `evidence` with every field the type requires (section 5); otherwise it is refused and the card stays with the agent.
At the third such refusal the card ends as `declined` and the agent holds nothing (section 6).
The kernel does not judge the work itself: no command is run and no model is asked.
A `completed` report is accepted from the agent that holds the card, or, while nobody else holds it, from an agent that was given it earlier and holds no other card; section 6 says who is refused.
`subject` turns the report into a counted opinion marker on that subject as well, with `observation` (or `message`) as its text and `why` as its reason; a refused report records no marker.
`cost` is specified in section 7.

##### `report_blocker`

| Argument | Type | Required | Default |
| --- | --- | --- | --- |
| `agent_id` | string | yes |  |
| `task_id` | string | yes |  |
| `blocker_description` | string | yes |  |
| `severity` | string | no | `"medium"` |

**Reply:** `success`, `advisory`, `suggestions` and `message`.

**Rules.**
`severity` is `"low"`, `"medium"` or `"high"`.
At `low` or `medium` the report is advisory: the agent keeps the card and gets suggestions back, and a fourth advisory report on the same card is treated as `high`.
When a person has to act first, whoever holds the card, use `request_task_park` instead.
At `high`, or any other value, the agent hands the card back; it is offered to up to two further agents, within a budget of three hand-backs per card, before it stays blocked.
A blocker never means "this cannot be done"; that is `request_task_decline`.

##### `request_task_redo`

| Argument | Type | Required | Default |
| --- | --- | --- | --- |
| `agent_id` | string | yes |  |
| `task_id` | string | yes |  |
| `reason` | string | yes |  |
| `defect_type` | string | no | `null` |

**Reply:** `success`, `task_id`, `redo_count`, `verifiers_reset`, `recovery_info` and `message`.
`recovery_info` is what the next claimant is told. It includes `recovered_from_agent`, `redo_reason`, `requested_by`, `defect_type`, `redo_count`, `instructions`, and `previous_evidence`, the fields the earlier completion reported (without `raw`, long ones cut), or `null`.

**Rules.**
The caller must currently hold a claimed card, typically the verify card that found the defect.
The target must be done; it is reset to be claimed again by whoever asks next.
Every card that depends on the target and whose declared type verifies the target's type (`verifies_task_type`, section 5) is reset too, whatever its status, because its verdict was on the work being replaced; `verifiers_reset` lists their ids (#963).
Such a card that is already TODO is not listed.
Whoever holds one of them, usually the caller, has that claim released, and takes the card again through `request_next_task` once the work is redone.
Every earlier claim on each such card, listed or not, is void: from then on only an agent that holds the card, or has claimed it since the redo, may complete it.
Anyone else's `report_task_progress` completing it is refused with `status: "sent_back_for_recheck"`, whether it held the card, closed it, reported it blocked or let its lease lapse, so no verdict on the replaced work can release the cards that wait on it.
A completion of such a card that is in progress when the redo arrives either finishes first and is then sent back, or is refused; it never lands after the reset.
The same holds for every other call that changes such a card's status: a progress report, `report_blocker`, `request_task_decline` and `unassign_task`.
None of these cards can be claimed until the target itself is back on the board, so no fresh claimant can check the work being replaced.
When the target has such cards, their reset and the target's own change are written to the board all or nothing: if the board refuses one, or stores a different status than the one written, the redo is refused with `error: "board_write_failed"` and `retryable: true` before anything changes, so the caller still holds its card and may ask again.
The agent that next claims it starts with a fresh allowance of evidence rejections.
`defect_type` is `"implementation_gap"`, `"model_gap"` or `"requirement_gap"`.
A card can be sent back at most three times; the fourth request is refused with `error: "max_redo_count_exceeded"`.
The reason and the count stay with the card when its next builder gives it up or falls silent, and on a SQLite board when the server restarts.

##### `request_task_decline`

| Argument | Type | Required | Default |
| --- | --- | --- | --- |
| `agent_id` | string | yes |  |
| `task_id` | string | yes |  |
| `reason` | string | yes |  |

**Reply:** `success`, `task_id`, `status: "declined"`, `persisted` and `message`.

**Rules.**
Only the card's current holder may decline it.
Declined is terminal and distinct from done (ADR-0013 K5).
The kernel also declines a card itself, when its evidence never comes (section 6).
A card that depends on a declined card is never offered, except a best-effort integration card, which treats declined like blocked.

##### `request_task_park`

| Argument | Type | Required | Default |
| --- | --- | --- | --- |
| `agent_id` | string | yes |  |
| `task_id` | string | yes |  |
| `reason` | string | yes |  |
| `operator_action` | string | yes |  |

**Reply:** `success`, `task_id`, `status: "parked"`, `retry_after_seconds`, `held_until` (ISO 8601) and `message`.

**Rules.**
It is for work that cannot go on until a person puts something right, such as a program that is not installed: another agent would meet the same thing, so the card is not handed on.
`reason` says why the work cannot go on, and `operator_action` what the person has to do.
Only the card's current holder may park it.
The card keeps its status, `in_progress`, and its holder; the claim is held until `held_until`, and the wait is not taken from the time the agent has for the card: what was left of it runs on from its next `in_progress` report.
After `retry_after_seconds` the agent tries its work again, and either reports as usual or parks the card once more, as often as it takes.
An agent that does neither lets the claim run out, and the card is offered again.
A person is told once for each `reason`, by a comment on the card, an `operator_needed` event and an error in the server's log; the same `reason` sent again only holds the card, unless the comment could not be written.
While a card is parked the board has work in hand and is not drained, so a run waits for the person.

#### Reading the board and writing to it

##### `get_task_context`

| Argument | Type | Required | Default |
| --- | --- | --- | --- |
| `task_id` | string | yes |  |

**Reply:** `success` and `context` with `task_id`, `dependent_tasks`, `previous_implementations`, `architectural_decisions`, `artifacts`, `related_patterns`, `is_subtask` and `project_contract`; `is_subtask` is always false (4.1.0).

**Reply for a verifier card:** `success` and `context` with `is_subtask`, `task_type` and `inputs`.

**Rules.**
It describes the card's neighbourhood: the cards that depend on it, and the decisions and artifacts logged against related cards.
It does not carry the card's `inputs`; those arrive on `request_next_task`.
A verifier card, one whose declared type verifies another type (section 5), is the exception: it gets its own `inputs` and nothing else, so the work it checks reaches it only through what the handoff wrote, never through the checked card's decisions, artifacts or reasoning.

##### `get_project_status`

| Argument | Type | Required | Default |
| --- | --- | --- | --- |
| `project_id` | string | no | `null` |
| `agent_id` | string | no | `null` |

**Reply:** `success`, `project` (`id`, `name`, `provider`, `total_tasks`, `completed`, `in_progress`, `blocked`, `unfinished_tasks`, `completion_percentage`, `stranded_assignments`, `epoch_collisions`) and `workers` (`total`, `active`, `available`).

**Rules.**
It describes the project the caller names: the one `project_id` identifies, or the one `agent_id` is registered to; if both are given they must agree.
An extension names its project.
With neither, it describes the server's active project, and `project.id` says which project that is.
The counts are read from that project's own board, and `workers` counts only the agents registered to it.
It never changes the server's active project.
A refusal carries `error_code`: `project_not_found`, `agent_not_registered` or `project_conflict` (see `create_tasks`).

##### `log_decision`

| Argument | Type | Required | Default |
| --- | --- | --- | --- |
| `agent_id` | string | yes |  |
| `task_id` | string | yes |  |
| `decision` | string | yes |  |
| `subject` | string | no | `null` |
| `why` | string | no | `null` |

**Reply:** `success`, `decision_id`, `message`.

**Rules.**
Write the decision as "I chose X because Y. This affects Z.", or send the reason separately as `why`.
With `why`, `why` is stored as the reason and `decision` as what was decided, less a closing impact sentence, which is the impact (2.5.1; before it the whole `decision` was the what).
Without it, the sentence is split at its first whole word "because", never at a period; a closing sentence beginning "This affects", "This impacts", "This requires" or "This will affect" is the impact, and a decision with no "because" is stored whole with no reason.
`subject` names the board subject the decision answers and is normalised exactly as an opinion's subject is.
A decision never counts as an opinion or as support for proposed work.
An agent that is not registered is refused with `error_code: "agent_not_registered"` (5.2.0).

##### `give_opinion`

| Argument | Type | Required | Default |
| --- | --- | --- | --- |
| `agent_id` | string | yes |  |
| `subject` | string | yes |  |
| `what` | string | yes |  |
| `why` | string | no | `""` |
| `impact` | string | no | `""` |
| `task_id` | string | no | `null` |

**Reply:** `success`, `decision_id`, `subject` (as normalised), `kind: "assessment"`, `task_id`, `project_id`, `message`.

**Rules.**
The subject is normalised to a lowercase dotted slug; only the characters `a` to `z`, `0` to `9` and `.` survive, and it is cut at 80 characters.
Opinions from different agents on the same subject are counted together by `query_project_history(query_type="opinions")`.

##### `log_artifact`

| Argument | Type | Required | Default |
| --- | --- | --- | --- |
| `task_id` | string | yes |  |
| `filename` | string | yes |  |
| `content` | string or object or array | yes |  |
| `artifact_type` | string | yes |  |
| `project_root` | string | no | `null` |
| `description` | string | no | `""` |
| `location` | string | no | `null` |
| `agent_id` | string | no | `null` |
| `guidance` | string | no | `null` |

**Reply:** `success` and `data` with `task_id`, `filename`, `artifact_type`, `location`, `full_path`, `is_default_location` and `description`.

**Rules.**
`artifact_type` is one of `api`, `architecture`, `design`, `documentation`, `reference`, `specification` or `temporary`.
With `project_root` (an absolute path that exists on the server) the artifact is written under it, at `docs/<filename>` for documentation; without one, the content is stored on the record, for a runtime with no filesystem the server can reach (ADR-0013 K8, issue #870).
`content` may be a string or JSON.
Send your `agent_id` always (4.3.0): the artifact is then filed under the project you are registered to and under your name.
An agent that is not registered is refused with `error_code: "agent_not_registered"`, and a card that is not of its project with `error_code: "task_not_found"`.
Without `agent_id` the artifact is filed under the project of its card, and its author is the agent that has the card, or had it last (5.2.0).
A card that is nowhere leaves the server's active project, and the author `unknown`.
`guidance` tells the agents of the cards that depend on this one how to use the artifact (4.3.0); in the reply that hands them their card, and in `get_task_context`, the artifact carries it as `usage_guidance`.

#### Seeding

##### `create_project`

| Argument | Type | Required | Default |
| --- | --- | --- | --- |
| `description` | string | yes |  |
| `project_name` | string | yes |  |
| `options` | object | no | `null` |

`options.tasks` and `options.project_root` are required in practice.

**Reply:** `success`, `project_id` (the registry id), `project_name`, `task_ids`, `tasks_created`, `task_count`, `created_at`, `dependencies_mapped` and `actual_decomposer` (always `"explicit"`: the cards are the caller's); `warnings`, a list of sentences for whoever creates the project, is there only when there is something to say.

**Rules.**
An extension seeds a board by sending `options.tasks`, a list of seed specs (section 4), and `options.task_type_registrations`, its task-type declaration (section 5).
The kernel creates exactly those cards and makes no model call.
A call without `options.tasks` is refused with `error_code: "cards_required"` (5.0.0); `command` in the reply is the planner of marcus-software that turns a description into cards on this server.
`options.provider` is `"sqlite"`, the one supported provider.
`options.project_root` is required, an absolute path, even for a board with no code (see section 9).
`create_project` always creates a new project.
Every project gets one extra finished card named `About: <project name>`, so `tasks_created` is the number of seed specs plus one.
`options.decomposer` is a word of yours for who thought of the cards; the cost record keeps it, and `"explicit"` without it.
`verification_cards` (#966) is software building and leaves with Track C. It is off by default: an object with `commands`, a list of shell commands, and optionally `product_commands` and `builder_roles`.
From 2.13.0 either list of commands may be empty, which says there is nothing to run; `commands` itself is required.
When it is on, the kernel declares the types `implement`, `verify`, `integration` and `verify-product` on the project (merged into `task_type_registrations`, a type the caller declares itself winning), and, from 2.11.0, `design` and `documentation`, whose close carries `files_changed`, `branch` and `commit`; with `builder_roles` named, every type but the check types is offered to those roles alone, writes a `verify` card after every `implement` card and a `verify-product` card after every `integration` card, each carrying the commands as `verification_commands` and the card it checks as `implement_card` or `integration_card`, and makes every card that depended on a builder's card also depend on its check.
From 2.19.0 each `verify` card also carries `checked_card`, an object with the `name`, `description`, `labels`, `completion_criteria` and `acceptance_criteria` of the card it checks, as they were when the project was created.
Each of these cards is closed once, by the agent that claimed it, with its evidence, and the check types are declared with `requires_source_tree: false`, since a verifier commits nothing to a branch of its own.
From 2.13.0 every `documentation` card is followed by a `verify-documentation` card and every `design` card by a `verify-design` card, naming it as `documentation_card` or `design_card`, with an empty `verification_commands`: there is nothing to run, but the verifier still has to put the work on `main` (section 6).
A design the planner has written itself is a finished card of the type `design-record`, and gets none, since no builder works on it (4.2.0).
The option also declares `reconciliation`, the type of the card the kernel opens when two agents finished one card: it waits for the accepted work's check, is offered to `builder_roles`, and closes with evidence carrying `decision`.
A card added to the project later, with `create_tasks`, gets its check too (2.21.0).
An `implement` card closes with evidence carrying `files_changed`, `tests_run`, `branch` and `commit`; an `integration` card carries the same and `composition` and `start_command`, the command that starts the finished product, or null when there is nothing to start (3.0.0).
A card whose spec names its `task_type` keeps it (an `implement`, `integration`, `design` or `documentation` card gets its check and says what its close must carry; any other type is the caller's own and is left alone, so nothing checks it or puts its work on `main`), and a card that names no type gets the one its labels say.
A malformed `verification_cards` is refused with `error_code: "verification_cards_invalid"`.
With the option on, the board write is all or nothing, as a seeded board's is: if the board refuses one card, the call fails rather than leave a card that waited on a lost check claimable.
A check counts as settled only when it is done: a best-effort integration card, which otherwise starts once its dependencies are settled and 80% are done, still waits on every check, so a blocked or declined check keeps it waiting.
The whole call is validated before anything is written; a refusal names every problem.
One refusal comes after the cards are written: a project that cannot be registered is refused with `error_code: "project_not_registered"`.
Its cards stay on the board, belong to no project and are offered to nobody.

##### `create_tasks`

| Argument | Type | Required | Default |
| --- | --- | --- | --- |
| `task_description` | string | yes |  |
| `board_name` | string | no | `null` |
| `project_name` | string | no | `null` |
| `options` | object | no | `null` |
| `project_id` | string | no | `null` |
| `agent_id` | string | no | `null` |

One of `project_id`, `agent_id` and `project_name` is required in practice: a call that names no project is refused.

**Reply:** `success`, `tasks_created`, `tasks` (`id` and `name` of each new card), `board` (`project_id`, `board_id`, `board_name`) and `seeded`; `warnings`, a list of sentences, is there only when the project has no checks and an added card says that it holds code.

**Rules.**
It adds the seed specs in `options.tasks` to a running board, with no model call.
Without them it is refused with `error_code: "cards_required"` (5.0.0), as `create_project` is.
A `depends_on` may name an existing card on the board, by name or id, scoped to the project; an ambiguous name is refused naming every candidate (ADR-0013 K10).
It never rewires an existing card, leased or not.
On a project made with `verification_cards` each added builder's card is followed by its check, with the commands the project was created with (2.21.0); the checks are among the reply's `tasks`, and a new card that depends on an earlier builder's card waits for that card's check as well.
The project it writes to is the one the caller names, in any of three ways, and every one given must agree:

1. `project_id`, the registry id `create_project` replied with.
2. `agent_id`, a registered agent; the cards go to the project it registered to (ADR-0013 K6).
3. `project_name`, either the name `create_project` replied with or the registered name `list_projects` shows. A SQLite project registers as `<name> - Main Board`, and both names find it.

A call that names no project is refused, never sent to the server's active project.
It never changes the server's active project.
A refusal carries `success: false`, an `error` naming the tool, a `hint` and an `error_code`:

| `error_code` | When |
| --- | --- |
| `cards_required` | there is no `options.tasks` (5.0.0) |
| `project_required` | no project is named |
| `project_not_found` | the `project_id` or `project_name` names no project; for a name, `similar` lists up to five close names, but no guess is ever used as the target |
| `project_ambiguous` | the name is carried by more than one project; `matches` lists each `id` and `name`, and the caller passes `project_id` |
| `agent_not_registered` | `agent_id` is not registered to any project |
| `project_conflict` | the selectors given name different projects |
| `board_unavailable` | the project is known but its board could not be opened |

##### `add_project`

| Argument | Type | Required | Default |
| --- | --- | --- | --- |
| `name` | string | yes |  |
| `provider` | string | yes |  |
| `config` | object | yes |  |
| `tags` | array of string | no | `[]` |
| `make_active` | boolean | no | `true` |

**Reply:** `success` and `project` (`id`, `name`, `provider`, `tags`, `is_active`).

**Rules.**
It registers a board that already exists.
For `provider: "sqlite"`, `config` must carry `project_id` and `db_path`, and may carry `project_root`.
A relative `db_path` names a file in the server's data directory (`MARCUS_DATA_DIR`), never in the server's working directory; an absolute one names itself.
The board is registered under `config.project_id`, with the `name` and `tags` the call gives.
The reply is the project as registered: `name` and `tags` as stored, and `is_active` true when it is the server's active project.
Registering a board already registered, under the same `config.project_id` and `db_path`, changes nothing, and the reply is the project as first registered.
A `config.project_id` already registered against a different `db_path` is refused.
An extension that seeds with `create_project` does not need it.

#### The record

##### `export_case`

| Argument | Type | Required | Default |
| --- | --- | --- | --- |
| `case_id` | string | yes |  |

**Reply:** `case_id`, `exported_at`, `summary` (`status`, `opened_at`, `closed_at`, `answer`), `tasks`, `approvals`, `refusals`, `identity_changes` and `costs`.

**Rules.**
A case is every card labelled `case:<case_id>`.
`summary.answer` is the `answer` field of the evidence a case's card reported, the latest-created such card's when several did, or null when none did; the card's type does not matter.
Each entry of `tasks` carries `task_id`, `name`, `task_type`, `status`, `inputs`, `evidence`, `worked_by`, `dependencies`, `created_at` and `updated_at`.
Each entry of `costs` carries `agent_id`, `task_id`, `provider`, `model`, `input_tokens`, `output_tokens`, `total_tokens`, `timestamp`, `basis`, `reported_by` and `reported_usd` (section 7).
The bundle keeps each card's `raw` evidence field, which is never handed to another agent, so it is meant for a person or an auditor, not a worker.

##### `query_project_history`

| Argument | Type | Required | Default |
| --- | --- | --- | --- |
| `project_id` | string | yes |  |
| `query_type` | string | yes |  |
| `status` | string | no | `null` |
| `agent_id` | string | no | `null` |
| `task_id` | string | no | `null` |
| `artifact_type` | string | no | `null` |
| `affecting_task_id` | string | no | `null` |
| `event_type` | string | no | `null` |
| `keyword` | string | no | `null` |
| `start_time` | string | no | `null` |
| `end_time` | string | no | `null` |
| `subject` | string | no | `null` |
| `kind` | string | no | `null` |
| `since` | string | no | `null` |
| `window_minutes` | integer | no | `null` |
| `limit` | integer | no | `null` |
| `offset` | integer | no | `null` |

**Reply:** `success` and `data`; what `data` holds depends on the `query_type`.
For `decisions`, `opinions` and `artifacts`, `data` is a list and the reply adds `count` and `pagination` (`limit`, `offset`); the `opinions` query also adds `total_subjects`.
For `tasks`, `blocked_tasks`, `task_dependencies`, `timeline` and `conversations`, `data` is a list and the reply adds `count`.
For `summary`, `agent_history` and `agent_metrics`, `data` is one object.

**Rules.**
`query_type` is one of `summary`, `tasks`, `blocked_tasks`, `task_dependencies`, `decisions`, `opinions`, `artifacts`, `agent_history`, `agent_metrics`, `timeline` or `conversations`.
A `decisions` entry carries `decision_id`, `agent_id`, `task_id`, `what`, `why`, `impact`, `subject`, `kind`, `affected_tasks`, `confidence` and `timestamp`.
An `opinions` entry is one subject: `subject`, `count`, `opinion_count`, `agents`, `task_ids`, `first_seen`, `last_seen` and the `opinions` themselves.
An `artifacts` entry carries `artifact_id`, `task_id`, `agent_id`, `filename`, `artifact_type`, `description`, `content` and `absolute_path`.
The project's tasks are the cards on its board, each with the board's status: `todo`, `in_progress`, `done`, `blocked` or `declined`.
`summary` counts them (`total_tasks`, and `completed_tasks` for the `done` ones), `tasks` lists them, and the `status` filter takes those words.
`blocked_tasks` lists the `blocked` cards and any card with a reported blocker.
`agent_history` finds an agent registered to the project or assigned one of its cards; its `tasks_completed` counts the `done` cards assigned to it.

##### `get_cost_summary`

| Argument | Type | Required | Default |
| --- | --- | --- | --- |
| `run_id` | string | no | `null` |
| `project_id` | string | no | `null` |

**Reply for a project:** `project_id`, `totals` (`runs`, `events`, `total_tokens`, `total_cost_usd`) and `runs`, one summary per run.
**Reply for a run:** `summary` and the run broken down `by_role`, `by_agent`, `by_task`, `by_operation` and `by_model`.

**Rules.**
Give one of `run_id` or `project_id`; with neither the call is refused.
`total_cost_usd` is Marcus's own price, from token counts and its price table; a worker's reported `usd` is kept as provenance and never overrides it (section 7).

##### `report_cost`

| Argument | Type | Required | Default |
| --- | --- | --- | --- |
| `agent_id` | string | yes |  |
| `cost` | array | yes |  |
| `task_id` | string | no | `null` |
| `controller` | boolean | no | `false` |

**Reply when recorded:** `success: true` and `cost`, the receipt of section 7.

**Reply when nothing was recorded:** `success: false`, `error` and `cost`, the receipt saying so.

**Rules.**
It records model calls that have no progress report to ride on; `report_task_progress(cost=[...])` stays the way to report a card's calls with its progress.
Each entry of `cost` is one model call, in the record shape of section 7.
A `task_id` must be a card on the agent's project board that is assigned to that agent, and `controller: true` may not name one.
What the kernel stamps, what it refuses and how duplicates are counted are in section 7.

#### Measurement

##### `get_desired_agent_count`

| Argument | Type | Required | Default |
| --- | --- | --- | --- |
| `max_agents` | integer | no | `null` |
| `project_id` | string | no | `null` |

**Reply:** `success`, `project` (`id` and `name`), `desired_agent_count`, `unclaimed_tasks`, `in_flight_tasks`, `max_layer_width`, `total_tasks` and `max_agents`.

**Rules.**
It describes the project that `project_id` names, or the server's active one; `project` says which (5.2.0).
An unknown project is refused with `error_code: "project_not_found"`.
It is the kernel's live signal for how many workers the current board could use, so a launcher can add workers as the frontier widens.

### 3.2 Operator tools, outside the door

These are kernel code that a person running a server uses.
They are served and they work, but they can change in any release, and an extension must not depend on them.

| Group | Tools |
| --- | --- |
| Access | `authenticate` |
| Project administration | `list_projects`, `select_project`, `switch_project`, `get_current_project`, `remove_project`, `update_project`, `sync_projects`, `discover_planka_projects` |
| Board administration and health | `unassign_task`, `list_registered_agents`, `get_all_board_tasks`, `check_task_dependencies`, `check_assignment_health`, `check_board_health`, `get_usage_report`, `get_optimal_agent_count`, `list_project_history_files` |
| Diagnostics | `diagnose_project`, `capture_stall_snapshot`, `replay_snapshot_conversations` |

## 4. The seed spec

A seed spec is one entry of `options.tasks` on `create_project` or `create_tasks`.
The kernel puts the card on the board exactly as written.
The validator is `validate_seed_specs` in `src/integrations/seeded_tasks.py`.

| Key | Type | Required | Meaning |
| --- | --- | --- | --- |
| `name` | string | yes | the card's name, unique in the call |
| `description` | string | no | what the card asks for |
| `id` | string over `[A-Za-z0-9_-]` | no | the card's final id; unique in the call and not already on the board |
| `task_type` | non-empty string | no | which kernel rules apply to the card (sections 5 and 6); default `task`, a plain card (4.0.0) |
| `inputs` | object | no | what the board hands the worker that claims the card |
| `depends_on` | list of strings | no | other cards, by name or id, in the call or already on the board |
| `labels` | list of strings | no | free labels; `case:<id>` groups cards for `export_case` |
| `completion_criteria` | list of strings | no | what done means, in words |
| `acceptance_criteria` | list of strings | no | what the work is checked against, in words (3.1.0) |
| `estimated_hours` | positive number, or 0 for a card that starts done (4.2.0) | no | default `1.0` |
| `priority` | `low`, `medium`, `high` or `urgent` | no | which card is offered first (section 6); default `medium` |
| `source_type` | non-empty string | no | the caller's word for where the card comes from; default `seeded` (3.2.0) |
| `source_context` | object | no | what else the caller wants kept with it (3.2.0) |
| `status` | `todo` or `done` | no | what the card starts as; default `todo` (3.2.0) |

Any other key is refused.
A dependency is resolved against names in the same call first, then ids in the same call, then the board.
A cycle is refused, naming its path.

**Where a card comes from (3.2.0).**
`source_type` and `source_context` stay on the card as given, and a reader finds them under those names in the `tasks` table of `kanban.db` (section 8).
Neither changes that the card was seeded: it is still taken exactly as written, whatever its `source_type` says.
The kernel keeps its own record of a card in `source_context` too, so these keys are refused there: `seeded`, `caller_id`, `task_type_given`, `evidence`, `refused_attempts`, `blocker`, `stranded_assignment`, `degraded_upstreams`, `verification_check`, `verification_contract` and `verification_option`.
A few words still mean something to the kernel, because the planner of marcus-software writes them: the source types `project_about`, `pre_fork_synthesis` and `composition_synthesis`, and the keys `declared_files` (a list of file names, refused when it is anything else), `responsibility`, `contract_file`, `product_intent` and `scaffold_path`.
They leave with Track C, so an extension uses words of its own.

**A card that starts done (3.2.0).**
It is for a card that holds something to read and asks for no work, such as a note about the project.
No agent is offered it, and a card that depends on it does not wait.
A card closes only with what its type asks for (section 6), and one that starts done has shown nothing, so it is refused for a type the project declares (section 5) and for `approve`, which a person closes.
On a project that declares types it has to name its `task_type`, so that it is plain which it is.
It is refused too when it depends on a card that is not done, in the call or on the board, or, on a project made with `verification_cards`, on a card whose check is not done.

Example, from a citation case:

```json
{"id": "tow-0001-find", "name": "Find the source of tow-0001", "task_type": "find",
 "inputs": {"case_id": "tow-0001", "query": "..."}, "labels": ["case:tow-0001"]}
```

## 5. The task-type declaration

A project declares the card types it uses in `create_project(options.task_type_registrations)`, keyed by type name (ADR-0013 K2).
It is validated before anything is written, by `validate_task_type_registrations` in `src/core/project_registry.py`, and stored on the project's record.

| Key | Type | Meaning |
| --- | --- | --- |
| `evidence_schema` | object | `{"type": "object", "required": [...]}`; a completed card of this type must report evidence with every field in `required` |
| `verifies_task_type` | string | this type checks cards of the named type; it turns on offer-time eligibility (section 6) |
| `checks_injectable` | boolean | whether a verification extension may inject checks into this type (ADR-0013 K4) |
| `injected_checks` | list of `{name, description}` | the injected checks; allowed only when `checks_injectable` is `true` |
| `requires_source_tree` | boolean | `false` says the type's work produces no source files (ADR-0013 K3); kept for the project's own checkers, and not read by the kernel since 2.20.0 |
| `offered_to_roles` | list of strings | a card of this type is offered only to an agent whose registered `role` is one of these (section 6) |
| `required_skills` | list of strings | a card of this type is offered only to an agent whose registered `skills` include all of these (section 6) |

The citation verifier's declaration is the worked example, `TASK_TYPE_REGISTRATIONS` in `citation_verifier/runner.py` of [painted-porch/citation-verifier](https://github.com/painted-porch/citation-verifier):

```json
{"find":   {"evidence_schema": {"type": "object", "required": ["headline", "publisher", "date", "url"]}},
 "verify": {"evidence_schema": {"type": "object", "required": ["verdict", "checks"]}, "verifies_task_type": "find"}}
```

**Declare every type you want a rule applied to.**
A type the project does not declare is an ordinary card, whatever it is called: its close is not evidence-gated, it is offered to any agent, and its evidence is neither recorded nor handed off.
The kernel knows one type name of its own, `approve`, because the approval rule is the kernel's (section 6); declaring `approve` as well adds an evidence gate to it.
`offered_to_roles` and `required_skills`, when present, must each be a non-empty list of non-empty strings; a single string or an empty list is refused with the project.
Leave a key out to offer the type to every agent.

Before version 2.2.0 (#941) the kernel applied the evidence gate, the self-check exclusion and the handoff to `find`, `verify` and `synthesize` by name, on a project that declared nothing.

## 6. The rules the kernel enforces on cards

These are the guarantees an extension builds on.
Each is a mechanism in the kernel; the policy it applies comes from the project's declaration.

**The evidence gate checks shape, never meaning.**
At close, a card of a declared type must report every field its `evidence_schema` requires, or the close is refused with the missing fields named.
An agent that holds a card may be refused twice; the third refusal ends the card as `declined`, exactly as `request_task_decline` does, and a comment on the card says that the kernel did it and which fields were missing.
The count starts again when the card is sent back or its lease lapses.
A report from an agent that no longer holds the card is refused in the same way, is not counted, and never ends the card.
The kernel never reads what a field says, so a verify card whose verdict is "rejected" closes exactly as a passing one does.
Anything that should happen only on a passing verdict is the extension's own action.

**Handoff.**
When a card of a declared type, or an approval card, closes with evidence, its evidence and its own inputs, minus the `raw` field, are copied into the `inputs` of every card that depends on it.
A dependent's seeded inputs are never overwritten.
When a card is sent back and closes again, only the keys it contributed last time are replaced (ADR-0013 K7).
The kernel does not say where a card's work starts in git, since it does not look at git (#971); a verifier that needs to know finds out itself.
An agent's evidence may not write any key beginning `baseline_commit.`: such fields are dropped, so an agent cannot tell a verifier where its own work, or another's, starts.
Contracts 2.8.0 to 2.14.0 wrote that key themselves, so a board from then may still hold some.
The handoff is the only way upstream results reach a downstream worker.

**Offer-time eligibility.**
A card whose type verifies another type is never offered to the agent that closed the card it checks, nor to any agent registered with that agent's vendor (ADR-0013 K12).
The reply that hands it out and its `get_task_context` reply carry its own `inputs` and nothing the author of the checked work logged: no decision, no artifact, no reasoning (section 3, #1162).
The refused agent sees the ordinary no-task reply, so the rule cannot be probed.
An approval card is offered only to an agent registered with `principal: "human"`, and every other card only to `principal: "agent"`.
A card whose type names `offered_to_roles` is offered only to an agent whose registered `role` is one of them, and one whose type names `required_skills` only to an agent whose registered `skills` include all of them (#1115).
This holds for approval cards too, among the humans they are offered to.
Names are compared after trimming surrounding spaces and ignoring case, and must then match exactly.
The declaration read is the card's own project's, so two projects may give the same type different rules.
A card no registered agent may take waits on the board; the drain verdict counts it as claimable, so the project is not reported finished while it waits.

**Who may finish a card.**
A card is finished by an agent that was given it.
An agent whose claim ended before it reported, because its lease lapsed or the card was released, may still finish the card while nobody else holds it and it holds no other card; the kernel remembers who was given each card, across a restart too.
An agent that was never given the card is refused with `status: "never_claimed"`.
Sending work back voids the earlier claims on the cards that check it (section 3, `request_task_redo`).
The self-check rule above is applied again here: the author of the work, or an agent of its vendor, is refused with `status: "self_check_refused"`, and the card stays on the board for somebody else.
The finished card names the agent that finished it.

**Which card is offered first.**
Among the cards an agent may take, the most urgent is offered first: `urgent`, then `high`, `medium` and `low`.
A card counts as being as urgent as the most urgent unfinished card that depends on it, directly or through others, so an urgent card is never left behind a less urgent card that something else is keeping back.
Between equally urgent cards, the one that more unfinished cards directly depend on goes first, and then the oldest.
Only the dependencies the cards declare count.
One exception remains, for software building: a card whose name or label contains `deploy`, `release`, `production`, `launch` or `rollout` waits while the agent can be offered anything else.

**Dependencies.**
A card is offered only when every card it depends on is done.
A declined or blocked dependency keeps it unclaimable, except for a best-effort integration card.
The gate reads a dependency's status, not its verdict, which is why sending work back also resets the cards that check it (section 3, `request_task_redo`): otherwise closing such a card would release the cards that wait on it while the work it checked is being redone.

**The kernel puts no work anywhere.**
A card's close records its evidence and hands it on; it moves no branch and changes no file of the project (#969).
A close does not look at git either: a completion whose agent committed nothing is accepted, and rejecting it is the business of the card that checks the work, which receives the reported commit (#970).
Where work goes once it has been checked, `main` for software, is the extension's business: the verifier's, for the cards `verification_cards` writes.
A project with no verifier must bring its agents' branches together itself.
Nor does the kernel know where an agent's work is (#972).
When a card is recovered after its holder went silent, sent back, or finished by two agents, the next agent is told who worked on it before and what they reported, and nothing else: an extension's own worker instructions must say how to find another agent's work.

**One holder at a time.**
A card is offered only while the board says it is to do.
A card an agent holds is not offered to another agent, and a card that is done is not offered again unless it is sent back with `request_task_redo`.
The kernel asks the board for the card again at the moment it hands it out, so this holds however many agents ask at once.

**Projects side by side.**
One server serves the agents of all its projects at once.
An agent is offered the cards of the project it is registered to, and every call about a card works on that card's own project.
It reaches no card of another project: for its calls there is no such card.
The server's active project is only what a call that names no project is about; making or opening another one changes nothing for an agent.
When a project is over, only its own agents are told `BOARD_DRAINED`.

**Leases and fencing.**
A claim is a lease that expires when the holder goes silent; the card is then offered again with a higher `lease_epoch`.
This holds for the cards of every project, whichever one is active.
An agent that waits for a person holds it with `request_task_park` (section 3).
A completion carrying an epoch older than the card's current one is refused as stale (ADR-0012 D11).
A report carrying no epoch cannot be fenced this way and falls back to the rule on who may finish a card, so always send the epoch you were given.

**Every write is stamped from the registration.**
The project of every decision, opinion, artifact, cost row and conversation line comes from the writing agent's `register_agent`, never from the server's active project (ADR-0013 K6).
An artifact logged without an `agent_id` (section 3) has no writing agent, and goes to the project of its card.

## 7. Cost on task completion

A worker that calls a model with its own key is the only party that knows what its card cost.
It reports those calls on the progress report it already sends, `report_task_progress(cost=[...])`, and the kernel records them in the cost ledger at once, so a dashboard shows spend while the run is still going (issue #742).

Each entry of `cost` is one model call, or, with `aggregate`, the totals of several.

| Key | Type | Required | Meaning |
| --- | --- | --- | --- |
| `seq` | string or integer | yes | the call's id, stable if the same call is sent again |
| `at` | ISO-8601 string | yes | when the call was made |
| `provider` | string | yes | for example `anthropic` |
| `model` | string | yes | for example `claude-haiku-4-5` |
| `input_tokens`, `output_tokens` | non-negative integer | no | default 0 |
| `cache_read_tokens`, `cache_creation_tokens` | non-negative integer | no | default 0 |
| `cache_creation_1h_tokens` | non-negative integer | no | default 0; how many of `cache_creation_tokens` were written to the one-hour cache, which costs twice the input price where the five-minute cache costs 1.25 times it; never more than `cache_creation_tokens` |
| `aggregate` | boolean | no | default `false`; `true` says the record sums several model requests (for example a launcher's totals for a whole session), so a price that depends on one request's prompt length, such as Claude Haiku 5.5's higher price for a prompt over 100,000 tokens, is not applied to it |
| `reasoning_tokens` | non-negative integer | no | when the provider counts them separately |
| `usd` | non-negative number | no | the worker's own price for the call |
| `priced_by` | string | no | whose price table produced `usd` |
| `api` | string | no | the call's endpoint label |
| `basis` | `attested` or `vendor_usage_block` | no | default `attested`; `vendor_usage_block` says the numbers are the provider's usage block, relayed untouched |
| `reported_by` | `agent` or `harness` | no | default `agent`; `harness` says a process other than the model relayed the numbers |

**What the kernel stamps.**
The agent is the caller, the card is the report's `task_id`, the project is the agent's registration, the run is the project's run that was open when the report arrived (or `"unassigned"` when none was), so a completion that drains the board still lands in its own run, and the attribution is `held`.
A record that tries to set any of these is refused.

**The receipt.**
The reply's `cost` key carries `recorded: true`, `run_id`, `batch_id`, `accepted`, `already_present` and `rejected`; each `rejected` entry carries `index` and `reason`, and `index` is the record's position in the list you sent.
A record with a bad field is refused by itself, and the rest still land.
An entry that is not an object at all, or a `cost` that is not a list, fails the whole call at the transport, as any argument of the wrong type does, and nothing in the report is applied.

**When nothing is recorded.**
The receipt carries `recorded: false` and a `reason` when the board refused the report, when the agent is not registered to a project, or when the server has no cost store.
A refused report records nothing, the same rule the opinion marker follows.
Send the same records again with your next report: records are deduplicated on run, agent and `seq`, so a resend is never counted twice and appears as `already_present`.

**Cost outside a progress report.**
Not every model call has a progress report to ride on: a session that asked for work and got none, an agent that only posts opinions, a planner that holds no card, and any worker whose launcher sees its token counts when the worker does not.
`report_cost(agent_id, cost=[...])` takes those calls (issue #1116).
Each entry of `cost` is the record above, under the same rules: a record with a bad field is refused by itself, and a record that tries to set a stamp is refused.

**What the kernel stamps for `report_cost`.**
The agent is `agent_id`, and the project is that agent's registration.
The card is the call's `task_id` when it gives one, and the row's attribution is then `held`; with no `task_id` the row has no card and its attribution is `between_tasks`.
A `task_id` must be a card on the agent's project board that is assigned to that agent; a finished card keeps its assignee, so a report made after the work is done is accepted.
With `controller: true` the row's attribution is `controller` and the row is filed under the planner role, never against a card; a controller call that names a `task_id` is refused.
The run is the project's open run when the call arrives; when none is open it is the project's most recent run, and `"unassigned"` only when the project has never had one.
A launcher reports a session after it ends, and the last completion may have closed the run a moment earlier, which is why this rule differs from the progress report's.
`reported_by` defaults to `agent`, and to `controller` on a controller call.

**One ledger, one duplicate rule.**
Both ways in deduplicate on run, agent and `seq`, so a call sent on a progress report and sent again through `report_cost` is one row, and the second receipt counts it as `already_present`.

**When `report_cost` records nothing.**
`success` is `false`, `error` says why, and `cost` carries `recorded: false` with the same `reason`.
That happens when the agent is not registered to a project, when the `task_id` is not that agent's card or the board could not be read to check it, when a controller call names a card, or when the server has no cost store.

**What the numbers mean.**
Every reported row is labelled testimony: `basis` and `reported_by` travel with it into `get_cost_summary` and the `costs` of `export_case`.
Marcus prices each row itself, from its token counts and Marcus's price table; your `usd` is stored as `reported_usd` beside it and never overrides it.

Worked example, from the live check for this document: a finder reported one call (3,012 input and 410 output tokens, its own price $0.0382) on an in-progress report, then sent that call again with a second one (100 and 20 tokens) on its completion.
The ledger held one row after the first report and two after the second, the receipt said `accepted: 1, already_present: 1`, and `get_cost_summary` priced the two rows at $0.005262 with Marcus's Haiku 4.5 prices.

## 8. What a reader may read from a kernel's data directory

A reader such as Cato does not call the kernel; it reads the files one kernel instance writes.
One kernel instance writes everything under one directory, its **data directory**, chosen by `MARCUS_DATA_DIR` (issue #792, resolved in `src/core/paths.py`).

**Point the reader at the data directory itself.**
A reader configured with a path must read that path, never its parent with `data` appended; a data directory need not be named `data` (Cato issue #54).

| Path, relative to the data directory | What it holds | Format |
| --- | --- | --- |
| `kanban.db` | the board: cards, dependencies, labels, comments | SQLite; tables `tasks`, `task_dependencies`, `task_labels`, `comments`, `projects` |
| `marcus.db` | the kernel's records: `task_metadata`, `events`, `project_config`, `task_outcomes`, `decisions`, `artifacts` | SQLite; one table `persistence(collection, key, data, stored_at)` with JSON in `data` |
| `marcus_state/projects.json` | the project registry: registry id, name, provider, provider config | JSON object keyed by registry id, plus `active_project` |
| `project_history/<project_id>/decisions.json`, `artifacts.json` | each project's decisions and artifacts | JSON |
| `logs/conversations/conversations_<stamp>.jsonl` | what the kernel told each agent and what each agent said back | JSON lines; each line carries `timestamp`, `conversation_type` (such as `pm_to_worker` or `worker_to_pm`), `worker_id`, `message` and `metadata`, which carries `project_id` and `task_id` where they apply |
| `logs/conversations/decisions_<stamp>.jsonl` | the kernel's own decisions, with their rationale | JSON lines; each line carries `timestamp` and `conversation_type` |
| `logs/conversations/realtime_<stamp>.jsonl` | server events as they happen: registrations, task requests and assignments, state refreshes | JSON lines; each line carries `timestamp` and `type` |
| `logs/agent_events/agent_events_<YYYYMMDD>.jsonl` | agent events: registrations, task requests, progress | JSON lines; each line carries `timestamp`, `event_type` and `data` |
| `costs.db` | the cost ledger, when `MARCUS_DATA_DIR` is set | SQLite; tables `token_events`, `runs`, `model_prices`, `project_names`, `task_names`, `project_budgets`; views `v_event_cost`, `v_event_cost_inclusive` |

**Where the cost ledger is.**
With `MARCUS_DATA_DIR` set, each instance writes its own `costs.db` inside its data directory.
With it unset, every instance on the machine shares `~/.marcus/costs.db`.
A reader watching several instances therefore reads one `costs.db` per configured data directory, and keeps each row tagged with the instance it came from (Cato issue #52).

**Where the logs are.**
The logs are under `logs/` in the data directory, one file per server start (`<stamp>` is its UTC start time, `YYYYMMDD_HHMMSS`) or, for agent events, one file per UTC day.
A reader reads every file of a kind and keeps the lines that carry its project's `project_id`; the files are appended to while the server runs.
A run made with a kernel older than 2.1.0 wrote them into the code checkout (`<checkout>/logs/`) instead.

**Read only.**
A reader opens these files read-only and never writes them.
Every other file under the data directory (`assignments/`, `audit_logs/`, `backups/`, `cache/`, `server.pid`) is kernel-internal and outside the door.
Column and key names inside these files are part of the door only where this table names them; adding a column is a MINOR change and removing one is a MAJOR change.

## 9. Known gaps in version 2.2.1

Writing this contract against a live server found the following.
Each is a real limit of the door today, and each has a follow-up.
Version 1.0.0 listed two more, both closed by 2.0.0 (#1014): `create_tasks` and `get_project_status` acted on the server's active project, and the name `create_project` replied with did not find the project.
Version 2.0.1 listed one more, closed by 2.0.2 (#1022): a server seeded after it started held no leases, so no report was fenced and a dead agent's card was never recovered.
Version 2.0.2 listed one more, closed by 2.0.3 (#1023): `add_project` registered a SQLite board as `<config.project_id> - Main Board`, with the Tow experiment's tags, whatever the call sent.
Version 2.0.3 listed one more, closed by 2.0.4 (#1024): on a seeded project, `summary` counted one task, `tasks` with a `status` found none of the done cards, and `agent_history` refused an agent registered to the project.
Version 2.1.0 listed one more, closed by 2.2.0 (#941): a project with no declaration fell back to three built-in type names, `find`, `verify` and `synthesize`.
Every version up to 5.0.1 listed one more, closed by 5.1.0 (#1227): a server offered work only from its active project.

1. **`create_project` requires `options.project_root` even for a board with no code.**
   It is a software-building requirement and leaves with Track C (step 8a); until then, pass any absolute directory.
2. **`request_next_task`'s `instructions` carry software-building text** (a test-driven workflow, a commit duty).
   It leaves with Track C (steps 8b.2 and 8b.3).
3. **Two boards with the same card ids share their claims and documents on one server** (#1240).
   `create_project` refuses an id that is on the board already, so this needs boards in files of their own, registered with `add_project`.
   A card is not offered while the other project's card of that id is held, and a document logged for one can be given to an agent of the other.
   Until then, give the cards of such boards different ids.

## 10. How to verify this document

1. `pytest tests/unit/marcus_mcp/test_kernel_contract_surface.py -q`: every served tool is in one tier, stdio and HTTP agree on every shared tool, and this document's version and tool headings match `src/marcus_mcp/kernel_contract.py`.
2. `python ~/marcus-experiments/kernel-contract-live-check/live_check.py <checkout> <out-dir>`: a real server with the model off calls every contract tool across four small projects, reads the cost ledger while the run is open, and compares stdio with HTTP; it must print `verdict: PASS` and record zero model-provider calls.
3. `python ~/marcus-experiments/caller-project-live-check/live_check.py <checkout> <out-dir>`: two projects on one server, and every way of naming a project on `create_tasks` and `get_project_status`; each card's project is read straight from the board file. It must print `PASS` and record zero model-provider calls.
4. `pytest tests/contract -m contract`: the contract test suite (#940), about 140 tests against one real server with the model off, in about ten seconds.
   It fails when anything here changes without a version bump, and it runs on every pull request as the must-pass `Kernel Contract` job.

## Related

- Issue #939 (this document, 1.0.0), issue #1014 (2.0.0), issue #940 (2.0.1 and the contract test suite), issue #1022 (2.0.2), issue #1023 (2.0.3), issue #1024 (2.0.4 and 2.1.0), Track A3 #941 (2.2.0), epic #938, Track A4 #942 (2.2.1).
- Issues #1022, #1023 and #1024: the gaps the contract test suite found.
- Issue #742 (cost on task completion), Cato issues #52 and #54 (readers of a data directory), #889 (schema drift guard), PR #919 (the MCP-only write path), PR #867 (the usage-ingestion API).
- `docs/architecture/extension-contract.md`, `docs/architecture/building-an-extension.md`, `docs/architecture/adr/0013-kernel-and-extensions.md`.
- `src/marcus_mcp/kernel_contract.py`, `tests/unit/marcus_mcp/test_kernel_contract_surface.py`.
