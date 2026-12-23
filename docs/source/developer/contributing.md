# Contributing to Marcus

This page takes you from a clone to an open pull request.
[Change Marcus safely](../work-on-marcus/change-safely.md) covers what to be careful about once you are changing code.

(first-time-contributors)=
## Find something to do

- Issues labelled [`good first issue`](https://github.com/painted-porch/marcus/labels/good%20first%20issue) are small and explained from the beginning.
- A page of this site that confused you is a good first change.
- For a larger idea, open an [issue](https://github.com/painted-porch/marcus/issues) or a [discussion](https://github.com/painted-porch/marcus/discussions) before you write code.

Much of the software-building code is moving to its own repository.
Look at [the map](../work-on-marcus/map.md) first, so that you do not improve code that is about to leave.

## Set up

```bash
git clone https://github.com/YOUR_USERNAME/marcus.git
cd marcus
git remote add upstream https://github.com/painted-porch/marcus.git
git fetch upstream

python3 -m venv .venv
source .venv/bin/activate
pip install -e .
pip install -r requirements-dev.txt
pre-commit install
pytest -m unit
```

You need Python 3.11 or newer.
You do not need Docker, a board service or a model key: the unit tests use none, and the server can run without a model.
[Local development](local-development.md) shows how.

## Make the change

1. Branch from `develop`: `git checkout -b fix/short-name upstream/develop`.
2. Write a test that fails because of the problem.
3. Make it pass.
4. Add a line to `CHANGELOG.md` under Unreleased.
5. Run `pre-commit run --all-files` and `pytest -m unit`.

`pre-commit` checks types (mypy), docstrings, formatting (black and isort), style (flake8), security (bandit) and secrets.
It fixes some problems itself. When it does, add the changed files and commit again.

### What we expect in the code

- Type hints on every function, and a NumPy-style docstring on every public one.
- Tests for at least 80 percent of new code.
- Unit tests in `tests/unit/`, with nothing real behind them: no network, database or other program. Tests that need those go in `tests/integration/`.
- Errors as described in [when something fails](../work-on-marcus/kernel/errors.md).

### Commit messages

Start with the kind of change: `feat:`, `fix:`, `docs:`, `test:`, `refactor:`, `perf:` or `chore:`.
Say what changed for a user, for example `fix: a restarted agent keeps its card`.

## Open the pull request

**Target `develop`, never `main`.**

Write the description for a reader on their first day.
Say what was wrong, why it matters, what you changed, and how to check it.
Name the issue it closes.

The checks run by themselves, and a maintainer reviews the change.
If a check fails and you cannot see why, ask in the pull request.

## Ask for help

- [GitHub Discussions](https://github.com/painted-porch/marcus/discussions) for questions and ideas.
- [Discord](https://discord.gg/DZWTbXr4) to talk to someone.
