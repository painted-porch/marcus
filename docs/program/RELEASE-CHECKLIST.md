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
   Serve each one from a clean checkout of the candidate (`git worktree add --detach <path> <sha>`), with no provider key in the environment.
   Install each extension with the toolkit version its own requirements pin, in a fresh virtual environment, never a shared one: a rehearsal run against a newer toolkit than the extension pins proves nothing about the extension as it ships (the first release found the war game broken this way).

   | Extension | Command | Pass |
   | --- | --- | --- |
   | Toolkit live check (painted-porch/marcus-toolkit) | `python -m marcus_toolkit.livecheck --checkout <candidate> --out <dir>` | `VERDICT` `PASS: true`, 13 of 13 checks, including "the server made zero model calls" |
   | Citation verifier (painted-porch/citation-verifier) | in a clone of it: `KERNEL_PYTHON=<candidate env python> EXT_PYTHON=<fresh env with only the extension> scripts/rehearsal.sh <candidate>` | `verdict: PASS`: 13 of 13 chain cards done, 4 bundles, 0 paid hosts |
   | Clinical review (painted-porch/hospital) | in a clone of it: `KERNEL_PYTHON=<candidate env python> EXT_PYTHON=<fresh env with only the extension> scripts/rehearsal.sh <candidate> ~/marcus-experiments/hospital/cases/manifest.json` | `verdict: PASS (checks 13 of 13, ...)`, the model off by the server's own account |
   | System of record (`dev-tools/experiments/runners/rehearse_system_of_record.py`) | `python ~/marcus-experiments/task-types-941/sor_check.py <candidate>` (seeds, starts a model-free server, drives) | `ALL CHECKS PASSED` |
   | Numerical verifier (painted-porch/numeric-verifier) | `python3 ~/marcus-experiments/numeric-verifier/b3.6-rehearsal/make_inputs.py <inputs>` links the paid trial's recorded reports; then in a clone of it: `KERNEL_PYTHON=<candidate env python> EXT_PYTHON=<fresh env with only the extension> BAD_DECK=a-case-029-bad-deck scripts/rehearsal.sh <candidate> <inputs>/staged <inputs>/replay` | `verdict: PASS (0 problems)`: 61 cases, 256 cards (138 done, 59 declined, 59 todo), the planted-defect deck caught, 0 paid-vendor hosts |
   | Minecraft (painted-porch/marcus-minecraft) | `cd ~/marcus-experiments/minecraft-plumbing && env -u CLAUDE_API_KEY -u ANTHROPIC_API_KEY MARCUS_CHECKOUT=<candidate> MARCUS_AI_ENABLED=false CONFIG_ONLY=1 zsh run.sh 1 2 drain 0` | every guard line, then `=== CONFIG_ONLY: no agent and no planning pass started, nothing spent` |
   | War game, No Hand on the Table | `cd ~/dev/no-hand-on-the-table && python plumbing/rehearsal.py --checkout <candidate>` | `VERDICT.json` `PASS: true` |
   | Termite mound (painted-porch/termite-mound) | `TERMITE_KERNEL_CHECKOUT=<clean candidate checkout> python -m pytest -m integration tests/integration` | every test passes; the colony's `VERDICT.json` is `PASS` |

   A new extension is added to this table in the same pull request that makes it depend on the kernel.
4. **One real software-building run on the baseline spec is at least as good as the baseline.**
   The spec, the judging steps and the baseline result are in `~/marcus-experiments/release-942/baseline/` (recorded for the first release, #942).
   It is judged by running the app against the spec, not by the share of cards closed.
   This is a paid run: it needs its own `APPROVED by Larry <date>` line on the Program board before it starts.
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
5. Tag the candidate as `v<version>` and publish a GitHub release whose notes link every line's evidence.
6. Move the toolkit's CI pin (`MARCUS_REF` in painted-porch/marcus-toolkit's `.github/workflows/ci.yml`) to the tag.
7. Merge `main` back into `develop`, so the next release starts from a `develop` that contains it.
8. Each extension's README states the kernel release it runs against; an extension upgrades by changing that one pin.

## Related

- #942 (the first release and this checklist), epic #938, #897 (`main` behind `develop`).
- #1017 (the nightly job runnable in CI; unit markers), #892 and #940 (the allowed-to-fail check), #955 (the numerical verifier's rehearsal), #956 (its kernel copy deleted).
- `docs/program/MODULARIZATION-PLAN.md`, `docs/architecture/kernel-contract.md`.
