# Onboarding: start here

This page is for a new session, human or model, that knows nothing about Marcus and has limited context.
Read it top to bottom once.
It tells you what the project is, where the live state is, the rules you must not break, how to pick up work, and how to hand it off.
It deliberately holds no status, because status goes stale; the Program board holds status.

Last checked against the repositories on 2026-12-06.

## 1. What Marcus is

Marcus is an open-source coordinator where independent AI agents pull tasks from a shared task board instead of being told what to do by a central scheduler.
The board is the only channel: agents choose their own work, decide for themselves how to do it, and communicate only by what they write to the board.
Marcus is being split into a small **kernel** (the board and its rules) and **extensions** (separate programs that use the kernel for one purpose).
The kernel is released as tagged versions on `main`, and every extension pins a release, never a commit; its README names the release it runs against.
The first kernel release is `v0.4.0` (2026-12-06, kernel contract 2.2.1); `gh release list --repo painted-porch/marcus --limit 1` shows the latest.

The current program of work is that split.
Its plan is [`MODULARIZATION-PLAN.md`](MODULARIZATION-PLAN.md); read it second.

## 2. Where the live state is

**The Program board is the record of truth:** <https://github.com/orgs/painted-porch/projects/1>.
If anything you remember, or anything in a document, disagrees with the board, the board is right.

```bash
# Every open item, with workstream and state. The default limit is 30 and the board is bigger.
gh project item-list 1 --owner painted-porch --limit 400 --format json \
  --jq '.items[] | select(.state != "Done") | "\(.workstream) | \(.state) | \(.content.number // "draft") | \(.title)"'

# The modularization program in its order, one step per line.
gh project item-list 1 --owner painted-porch --limit 400 --format json \
  --jq '[.items[] | select(.order != null)] | sort_by(.order)[] | "\(.order) | \(.state) | #\(.content.number) | \(.title)"'
```

The program runs one step at a time.
Each step's place is the board's `Order` field, and only the lowest-numbered step that is not Done is at Resume now.

What each state means:

| State | Meaning |
| --- | --- |
| Resume now | Ready. No decision needed. Pick it up. |
| In progress | Someone is on it, or it is an epic still open. |
| Blocked | Sequenced behind something or waiting on something external. The issue body says what. |
| Needs Larry | Waiting on a decision by Lawrence Gray. Do not build on it. |
| Done | Finished. |

Every issue in this program is written to stand alone: what the system is, the problem, what to change, files to read first, an estimate, how to verify, and what it relates to.
Read the issue, not the conversation that produced it.

## 3. Rules you must not break

1. **Never branch, commit, or leave uncommitted work in `~/dev/marcus`.** Other sessions use it as their working directory. Work in a worktree: `git -C ~/dev/marcus worktree add ~/dev/marcus-worktrees/<topic> -b <branch> origin/develop`.
2. **Pull requests target `develop`, never `main`.** `main` is for releases.
3. **No paid model run without an `APPROVED by Larry <date>` line** on the run's board item. Name the cost and wait.
4. **Three gates before any merge, on the same commit:** your own review, a Codex pass (comment `@codex review`; a 👍 or "Didn't find any major issues" is clean, silence is not), and a live check against a real Marcus server. CI alone is not a gate.
   A pull request that deletes or moves kernel code, or changes anything the kernel contract describes, has a larger live check: every extension's rehearsal, run with `python scripts/rehearse_extensions.py --kernel-python <interpreter>` (#1071; section 8 says which interpreter).
   CI's `Extension Rehearsals` job runs three of the eight on every pull request and is required to merge; the other five need private repositories or local data and run only on your machine.
5. **Merge pinned to the full commit:** `gh pr merge <n> --squash --match-head-commit <full 40-character SHA>`. A short SHA fails. Stop on any failure.
   The one exception is the pull request that merges `main` back into `develop` after a release: it uses `--merge`, never `--squash`, because keeping `main`'s history is its whole point.
6. **No Tow Center dataset text, URLs or excerpts in any repository, ever.** Run `tow-leak-scan` (installed with painted-porch/citation-verifier) before pushing anything near the citation verifier.
7. **Hospital case texts, attack instructions and generated advice are never published.**
8. **The numerical verifier's data files are never committed to a repository.**
9. **Decisions belong to Lawrence Gray.** To ask for one, create a draft item on the board with four headings, Problem, Context, Recommendation, Why, set it to Needs Larry, and wait for a line that starts "DECIDED by Larry". A statement of fact by Larry is not a go-ahead to build, merge or spend.
10. **Write code test-first**, with numpy-style docstrings, mypy clean on what you change, and the unit baseline `pytest -m unit` passing. Gate a push on pytest's exit status (`pytest -m unit || exit 1`), never on a line of output read through a pipe.

