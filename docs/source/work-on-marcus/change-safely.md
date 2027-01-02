# Change Marcus safely

Other people's programs depend on the kernel, so most of this page is about not breaking them.
For installing the tools and sending your first pull request, read [Contributing](../developer/contributing.md).

## Before you write code

1. **Find or open an issue** that says what is wrong in plain words.
2. **Reproduce the problem** the way a user would meet it. If you cannot make it happen, you cannot show that you fixed it.
3. **Decide which half it belongs to.** [The map](map.md) shows what is kernel and what is software building.
4. **Write a test that fails** for the reason you expect, then make it pass.

## What to run

| You changed | Run |
| --- | --- |
| Anything | `pre-commit run --all-files` and `pytest -m unit` |
| A tool, an argument, a reply or a rule on cards | `pytest tests/contract -m contract` |
| Kernel code that extensions touch | `python scripts/rehearse_extensions.py --kernel-python <interpreter> --only toolkit,citation,system-of-record` |
| These pages | `python scripts/check_docs.py --out /tmp/site` |

A **rehearsal** runs a real extension against your version of the kernel with the AI model switched off, so it costs nothing.
The interpreter you give it must have Marcus's requirements installed but not Marcus itself.
Otherwise it can load a file your branch deleted from another copy and pass by mistake.

All of these also run on your pull request.

## Changing the kernel contract

The [kernel contract](../build-with-marcus/kernel-contract.md) is the promise to everyone building on Marcus.
If your change alters anything written there, update four things together:

1. The text of `docs/architecture/kernel-contract.md`, with a new row in its version history.
2. The version in that file and in `src/marcus_mcp/kernel_contract.py`.
3. The reply shapes in `tests/contract/reply_shapes.py`, if a reply changed.
4. The fingerprint, by adding the line the failing test prints to `tests/contract/fingerprints.json`. Never edit an older line.

| Your change | Version |
| --- | --- |
| Removes or renames something, or makes a rule stricter | Major: 2.4.0 becomes 3.0.0 |
| Adds something optional, or relaxes a rule | Minor: 2.4.0 becomes 2.5.0 |
| Corrects the wording only | Patch: 2.4.0 becomes 2.4.1 |

## Traps

| What you see | What is happening |
| --- | --- |
| Tests pass on your machine and fail on the pull request | Your machine has a `config_marcus.json` or AI keys that the pull request's machine lacks. Try a fresh clone with every AI key unset. |
| A test importing a file you deleted still passes | Marcus is installed in editable mode from another folder, which supplies the missing file. |
| A unit test fails with "started a real process" | Unit tests may not run `git` or a shell. Mock the call, or move the test to `tests/integration/local_processes/`. |
| `MARCUS_PORT` has no effect | Most of the documented environment settings are ignored ([#1046](https://github.com/painted-porch/marcus/issues/1046)). Set the port in the config file instead. |
| An agent is told there is no work, but cards are waiting | It is registered to another project, or the cards wait for something. See [when a board is stuck](kernel/health.md). |

## Sending it

Pull requests go to `develop`, never to `main`.
Write the description for someone on their first day: what was wrong, why it matters, what you changed and how to check it.
`main` holds releases only, and extensions pin a release, so a merged change reaches them at the next one.
