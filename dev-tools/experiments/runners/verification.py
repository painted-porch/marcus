"""Verification for session runs: the config block, the kernel option, the verifier.

Issues #967 and #969 (modularization steps 34 and 36). Every run has a
verifier: an agent from marcus-software (``python -m
marcus_software.verifier``) that starts beside the builder sessions, checks
each builder's card and puts the checked work on ``main``. The kernel puts
nothing there (contract 2.13.0), so a run without a verifier would end with
an empty ``main``. For the same reason the launcher always turns on the
kernel's ``verification_cards`` option (contract 2.10.0, #966), which writes
a check card after every builder's card.

A run's ``config.yaml`` may carry a ``verification`` block naming the
commands the check cards run::

    verification:
      commands: ["python -m pytest -q"]          # every verify card
      product_commands: ["python -m app --help"]  # every verify-product card
      python: /path/to/marcus-software/.venv/bin/python
      review: true                                # the default
      review_model: claude-haiku-4-5              # marcus-software's default

Without commands the verifier still checks that the builder committed
something, and puts it on ``main``; only the review below looks at it, and the
launcher says so at the start of the run.

**The review** (#975): once the commands have passed, the verifier runs an
``implement`` card's own tests and asks a model, through Claude Code, whether
the code does what the card asks for. It uses the Claude subscription of
whoever runs Marcus; ``review: false`` turns it off. Without the ``claude``
program there is no review, and the launcher says that too.

The commands come from the run's config, not from the builders and not from
a model: Larry decided this on 2026-12-22 (option 1 of the step 34 decision;
Marcus authoring them at setup is a later step, with #932). Verification
commands are part of the task contract, never the builder's choice
(Multi-Agency Proclamation v2, #636).

The kernel never imports marcus-software; the verifier runs as its own
process, in whichever interpreter has marcus-software installed.
"""

from __future__ import annotations

import os
import re
import shlex
import signal
import subprocess  # nosec B404 - the run's own check commands and git
import sys
import tempfile
from pathlib import Path
from typing import (
    Any,
    Callable,
    Dict,
    FrozenSet,
    Iterable,
    List,
    Optional,
    Sequence,
    Tuple,
)

#: The role the verifier registers with; the kernel offers check cards only
#: to it (``offered_to_roles``, contract 2.7.0).
VERIFIER_ROLE = "verifier"
#: The start of the verifier's agent id; the project id follows, because
#: agent ids are global on one server and two runs must not share one.
VERIFIER_AGENT_ID = "verifier"
#: The verifier's log, under the experiment's ``logs`` folder.
VERIFIER_LOG_NAME = "verifier.log"
#: The module that runs the verifier.
VERIFIER_MODULE = "marcus_software.verifier"
#: What pip installs it from; marcus-software has no PyPI release yet.
MARCUS_SOFTWARE_SOURCE = "git+https://github.com/painted-porch/marcus-software"
#: Keys the ``verification`` block may carry.
KNOWN_KEYS = ("commands", "product_commands", "python", "review", "review_model")
#: The program the review asks its model through.
REVIEW_PROGRAM = "claude"
#: What marcus-software has from the version that can review.
REVIEW_MODULE = "marcus_software.review"

