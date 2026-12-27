# Checking and merging an agent's code

This page says what happens to code between an agent's commit and the `main` branch, and which part of the system does each step today.

## Who does what today

The kernel is the board and its rules; the launcher is the script that starts agents.
The **verifier** is a separate agent, from [marcus-software](https://github.com/painted-porch/marcus-software), that checks finished cards and calls no AI model.

| Step | Runs in | Leaving the kernel with |
| --- | --- | --- |
| Give each agent its own working folder and branch | the launcher | never in the kernel |
| Write the starting files | the kernel, in the decomposer | [#992](https://github.com/painted-porch/marcus/issues/992) |
| Compare the interface documents | the kernel, before the cards are written | [#992](https://github.com/painted-porch/marcus/issues/992) |
| Review a builder's code: the validation gate | the kernel, and the verifier too | [#976](https://github.com/painted-porch/marcus/issues/976) |
| Check a finished product: the smoke gate | the kernel | [#981](https://github.com/painted-porch/marcus/issues/981) |
| Reject a card whose builder committed nothing | the verifier | already out, since [#970](https://github.com/painted-porch/marcus/issues/970) |
| Run the check commands | the verifier | already out |
| Put the work on `main` | the verifier | already out, since [#969](https://github.com/painted-porch/marcus/issues/969) |

**Work reaches `main` only after its check.**
Closing a builder's card moves no branch, so a project with no verifier ends with nothing on `main` unless you bring the branches together yourself.

## Before the first card: folders and branches

`create_worktree` in `dev-tools/experiments/runners/worker_host.py` gives each agent a git worktree, a second working folder that shares the same repository.
It sits at `worktrees/<agent id>` beside the project folder, on the branch `marcus/<agent id>`.
One agent keeps the same folder and branch for all its cards.
Between cards the session script makes the folder's files exactly what `main` holds; the agent's earlier commits stay in the branch's history.

**Files left uncommitted are kept, not lost.**
Before the script clears the folder, it saves them as a commit named `refs/marcus/leftover/<agent id>/<chore number>`.
Work that was staged and is no longer what the files hold is saved beside it, with `-staged` added to the name.
`git for-each-ref refs/marcus/leftover`, run in the project folder, lists them, and `git cherry-pick` brings one back.
If they cannot be saved, the session stops and leaves them where they are.
`keep_leftovers` in the script that `build_session_script` writes, in `dev-tools/experiments/runners/session_launcher.py`, does this.

The kernel relies on those exact names.
If the branch does not exist, the agent works directly in the project folder, and nothing records where a card's work starts.
The name `main` is fixed in the code too, so the repository must use it.
The starting files are described in [from a description to cards](from-description-to-cards.md).
The launcher waits for them before it makes the worktrees, so every agent starts with them.

## When a card is taken

The kernel starts no git and keeps no record of where a card's work starts.
The session script does: before each new card it names the commit the branch is on, `refs/marcus/start/<branch>/<chore number>`.
Everything after that commit belongs to the card, and the verifier measures the work from it.
A commit is made for the purpose, so it is never one that another card reported; only a branch with nothing of its own starts on `main`'s own commit.
`start_from_main`, in the script that `build_session_script` writes in `dev-tools/experiments/runners/session_launcher.py`, does this.

Marcus also holds back a card when another agent's card has declared the same file.
`FileLockRegistry` in `src/core/file_lock_registry.py` keeps the list, which comes from the card's `declared_files`.
It covers only declared files, so it reduces conflicts and does not prevent them.

## When the agent reports it is finished

`_record_progress` in `src/marcus_mcp/tools/task.py` runs these steps in this order.
The general checks, such as whether the agent still holds the card, come first and are in [the life of one card](../work-on-marcus/life-of-a-card.md).

| Step | Applies to | Where |
| --- | --- | --- |
| Typed evidence is complete | cards of a declared type | `_apply_typed_evidence_gate` in `src/marcus_mcp/tools/task.py` |
| The validation gate | builders' cards | `_validate_task_completion` in `src/marcus_mcp/tools/task.py` |
| The smoke gate | the integration card | `_run_product_smoke_gate` in `src/marcus_mcp/tools/task.py` |

**The kernel does not check that anything was committed.**
A report with no commits is accepted, and the verifier rejects the card afterwards.
A project with no verifier gets no such warning.

### The validation gate

`should_validate_task` in `src/ai/validation/task_filter.py` picks the cards by label, and the card's type must also be `implement`.
A subtask is judged by its parent card's labels.
Composition cards, and cards the description check added, carry no builder label and are not reviewed.

`WorkAnalyzer` in `src/ai/validation/work_analyzer.py` then looks at the agent's worktree and does two things:

1. It runs the Python and JavaScript tests the builder changed, and those with the name and place of a changed file, with a limit of 30 seconds for each language. All of them have to pass.
2. It asks a model whether the code meets the card's criteria.

| Tests | Model's review | Result |
| --- | --- | --- |
| passed | anything | accepted; the review is only logged |
| failed, or took too long | anything | refused |
| none matched, or no test runner found | decides | the review's answer |

If there are no source files to review, the report is refused without either step.

The model has to quote the code it finds fault with.
A complaint that cites a file or line that does not exist, or quotes code that is not in that file, is thrown away before the answer is used (`_verify_citations`).

**The gate does not hold a card forever.**
A refusal goes back to the agent to fix.
If the next report draws the same complaints, or the card has already been refused three times, Marcus accepts it and marks the reply `validation_escalated`.
If the gate itself crashes, the card is accepted, the reply says `validation_unavailable`, and an `operator_needed` event is logged.
So a finished card is not proof that its review passed; look for those two values.

### The smoke gate

The name promises more than the gate does.
The integration card tells its agent to run the whole product and fix what is broken, and Marcus takes the agent's word for it.
It logs `ACCEPTED ON SELF-REPORT` each time.

Marcus checks only proof the agent chooses to send:

- `verifications`, a list of commands, which Marcus runs with `verify_verification_specs` in `src/integrations/product_smoke.py`; one failure refuses the report.
- `evidence`, such as a page's HTML, which Marcus judges for some kinds of product; after two refusals the next failure blocks the card.

`start_command` is accepted by the tool, and its help text calls it required, but the gate no longer runs it.
The commands run in the project folder, which is `main` without this card's own work.
If the project folder cannot be found, the card is parked with its agent, the reply says `smoke_gate_unavailable`, and an operator is asked to fix the setting.

## Check cards

Every card a builder works on is followed by a check card, when the `verification_cards` option is on.
A launched run always turns it on and starts one verifier.
`add_verification_cards` in `src/integrations/verification_cards.py` writes the cards.

| Builder's card | Its check | What the verifier runs |
| --- | --- | --- |
| `implement` | `verify` | `commands` |
| `integration` | `verify-product` | `product_commands`, or `commands` when there are none |
| `documentation` | `verify-documentation` | nothing |
| `design`, when an agent works on it | `verify-design` | nothing |

The commands come from the `verification` block of the run's `config.yaml`, never from the builder and never from a model.
`parse_verification` in `dev-tools/experiments/runners/verification.py` reads that block.
Before any builder starts, `check_the_checks` in `dev-tools/experiments/runners/session_launcher.py` runs each command once on `main` and stops the run if one fails.
A new app has no tests yet, so a test runner that finds none is accepted at that moment, when the project holds files in the runner's language.
`no_tests_yet` in `dev-tools/experiments/runners/verification.py` decides this for pytest, unittest, Jest and Vitest.
After that, a finished card on which the runner finds no tests is sent back.

**With no commands, only the review looks at the work.**
The verifier then confirms that the builder committed something and reviews the code (below), and the launcher says so at the start.

### What the verifier does

1. The builder closes its card with evidence that names its branch and commit.
2. The verifier takes the check card, finds the card's recorded start in git, and looks for work of the builder's own since then. Taking in `main` does not count. It then runs the commands at that commit, in a working folder of its own.
3. If they pass and the card is an implementation card, it reviews the code.
4. If that passes too, it puts that card's changes on `main` and closes the check. Cards waiting on the check can now start.
5. If nothing was committed, a command fails, the review sends the work back, or the changes conflict with `main`, nothing reaches `main`. The verifier sends the builder's card back with `request_task_redo` in `src/marcus_mcp/tools/task.py`, which also resets the check.

**The review** runs the tests that belong to the card, and asks a model through Claude Code whether the code does what the card asks for.
What the card asks for is on the check card, as `checked_card`.

| The card's own tests | The model | The work |
| --- | --- | --- |
| fail | is not asked | goes back |
| pass | finds a fault | passes, and the fault is in the check's evidence |
| there are none | finds a fault | goes back, at most twice, and not twice for the same fault |
| pass, or there are none | cannot be asked | passes, and the evidence says that nobody reviewed it |

Work in files the review cannot read (SQL, shell scripts, settings) passes as if the model could not be asked.
A model's word alone never uses up a card: when no redo is left and only the model objects, the work passes.
It uses the Claude subscription of whoever runs Marcus.
`verification.review: false` in `config.yaml` turns it off.
Until [#976](https://github.com/painted-porch/marcus/issues/976) the kernel's own review still runs as well, when the builder closes its card.

Only the files changed since the card's start are put on `main`.
Where there is no recorded start, the verifier measures from the last commit the work shares with `main`.
An agent's branch may also hold work that was refused, and that stays behind.
The code is `marcus_software/verifier.py`, `marcus_software/review.py` and `marcus_software/landing.py` in the marcus-software repository.

A card added later with `create_tasks` gets no check, so nothing puts its work on `main`.

## What to change where

| You want to change | Start in |
| --- | --- |
| Which cards are reviewed | `should_validate_task` in `src/ai/validation/task_filter.py` |
| How tests are found and run | `WorkAnalyzer` in `src/ai/validation/work_analyzer.py` |
| How many refusals before a card is accepted | the constant `MAX_VALIDATION_RETRIES`, near the top of `src/marcus_mcp/tools/task.py` |
| What lands on `main` | `marcus_software/landing.py`, in the marcus-software repository |
| Which cards get a check, and what it carries | `src/integrations/verification_cards.py` |

Check the issue in the first table before a large change, because the code may be about to move.

## Taking over another agent's work

A builder may take a card that another agent started, or that was sent back.
Marcus tells it who held the card and quotes what that agent reported.
How to find that work in git is in the builder's own instructions, the section "ANOTHER AGENT'S WORK" of `prompts/Agent_prompt.md`: the reported commit, or else the branch `marcus/<agent id>`.
A worker of another kind, such as one that writes pages, needs a section like it for its own kind of work.
