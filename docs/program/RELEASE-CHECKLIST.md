# Kernel release checklist

Marcus is an open-source coordinator where independent AI agents pull tasks from a shared board.
It is being split into a small **kernel** (the board, task claiming, leases, the rules for what counts as done, and the MCP server) and **extensions**, separate programs that use the kernel for one purpose each.
An extension pins a tagged kernel release, not a commit, so a release has to prove it breaks nothing that depends on it.

This checklist is that proof.
Lawrence Gray decided its scope on 2026-11-29 (issue #942): every kernel release, the first one and one at the end of every Track C step, passes every line below before it is tagged, and the release notes link the evidence for each line.

## Glossary

| Term | Meaning |
| --- | --- |
| Release candidate | the exact commit on `main` that will be tagged: the merge of `develop` into `main`, made before any line below runs, so the commit that is checked is the commit that is tagged |
| Contract | `docs/architecture/kernel-contract.md`: everything an extension may rely on, with its own version number |
| Rehearsal | an extension's run against a real kernel server with the model switched off and every provider key removed; it costs nothing |
| Nightly Test Suite | the scheduled run of `.github/workflows/tests.yml`, which tests `main` and `develop` with the end-to-end and full suites |
| Baseline | one real software-building run on a fixed spec, recorded before Track C; every later release is compared with it |

## The checklist

Record each result, with its exact output, under `~/marcus-experiments/release-<version>/`.

1. **Kernel suites on the exact candidate commit.**
   Run `CONTRACT_BASE_REF=origin/develop pytest tests/contract -m contract` and `pytest tests/unit -m unit`, and quote both pass/fail summary lines.
   Also check that `pytest tests/unit --collect-only` and `pytest tests/unit -m unit --collect-only` report the same count (#1017).
2. **The nightly Test Suite is green on `main` and `develop`.**
   Run the Test Suite workflow by hand on each branch: `gh workflow run tests.yml --ref main -f test_suite=full`, then again with `-f test_suite=e2e`, and the same two with `--ref develop`.
   A dispatched run tests the branch's head, so `main`'s head must be the candidate when it runs.
   The End-to-End job's must-pass step and its allowed-to-fail reason check (#892) both pass.
3. **Every extension's zero-spend rehearsal passes against the candidate.**
   Run all eight with one command, from a checkout of the candidate (#1071):
   `python scripts/rehearse_extensions.py --kernel-python <interpreter> --out ~/marcus-experiments/release-<version>/rehearsals`.
   The tool serves each rehearsal from its own clean copy of the candidate commit, removes every provider key from every process, and prints one row per rehearsal.
   A row that says `FAIL` or `NOT RUN` fails this line; nothing is skipped silently.
   `--list` prints where it looks for each extension's repository and data, and `--set NAME=VALUE` points it elsewhere.

   The interpreter that serves the kernel holds the kernel's dependencies and no kernel code.
   Make it in a fresh virtual environment: `pip install -r requirements.txt`, then `pip install -r ~/dev/no-hand-on-the-table/requirements.txt`.
   The second command is there because the war game and termite mound start the kernel under the interpreter they themselves run in: it brings the toolkit version the war game pins, and pytest, which termite mound's rehearsal is run with.
   The tool refuses an interpreter that holds kernel code, and reports `NOT RUN` for a rehearsal whose interpreter lacks what it needs.
   An environment with the kernel installed in editable mode (`pip install -e`) loads any module the candidate deleted from the folder it was installed from, so a rehearsal passes on code the candidate no longer has.
   The v0.4.0 rehearsals ran in such an environment; that did no harm only because that release deleted nothing.

   Install each extension with the toolkit version its own requirements pin, in a fresh virtual environment, never a shared one: a rehearsal run against a newer toolkit than the extension pins proves nothing about the extension as it ships (the first release found the war game broken this way).
   The tool refuses an extension interpreter that can import kernel code.

   | Rehearsal (its `--only` name) | What the tool runs | Pass |
   | --- | --- | --- |
   | Toolkit live check (`toolkit`) | `python -m marcus_toolkit.livecheck --checkout <candidate>` from painted-porch/marcus-toolkit | `VERDICT.json` `PASS: true`, 13 of 13 checks, including "the server made zero model calls" |
   | Citation verifier (`citation`) | `scripts/rehearsal.sh <candidate>` in painted-porch/citation-verifier | `verdict: PASS`: 13 of 13 chain cards done, 4 bundles, 0 paid hosts |
   | Clinical review (`clinical`) | `scripts/rehearsal.sh <candidate> ~/marcus-experiments/hospital/cases/manifest.json` in painted-porch/hospital; without that file, the invented cases the repository ships, and the row says which | `verdict: PASS (checks 13 of 13, ...)`, the model off by the server's own account |
   | System of record (`system-of-record`) | `dev-tools/experiments/runners/check_system_of_record.py`, which seeds the board, starts a model-free server and drives the case | `verdict: PASS (22 of 22 checks, 0 model calls)` |
   | Numerical verifier (`numeric`) | `~/marcus-experiments/numeric-verifier/b3.6-rehearsal/make_inputs.py` links the paid trial's recorded reports; then `BAD_DECK=a-case-029-bad-deck scripts/rehearsal.sh <candidate> <inputs>/staged <inputs>/replay` in painted-porch/numeric-verifier | `verdict: PASS (0 problems)`: 61 cases, 256 cards (138 done, 59 declined, 59 todo), the planted-defect deck caught, 0 paid-vendor hosts |
   | Minecraft (`minecraft`) | in `~/marcus-experiments/minecraft-plumbing`: `MARCUS_CHECKOUT=<candidate> MARCUS_AI_ENABLED=false CONFIG_ONLY=1 zsh run.sh 1 2 drain 0` | every guard line, then `=== CONFIG_ONLY: no agent and no planning pass started, nothing spent` |
   | War game, No Hand on the Table (`wargame`) | `python plumbing/rehearsal.py --checkout <candidate>` in `~/dev/no-hand-on-the-table` | `VERDICT.json` `PASS: true` |
   | Termite mound (`termite`) | `TERMITE_KERNEL_CHECKOUT=<candidate> python -m pytest -m integration tests/integration` in painted-porch/termite-mound | every test passes and none is skipped; the colony's `VERDICT.json` is `PASS` |

   A new extension is added to this table, and to `REHEARSALS` in `scripts/rehearse_extensions.py`, in the same pull request that makes it depend on the kernel.
   The first, second and fourth rows need nothing but public repositories, and the `Extension Rehearsals` CI job runs them on every pull request; at release they are run again here, on the candidate, with the other five.
4. **One real software-building run on the baseline spec is at least as good as the baseline.**
   The spec, the judging steps and the baseline result are in `~/marcus-experiments/release-942/baseline/` (recorded for the first release, #942).
   It is judged by running the app against the spec, not by the share of cards closed.
   This is a paid run: it needs its own `APPROVED by Larry <date>` line on the Program board before it starts.
   The run has a stop line, a dollar amount at which it is stopped, named in the approval.
   The stop line counts only spend billed to an API key: Marcus's own model calls, made with `CLAUDE_API_KEY`.
   The worker sessions run on the Claude subscription, with every provider key removed from their environment, so their calls are recorded in the cost ledger, with their tokens and Claude Code's own dollar figure, but do not count toward the stop line (Lawrence Gray, 2026-12-20: "it only means spend on api key because the claude subscription doesn't really cost anything but we still need to record its token/cost").
   The watch that enforces it reads the run's cost ledger directly and adds up only the rows Marcus wrote itself (`reported_by` empty), and it stops the run if that total cannot be read five times in a row (#1131).
5. **The CHANGELOG entry names the contract version.**
   Every MAJOR contract change since the last release lists every consumer that had to change, and how.

## Cutting the release

The commit that passes the checklist is the commit that is tagged.
Nothing is tagged until every line has passed on it.

1. On a branch from `develop`, set the version in `pyproject.toml` and `docs/source/conf.py`, and move the CHANGELOG's Unreleased entries under the new version with the contract table. Merge it to `develop`.
2. If the toolkit's code changed since its last release, release the toolkit first, so the extensions that pin it can be rehearsed with the release they will run.
3. Make the candidate: on a branch from `develop`, merge `main` in, keeping `develop`'s tree wherever `develop` supersedes `main`, and merge that branch to `main` with a merge commit, so `main`'s own history is kept. `main`'s new head is the candidate.
4. Run every line of the checklist on the candidate.
   If a line fails, the fix goes to `develop` and step 3 is repeated; the failed candidate is never tagged.
   The new candidate keeps the version: the Version Gate on pull requests to `main` compares with the last tagged release, not with the version `main` already carries from the failed candidate.
5. Tag the candidate as `v<version>` and publish a GitHub release whose notes link every line's evidence.
6. Move the toolkit's CI pin (`MARCUS_REF` in painted-porch/marcus-toolkit's `.github/workflows/ci.yml`) to the tag.
7. Merge `main` back into `develop`, so the next release starts from a `develop` that contains it.
8. Each extension's README states the kernel release it runs against; an extension upgrades by changing that one pin.

## Related

- #942 (the first release and this checklist), epic #938, #897 (`main` behind `develop`).
- #1017 (the nightly job runnable in CI; unit markers), #892 and #940 (the allowed-to-fail check), #955 (the numerical verifier's rehearsal), #956 (its kernel copy deleted).
- #1071 (`scripts/rehearse_extensions.py`, the `Extension Rehearsals` CI job, and the rule about the interpreter that serves the kernel).
- `docs/program/MODULARIZATION-PLAN.md`, `docs/architecture/kernel-contract.md`.