#: The program that turns a description into cards on the board.
PLANNER_MODULE = "marcus_software.planner"
#: Provider keys the verifier's environment never holds: its one use of a
#: model is Claude Code, which would spend a key it finds instead of using the
#: subscription it is signed in to.
PROVIDER_KEYS = ("ANTHROPIC_API_KEY", "CLAUDE_API_KEY", "OPENAI_API_KEY")
#: Seconds each check command may take when the launcher checks it on main.
CHECK_TIMEOUT_SECONDS = 600
#: The file endings of a JavaScript or TypeScript project.
_JAVASCRIPT = frozenset({".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".vue"})
#: How a test runner says it found no tests: its exit code, its last words, and
#: the file endings of its language. pytest, unittest (Python 3.12), Jest, Vitest.
#: Runners that exit 0 with no tests (go test, cargo test) need no entry.
NO_TESTS_FOUND: Tuple[Tuple[int, "re.Pattern[str]", FrozenSet[str]], ...] = (
    (5, re.compile(r"no tests ran", re.IGNORECASE), frozenset({".py"})),
    (1, re.compile(r"No tests found, exiting with code 1"), _JAVASCRIPT),
    (1, re.compile(r"No test files found, exiting with code 1"), _JAVASCRIPT),
)
#: Characters of a failing command's output the launcher shows.
OUTPUT_TAIL = 1500


def _commands(raw: Any, key: str) -> List[str]:
    if not isinstance(raw, list) or not all(
        isinstance(c, str) and c.strip() for c in raw
    ):
        raise ValueError(
            f"verification.{key} in config.yaml must be a list of shell "
            f"commands, or [] to run none (got {raw!r})"
        )
    return [c.strip() for c in raw]


def parse_verification(raw: Any) -> Dict[str, Any]:
    """
    Read the ``verification`` block of ``config.yaml``.

    Parameters
    ----------
    raw : Any
        The block as YAML loaded it, or None when the config has none.

    Returns
    -------
    Dict[str, Any]
        ``commands`` (empty when the config names none), maybe
        ``product_commands``, ``python``, the interpreter that runs the
        verifier (the launcher's own when the block names none), ``review``
        (True unless the block says false), and maybe ``review_model``.

    Raises
    ------
    ValueError
        When the block is not a mapping, names an unknown key, or a value is
        not of its kind.
    """
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise ValueError(f"verification in config.yaml must be a mapping (got {raw!r})")
    unknown = sorted(set(raw) - set(KNOWN_KEYS))
    if unknown:
        raise ValueError(
            f"verification in config.yaml has unknown key(s) {unknown}; "
            f"expected only {list(KNOWN_KEYS)}"
        )
    parsed: Dict[str, Any] = {
        "commands": _commands(raw.get("commands", []), "commands")
    }
    if "product_commands" in raw:
        parsed["product_commands"] = _commands(
            raw["product_commands"], "product_commands"
        )
    python = raw.get("python", sys.executable)
    if not isinstance(python, str) or not python.strip():
        raise ValueError(
            "verification.python in config.yaml must name an interpreter with "
            f"marcus-software installed (got {python!r})"
        )
    parsed["python"] = python.strip()
    review = raw.get("review", True)
    if not isinstance(review, bool):
        raise ValueError(
            f"verification.review in config.yaml must be true or false (got {review!r})"
        )
    parsed["review"] = review
    if "review_model" in raw:
        model = raw["review_model"]
        if not isinstance(model, str) or not model.strip():
            raise ValueError(
                "verification.review_model in config.yaml must name a model that "
                f"Claude Code knows (got {model!r})"
            )
        parsed["review_model"] = model.strip()
    return parsed


def verifier_agent_id(project_id: str) -> str:
    """
    Return the verifier's agent id for one project.

    Parameters
    ----------
    project_id : str
        The project ``create_project`` made.

    Returns
    -------
    str
        ``verifier-<project id>``. Agent identities are server-global
        (``register_agent`` overwrites an id's project), so a fixed id would
        let a second run's verifier take over the first's (Codex P2 on #1148).
    """
    return f"{VERIFIER_AGENT_ID}-{project_id}"


def builder_roles(sessions: Iterable[Dict[str, Any]]) -> List[str]:
    """
    Return the roles builder cards are offered to: the sessions' own.

    Parameters
    ----------
    sessions : Iterable[Dict[str, Any]]
        The planned builder sessions, each with a ``role``.

    Returns
    -------
    List[str]
        Each role once, trimmed and lowercased, sorted. The kernel compares
        roles that way (``_role_and_skill_refusal`` in
        ``src/marcus_mcp/coordinator/eligibility.py``), so the check here
        does too (Codex P2 on #1148).

    Raises
    ------
    ValueError
        When a builder session's role is blank, or is the verifier's role in
        any case or spacing, which would offer it the checks of its own work
        and offer builder cards to the verifier.
    """
    roles = sorted({str(s["role"]).strip().lower() for s in sessions})
    if "" in roles:
        raise ValueError(
            "a builder session has a blank role; give it one in config.yaml"
        )
    if VERIFIER_ROLE in roles:
        raise ValueError(
            f"a builder session has the role {VERIFIER_ROLE!r}, which only the "
            "verifier may hold; give it another role in config.yaml"
        )
    return roles


def verification_cards_option(
    verification: Dict[str, Any], roles: List[str]
) -> Dict[str, Any]:
    """
    Return the kernel's ``verification_cards`` option for this run.

    Parameters
    ----------
    verification : Dict[str, Any]
        The parsed ``verification`` block.
    roles : List[str]
        The builder sessions' roles.

    Returns
    -------
    Dict[str, Any]
        ``commands``, maybe ``product_commands``, and ``builder_roles``; the
        interpreter stays with the launcher.
    """
    option: Dict[str, Any] = {"commands": list(verification["commands"])}
    if "product_commands" in verification:
        option["product_commands"] = list(verification["product_commands"])
    option["builder_roles"] = list(roles)
    return option


def build_verifier_script(
    *,
    python: str,
    marcus_mcp_url: str,
    project_id: str,
    repo: Path,
    log_file: Path,
    agent_id: Optional[str] = None,
    review: bool = False,
    review_model: Optional[str] = None,
) -> str:
    """
    Return the bash script the verifier's tmux window runs.

    The verifier waits for check cards, works each one, and goes home when
    the board drains; it is never restarted, like the sessions.

    Parameters
    ----------
    python : str
        The interpreter with marcus-software installed.
    marcus_mcp_url : str
        The Marcus MCP endpoint.
    project_id : str
        The project ``create_project`` made.
    repo : Path
        The implementation repository, where builders' commits are.
    log_file : Path
        Where the verifier's output is kept.
    agent_id : Optional[str]
        The verifier's agent id; :func:`verifier_agent_id` of the project
        when None.
    review : bool
        Whether the verifier reviews code as well (#975).
    review_model : Optional[str]
        The model that reviews; marcus-software's default when None.

    Returns
    -------
    str
        The script text. It carries this process's ``PATH``: a tmux server can
        have been started long ago with another, and the launcher has looked
        for ``claude`` on this one.
    """
    agent_id = agent_id or verifier_agent_id(project_id)
    reviewing = ["--review"] if review else []
    if review and review_model:
        reviewing += ["--review-model", review_model]
    command = " ".join(
        shlex.quote(part)
        for part in (
            python,
            "-m",
            VERIFIER_MODULE,
            "--url",
            marcus_mcp_url,
            "--project-id",
            project_id,
            "--repo",
            str(repo),
            "--agent-id",
            agent_id,
            *reviewing,
        )
    )
    log = shlex.quote(str(log_file))
    return f"""#!/bin/bash
# The verifier for this run (issue #967): it takes the check cards, runs the
# commands written on them at the builder's commit, and closes each card
# passed or sends the work back. Started with --review, it also reviews code
# through Claude Code, on the subscription that is signed in to (issue #975).
export PATH={shlex.quote(os.environ.get("PATH", ""))}
unset {" ".join(PROVIDER_KEYS)}
set -o pipefail
mkdir -p {shlex.quote(str(log_file.parent))}
echo "[verifier] project {project_id}, repository {repo}" | tee -a {log}
{command} 2>&1 | tee -a {log}
rc=$?
echo "[verifier] verifier ended rc=$rc" | tee -a {log}
"""


def commands_to_check(verification: Dict[str, Any]) -> List[str]:
    """
    Return every command a check card will run, once each, in order.

    Parameters
    ----------
    verification : Dict[str, Any]
        The parsed ``verification`` block.

    Returns
    -------
    List[str]
        ``commands``, then any ``product_commands`` not already listed.
    """
    seen: List[str] = []
    for command in list(verification["commands"]) + list(
        verification.get("product_commands") or []
    ):
        if command not in seen:
            seen.append(command)
    return seen


def untested_work(verification: Dict[str, Any]) -> List[str]:
    """
    Say, in plain words, what no check command tests in this run.

    Parameters
    ----------
    verification : Dict[str, Any]
        The parsed ``verification`` block.

    Returns
    -------
    List[str]
        One sentence per gap; empty when builders' cards and the whole
        product both have a command.
    """
    commands = verification["commands"]
    gaps: List[str] = []
    if not commands:
        looked_at = (
            "only the review looks at it, which runs a card's own tests and asks "
            "a model"
            if verification["review"]
            else "the verifier puts their work on main without testing it"
        )
        gaps.append(f"no check command is set for the builders' cards: {looked_at}")
    if not verification.get("product_commands", commands):
        gaps.append(
            "no product command is set: nothing tests the whole product at the end"
        )
    return gaps


def run_check_command(
    command: str, cwd: Path, env: Dict[str, str], timeout: float
) -> Tuple[Optional[int], str]:
    """
    Run one check command through the shell and stop everything it started.

    The command runs in a process group of its own, and the whole group is
    stopped when the shell exits or the time runs out, so a test runner or a
    server it started never outlives the check (Codex P2 on #1152). Output
    goes to a file, not a pipe, so a child that keeps the pipe open cannot
    keep the launcher waiting, and is decoded with replacement, so output
    that is not valid text cannot crash it.

    Parameters
    ----------
    command : str
        The shell command.
    cwd : Path
        Where it runs.
    env : Dict[str, str]
        Its environment.
    timeout : float
        Seconds it may take.

    Returns
    -------
    Tuple[Optional[int], str]
        The shell's exit code, or None when it timed out, and its output.
    """
    with tempfile.TemporaryFile() as output:
        process = subprocess.Popen(  # nosec B602 - the run's own setup-written command
            command,
            shell=True,
            cwd=cwd,
            env=env,
            stdout=output,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        code: Optional[int]
        try:
            code = process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            code = None
        finally:
            for sig in (signal.SIGTERM, signal.SIGKILL):
                try:
                    os.killpg(process.pid, sig)
                except (ProcessLookupError, PermissionError):
                    break
            process.wait()
        output.seek(0)
        # Bytes, decoded with replacement: a command may print anything, and
        # its output must never crash the launcher (Codex P2 on #1152).
        text = output.read().decode("utf-8", errors="replace")
    if code is None:
        text = (text + f"\ntimed out after {timeout:g} s").strip()
    return code, text


def no_tests_yet(code: Optional[int], output: str, files: Iterable[Path]) -> bool:
    """
    Tell a new project with no tests from a command that is wrong for it (#1168).

    Marcus's starting files hold no tests, so the right test command fails on
    every new app. It fails the same way on a project in another language,
    which is a mistake that must stop the run (#1149), so the runner's own
    language has to be there too.

    Parameters
    ----------
    code : Optional[int]
        The command's exit code, None when it timed out.
    output : str
        What it printed.
    files : Iterable[Path]
        The project's files.

    Returns
    -------
    bool
        True when a known test runner said it found no tests, in a project
        that holds files in its language.
    """
    suffixes = {path.suffix for path in files}
    return any(
        code == exit_code and phrase.search(output) and suffixes & languages
        for exit_code, phrase, languages in NO_TESTS_FOUND
    )


def check_commands(
    repo: Path,
    commands: Sequence[str],
    *,
    git: Callable[..., Any] = subprocess.run,
    run_one: Callable[
        [str, Path, Dict[str, str], float], Tuple[Optional[int], str]
    ] = run_check_command,
    timeout: float = CHECK_TIMEOUT_SECONDS,
) -> List[Dict[str, Any]]:
    """
    Run each check command once on ``main``, before any builder starts (#1149).

    The verifier will run these commands at every builder's commit; a
    command that cannot pass on the starting project (it is not installed, or
    tests another language) would pass or fail every check for the wrong
    reason. A new app has no tests yet, which is not such a mistake, so that
    failure is marked for the caller to accept (#1168). In the paid step 34
    run a pytest command on a Node project found no tests on every card, was
    counted as a pass, and the run spent two hours checking nothing. Each
    command runs through the shell in a fresh detached checkout of ``main``,
    as the verifier runs it at a commit, with no provider key in its environment.

    Parameters
    ----------
    repo : Path
        The implementation repository, with the scaffold committed on main.
    commands : Sequence[str]
        The commands to check (:func:`commands_to_check`).
    git : Callable[..., Any]
        ``subprocess.run`` for the git calls, or a stand-in for tests.
    run_one : Callable
        :func:`run_check_command`, or a stand-in for tests.
    timeout : float
        Seconds each command may take.

    Returns
    -------
    List[Dict[str, Any]]
        One ``{"command", "exit_code", "output_tail", "no_tests_yet"}`` per
        command that did not exit 0 (``exit_code`` None when it timed out);
        empty when all passed. ``no_tests_yet`` is :func:`no_tests_yet`.
    """
    env = {k: v for k, v in os.environ.items() if k not in PROVIDER_KEYS}
    where = Path(tempfile.mkdtemp(prefix="marcus-check-"))
    checkout = where / "main"
    base = ["git", "-C", str(repo)]
    failures: List[Dict[str, Any]] = []
    try:
        git(
            [*base, "worktree", "add", "--detach", str(checkout), "main"],
            capture_output=True,
            text=True,
            check=True,
        )
        # Listed before any command runs, so what a command writes is not counted.
        files = list(checkout.rglob("*"))
        for command in commands:
            code, output = run_one(command, checkout, env, timeout)
            if code != 0:
                failures.append(
                    {
                        "command": command,
                        "exit_code": code,
                        "output_tail": output.strip()[-OUTPUT_TAIL:],
                        "no_tests_yet": no_tests_yet(code, output, files),
                    }
                )
    finally:
        git(
            [*base, "worktree", "remove", "--force", str(checkout)],
            capture_output=True,
            text=True,
            check=False,
        )
        try:
            where.rmdir()
        except OSError:
            pass
    return failures
