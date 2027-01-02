# Checking and merging an agent's code

This page says what happens to code between an agent's commit and the `main` branch, and which part of the system does each step today.

## Who does what today

The kernel is the board and its rules; the launcher is the script that starts agents.
The **verifier** is a separate agent, from [marcus-software](https://github.com/painted-porch/marcus-software), that checks finished cards. It runs commands and tests, and asks an AI model one thing: whether the code does what its card asks for.

| Step | Runs in | Leaving the kernel with |
| --- | --- | --- |
| Give each agent its own working folder and branch | the launcher | never in the kernel |
| Write the starting files | the planner, in marcus-software | done |
| Compare the interface documents | the kernel, before the cards are written | [#992](https://github.com/painted-porch/marcus/issues/992) |
| Review a builder's code | the verifier | already out, since [#976](https://github.com/painted-porch/marcus/issues/976) |
| Start the finished product | the verifier | already out, since [#981](https://github.com/painted-porch/marcus/issues/981) |
| Reject a card whose builder committed nothing | the verifier | already out, since [#970](https://github.com/painted-porch/marcus/issues/970) |
| Run the check commands | the verifier | already out |
| Put the work on `main` | the verifier | already out, since [#969](https://github.com/painted-porch/marcus/issues/969) |

**Work reaches `main` only after its check.**
Closing a builder's card moves no branch, so a project with no verifier ends with nothing on `main` unless you bring the branches together yourself.

## Before the first card: folders and branches

`create_worktree` in `dev-tools/experiments/runners/worker_host.py` gives each agent a git worktree, a second working folder that shares the same repository.
It sits at `worktrees/<agent id>` beside the project folder, on the branch `marcus/<agent id>`.
An agent's id ends in the beginning of its project's, as in `agent_unicorn_1-3f2a9c1b`, so several runs can share one server.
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

**The kernel does not check that anything was committed.**
A report with no commits is accepted, and the verifier rejects the card afterwards.

**The kernel does not look at the code either.**
It runs none of the builder's tests and asks no model about them; the review below is the verifier's.
**In a project with no verifier nobody does**: a card closes on its agent's word.
Marcus says so when it can tell; [Without the launcher](#without-the-launcher) shows how to start one.

### The finished product

The integration card tells its agent to run the whole product and fix what is broken.
Its evidence must carry `start_command`, the command that starts the product, or null when there is nothing to start; a server also needs `readiness_probe`, a command that succeeds once the server answers.
The verifier then starts the product with it, in a clean checkout of that card's commit, after the commands of the check card.
A product that does not start is sent back.
`_start_sentence` in `src/integrations/verification_cards.py` is what the agent is told, and `marcus_software/product.py` in marcus-software is what starts the product.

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

**The review** runs the Python and JavaScript tests the builder changed, and those with the name and place of a changed file, and asks a model through Claude Code whether the code does what the card asks for.
What the card asks for is on the check card, as `checked_card`.

| The card's own tests | The model | The work |
| --- | --- | --- |
| fail | is not asked | goes back |
| pass | finds a fault | passes, and the fault is in the check's evidence |
| there are none | finds a fault | goes back, at most twice, and not twice for the same fault |
| pass, or there are none | cannot be asked | passes, and the evidence says that nobody reviewed it |

Work in files the review cannot read (SQL, shell scripts, settings) passes as if the model could not be asked.
A model's word alone never uses up a card: when no redo is left and only the model objects, the work passes.
The model has to quote the code it finds fault with, and a fault whose quote is not in the file it names is thrown away.
It uses the Claude subscription of whoever runs Marcus.
`verification.review: false` in `config.yaml` turns it off.

Only the files changed since the card's start are put on `main`.
Where there is no recorded start, the verifier measures from the last commit the work shares with `main`.
An agent's branch may also hold work that was refused, and that stays behind.
The code is `marcus_software/verifier.py`, `marcus_software/review.py` and `marcus_software/landing.py` in the marcus-software repository.

Cards added later, with `create_tasks`, get their checks too, with the commands the project was created with (`add_checks_to_added` in the same file as `add_verification_cards`).

## What a run came to

When every session has gone home, the launcher judges the run (`judge` in `dev-tools/experiments/runners/run_report.py`).
It reads the board, and the verdicts in the verifier's log.

| Result | When |
| --- | --- |
| success | every card is done, and the verifier's log holds its passing checks |
| failed | any card is not done; a check that was given up leaves such a card behind |
| unknown | the board or the verdicts could not be read |

It prints the result with what led to it: work that was sent back, by whom and why, who started the finished product, and code that nobody reviewed.
The same is kept in `result.json` in the experiment's folder.
The launcher exits 0 only for a success.

## Without the launcher

The launcher turns the check cards on and starts a verifier.
If you start the server and the agents yourself, do both yourself:

1. Create the project with the option, naming the command that tests it, and the roles your builders register with:

   ```json
   {"verification_cards": {"commands": ["python -m pytest -q"], "builder_roles": ["developer"]}}
   ```

2. Install marcus-software in some Python: `pip install git+https://github.com/painted-porch/marcus-software`.
3. Start the verifier beside your agents, and leave it running until the board is finished:

   ```bash
   python -m marcus_software.verifier --review --url http://localhost:4298/mcp \
     --project-id <project id> --repo <project folder>
   ```

   `--review` has it review the code as well, through Claude Code on your subscription; leave it out to run the commands only.

Marcus warns you in two cases:

| What is missing | Where Marcus says it |
| --- | --- |
| The project has cards that hold code and no check cards | `warnings` in the reply to `create_project`, and the server log |
| There are check cards, and no registered agent may take them | the server log (`NO VERIFIER`) and an `operator_needed` event, the first time a card is closed whose check nobody may take |

In the second case nothing is lost: the check waits, with everything behind it, until a verifier starts.
Cards added later to a project without checks get the same warning, in the reply to `create_tasks`.

## What to change where

| You want to change | Start in |
| --- | --- |
| Which cards are reviewed | `marcus_software/validation/task_filter.py`, in the marcus-software repository |
| How tests are found and run, and what the model is asked | `marcus_software/validation/work_analyzer.py`, there too |
| When the review sends work back | `marcus_software/review.py`, there too |
| How often a card can be sent back | the constant `MAX_TASK_REDO_COUNT`, near the top of `src/marcus_mcp/tools/task.py` |
| What lands on `main` | `marcus_software/landing.py`, in the marcus-software repository |
| Which cards get a check, what it carries, and the warning when there are none | `src/integrations/verification_cards.py` |
| The warning when nobody may take a check | `_warn_if_nobody_may_check` in `src/marcus_mcp/tools/task.py` |

Check the issue in the first table before a large change, because the code may be about to move.

## Taking over another agent's work

A builder may take a card that another agent started, or that was sent back.
Marcus tells it who held the card and quotes what that agent reported.
How to find that work in git is in the builder's own instructions, the section "ANOTHER AGENT'S WORK" of `prompts/Agent_prompt.md`: the reported commit, or else the branch `marcus/<agent id>`.
A worker of another kind, such as one that writes pages, needs a section like it for its own kind of work.