The full project rules are in [`CLAUDE.md`](../../CLAUDE.md) at the repository root.

## 4. Where everything lives

| What | Repository | Local copy | Notes |
| --- | --- | --- | --- |
| Kernel | `painted-porch/marcus` (public), branch `develop` | `~/dev/marcus` (shared, read-only for you) | work in `~/dev/marcus-worktrees/<topic>` |
| Toolkit | `painted-porch/marcus-toolkit` (public, PyPI) | `~/dev/marcus-toolkit` | what extensions use instead of kernel code; imports no kernel code |
| AI-citation verifier | `painted-porch/citation-verifier` (public; moved out in #943) | `~/dev/citation-verifier` | method in its `REPRODUCING.md`; free rehearsal `scripts/rehearsal.sh`; records in `~/marcus-experiments/on-the-record/`, `~/marcus-experiments/tow/` |
| Clinical review | `painted-porch/hospital` (private; moved out in #944) | `~/dev/hospital` | free rehearsal `scripts/rehearsal.sh`; leak scan `hospital-leak-scan`; records in `~/marcus-experiments/hospital/`, whose notes and scripts are backed up to `painted-porch/hospital-records` (private); its cases, runs and attack instructions are never in any repository |
| Numerical verifier | `painted-porch/numeric-verifier` (private; moved out in #945, the kernel's copy deleted in #956) | `~/dev/numeric-verifier` | free rehearsal `scripts/rehearsal.sh`, which replays a paid trial's recorded reports; records in `~/marcus-experiments/numeric-verifier/`, backed up to `painted-porch/numeric-verifier-records` (private); its data files are never in a code repository |
| War game | `painted-porch/no-hand-on-the-table` (private) | `~/dev/no-hand-on-the-table` | Marcus-facing code is `plumbing/`; the copy in `~/marcus-experiments/` is a second clone, not the source |
| Minecraft | `painted-porch/marcus-minecraft` (private), a fork of YC's harness | `~/marcus-experiments/minecraft-harness` | push to the `marcus-minecraft` remote, never `origin` (YC's); run `npx prettier --write` before every push |
| Termite mound | `painted-porch/termite-mound` (private) | `~/dev/termite-mound` | its integration tests are its rehearsal; point `TERMITE_KERNEL_CHECKOUT` at a clean kernel checkout |
| Website, marcus-ai.dev | `painted-porch/marcus-site` (public; moved out in #947) | `~/dev/marcus-site` | publish from that checkout, branch `gh-pages`; topic worktrees are worktrees of it; the kernel's own `gh-pages` branch is kept as history and serves nothing; `painted-porch/on-the-record` is a stale copy, not the source |
| Software building | `painted-porch/marcus-software` (public; created in #957) | `~/dev/marcus-software` | holds only the module that talks to the kernel and the guard that keeps it the only one; the code itself is still tangled through the kernel's `src/` and moves there in steps 25 to 84 (#924); free live check `pytest -m integration` with `MARCUS_CHECKOUT` and `MARCUS_KERNEL_PYTHON` set |
| Experiment records | none, by design | `~/marcus-experiments/<run>/` | durable; each run's `RESULTS.md` is its record, and for a software run it starts from the launcher's `result.json`, never from a count of finished cards |

## 5. Read these next, in this order

| Document | Why |
| --- | --- |
| [`MODULARIZATION-PLAN.md`](MODULARIZATION-PLAN.md) | the goal, the decisions, the three tracks and their order |
| [`RELEASE-CHECKLIST.md`](RELEASE-CHECKLIST.md) | what every kernel release must pass and how one is cut; a project that moves to its own repository pins the latest release |
| `docs/architecture/adr/0013-kernel-and-extensions.md` | the thirteen decisions that define kernel and extension |
| `docs/architecture/kernel-contract.md` | the door, versioned: every tool an extension may call, its arguments and reply, and the rules behind them |
| `docs/architecture/extension-contract.md` | why the door has that shape, and what the first extension cut taught |
| `docs/architecture/building-an-extension.md` | how an extension is built, with a worked example |
| `docs/architecture/software-extension-extraction.md` | the inventory behind Track C, with every `task.py` function classified |
| painted-porch/citation-verifier | the first extension in its own repository; the shape the others copy |

Read the one your issue points at first if you are short of context.

## 6. How to pick up work

1. List the program in its order (section 2) and take the one step at **Resume now**. Do not start a later step; they run one at a time.
2. Read its issue in full, then the files its "Where to look first" table names. If the step is a parent with sub-issues, work the sub-issues, not the parent.
3. Set the item to **In progress** on the board so nobody else starts it:

   ```bash
   gh project item-edit --project-id PVT_kwDODj3MGM4BqP6D --id <item id> \
     --field-id PVTSSF_lADODj3MGM4BqP6Dzhon3hg --single-select-option-id 3e9997c3
   ```

4. Make a worktree, write the failing test first, then the change.
5. Run the gates in rule 4, then open a pull request to `develop` written so a first-day reader can follow it.

Board field ids, which do not change:

| Field | Id | Options |
| --- | --- | --- |
| State | `PVTSSF_lADODj3MGM4BqP6Dzhon3hg` | Resume now `6fcc9988`, In progress `3e9997c3`, Blocked `5f98ed78`, Needs Larry `97f2aa51`, Done `a3c843c2` |
| Workstream | `PVTSSF_lADODj3MGM4BqP6Dzhon3gY` | Modularization `e41965e4`, Minecraft deliberation `cf921be3`, Minecraft plumbing `6eb50fba`, Numerical-report verifier `b2668a00`, AI-citation verifier `ced7efd1`, Other `0fabb584` |

## 7. How to hand off

Assume you will be stopped without warning and someone with no memory of you picks up.

- **Commit and push before any long wait**, even unfinished work, on your branch.
- **Comment on the issue** with what is done, what is not, and the exact next step. That comment is the handoff; messages between sessions are often never delivered.
- **Set the board state** to match: Done, Blocked with the reason in the comment, or back to Resume now.
- **When your step is Done, set the next step by `Order` to Resume now.** That is how the next session finds it.
- **If your step turns out bigger than three days,** split it into sub-issues before going on, give them `Order` numbers, and move the numbers after them down.
- **Log decisions and blockers** with the `simon` command (see `CLAUDE.md`, section SIMON_DECISION_LOGGING).
- **After a merge, close the issue by hand.** A pull request merged into `develop` does not close the issues it names, because `main` is the repository's default branch. Close it with a comment that names the merge commit.
- **After a merge, delete the branch by hand.** `gh pr merge --delete-branch` silently skips the deletion when run from a worktree. Check with `git ls-remote --heads origin <branch>`.

## 8. Live checks

A live check runs real code against a real Marcus server with the model switched off, so it costs nothing.

- Start the server from your worktree with every model key stripped from the environment, and a config whose AI section is `"enabled": false` **and** `"anthropic_api_key": ""`. A placeholder key still fires one real call on startup.
- Give each run its own port and its own `MARCUS_DATA_DIR`.
  The port comes only from `transport.http_port` in the config file, so point `MARCUS_CONFIG` at a copy of the config with its own port.
  The server ignores `--port` and most `MARCUS_*` variables (#1046); `MARCUS_CONFIG`, `MARCUS_DATA_DIR` and `MARCUS_AI_ENABLED` are honoured.
- An agent must call `register_agent` with a `project_id`, or `request_next_task` returns nothing.
- Every created project gets one extra finished card, `About: <name>`, so expected counts are your cards plus one.
- Never put the word "test" in a project name; it changes Marcus's behavior.
- Read the reply body of every call; do not infer success from a string match.

Existing live checks to copy: painted-porch/citation-verifier's `scripts/rehearsal.sh` and `python -m marcus_toolkit.livecheck --checkout <your worktree>`.

### Every extension's rehearsal, in one command

An extension's rehearsal is its own live check: its full run against a real kernel server with the model off.
`python scripts/rehearse_extensions.py --kernel-python <interpreter>` runs all eight against the commit your worktree is on and prints one `PASS`, `FAIL` or `NOT RUN` row for each (#1071).
It rehearses a commit, so commit first; it refuses a worktree with uncommitted changes.
`--only toolkit,citation,system-of-record` runs the three CI runs, `--list` shows where it looks for each extension, and `--set NAME=VALUE` points it elsewhere.

The interpreter you pass must hold the kernel's dependencies and no kernel code, and the tool refuses one that does not.
Make it once: a fresh virtual environment, `pip install -r requirements.txt`, then `pip install -r ~/dev/no-hand-on-the-table/requirements.txt`.
The second command is there because the war game and termite mound start the kernel under the interpreter they themselves run in: it brings the toolkit version the war game pins, and pytest, which termite mound's rehearsal is run with.
The three rehearsals CI runs need only the first command.
An environment where Marcus is installed in editable mode will not do: it loads any module your branch deleted from the folder Marcus was installed from, and the rehearsal passes on code your branch no longer has.

## 9. Traps that have cost real time

| Trap | What to do |
| --- | --- |
| `git merge-base --is-ancestor` says a squash-merged branch is not merged | check that the pull request's merge commit is on the base instead |
| `rm` on this machine moves files to the trash | expect it; it is not a permanent delete |
| zsh does not split `$VAR` into words | use arrays, or quote and split explicitly |
| `pgrep -f` matches its own shell | kill the Python process, not its wrapper |
| A pull request in a merge conflict gets no CI runs | "no checks reported" is not green |
| `pip install -r requirements.txt` fails building `cryptography` on an Apple silicon Mac | the Python that made the virtual environment is an Intel build (`python -c "import platform; print(platform.machine())"` prints `x86_64`), and recent `cryptography` releases ship no Intel macOS wheel, so pip tries to compile it. Make the environment from a native Python, one that prints `arm64` |
| Your branch deletes a module, and tests that still import it pass on your machine | the Python environment has Marcus installed in editable mode from another checkout, which serves the missing module from there. Run the tests and the rehearsals under an interpreter that holds the kernel's dependencies and no kernel code; `scripts/rehearse_extensions.py` refuses any other |
| The shared root `~/dev/marcus` may be behind `develop` | read code from your worktree at `origin/develop` |
| A test passes on your machine and fails in CI | your machine has an untracked `config_marcus.json` and AI keys that CI does not. Prove a test the way CI runs it: from a fresh worktree, with no `config_marcus.json` and every AI key unset, and quote pytest's pass/fail summary line (#1017) |
| A push to `develop` is green, but the nightly Test Suite is red | the end-to-end job runs only on the nightly schedule, not on a push or a pull request. Check the latest scheduled run with `gh run list --workflow "Test Suite" --event schedule --limit 3` |
| A test you write in `tests/unit/` fails with "started a real process" | unit tests mock `git`, shells and every other program. Mock the call, or put the test in `tests/integration/local_processes/` at the same relative path, marked `integration` and `internal`; the pull-request job still runs it (#1020) |
| The `Kernel Contract` job fails on the hot-paths gate (`tests/performance/hot_paths/`) although your change does not touch the measured calls | open the uploaded `hot-paths.json`: if every work count (git launches, full board reads, cards rebuilt) equals the baseline, it is timing noise, about one run in seven (#1047), and a rerun clears it; if any count changed, the slowdown is real |
| The `Kernel Contract` job fails after you changed a contract tool, `kernel-contract.md` or `reply_shapes.py` | the contract changed. Update the document and the shapes together, bump the version in `kernel-contract.md` and `src/marcus_mcp/kernel_contract.py` (section 1 says which part), add a history row, and record the fingerprint the failure prints. Never edit an existing line of `tests/contract/fingerprints.json` (#940) |

## 10. Glossary

| Term | Meaning |
| --- | --- |
| Kernel | the part of Marcus every project needs: board, task lifecycle, leases (time-limited claims), eligibility, registration, the MCP server |
| Extension | a program that declares its task types to the kernel and runs its own agents against the board; the kernel never calls into it |
| MCP | Model Context Protocol, the wire protocol agents and extensions use to call the kernel's tools |
| The door | everything an extension may rely on: MCP tools and reply shapes, the seed spec, the task-type declaration, the evidence, handoff and eligibility rules |
| Seed spec | one entry of `create_project(options.tasks)`: a card put on the board exactly as written |
| Task-type declaration | a project's list of the card types it uses and the evidence each must carry, `options.task_type_registrations` |
| Verify card | a card whose close must carry a verdict, claimed by a different agent than the one whose work it checks |
| ADR-0013 | the architecture decision record for the kernel-and-extensions split |
| Cato | the dashboard that reads a kernel's data |
| Simon | Lawrence Gray's decision journal, the `simon` command |
| Codex | the automated reviewer, asked with `@codex review` on a pull request |
| Rehearsal | an extension's full run against a real kernel server with the model off and every provider key removed; it costs nothing |
