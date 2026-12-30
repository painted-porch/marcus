"""A builder that plays one chore of the session contract from a plan, with no model.

Issue #1151 (modularization step 34.3). A real software run's builders are
paid agent sessions, so the only end-to-end check of verification used to be
a two-hour paid run, and the one we made never saw a check fail. This program
stands in for an agent in the launcher's ``scripted`` harness
(``runners.harness.ScriptedHarness``). Each invocation is one chore, exactly
as ``templates/session_prompt.md`` describes it:

1. register with the identity the launcher rendered into the prompt;
2. ask for the next card once;
3. on ``BOARD_DRAINED`` write ``.marcus_session_done``; with no card, write
   the wait to ``.marcus_retry_after``;
4. with a card, merge ``main`` (the worker contract's first step for every
   task), write the files the plan gives for that card and this attempt,
   commit them on the session's branch, report progress of 100 percent, and
   close the card with the
   evidence a builder's card carries (``files_changed``, ``tests_run``,
   ``branch``, ``commit``, and ``composition`` on an integration card);
5. when the close is accepted, write ``.marcus_chore_done``.

The plan (``scripted_plan.json`` in the experiment folder) maps a card's name
to a list of attempts, each a set of files. The first time a card is taken
its first attempt is played, the second time its second, and so on; the last
repeats. So a card whose first attempt is broken on purpose fails its check,
is sent back, and passes with the second. A card the plan does not name is
closed with an empty commit. The attempt counts are kept in one file in the
experiment folder (``scripted_state.json``), shared by every session under a
lock, because a card sent back may be taken again by another session; it is
outside every worktree, which the launcher cleans between cards.

Usage::

    python -m runners.scripted_builder --workspace W --prompt P --plan F --state S
"""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import re
import subprocess  # nosec B404 - the session's own git
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

#: The session contract's marker files (``runners.session_launcher``).
SESSION_DONE_MARKER = ".marcus_session_done"
CHORE_DONE_MARKER = ".marcus_chore_done"
RETRY_MARKER = ".marcus_retry_after"
DEFAULT_RETRY_SECONDS = 30


@dataclass(frozen=True)
class Identity:
    """Who the builder registers as."""

    agent_id: str
    name: str
    role: str
    skills: List[str]


def parse_identity(prompt: str) -> Identity:
    """
    Read the builder's identity from the prompt the launcher rendered.

    Parameters
    ----------
    prompt : str
        The text of ``templates/session_prompt.md`` filled for this session.

    Returns
    -------
    Identity
        The ``agent_id``, ``name``, ``role`` and ``skills`` it lists.

    Raises
    ------
    ValueError
        When a field is missing.
    """
    fields: Dict[str, Any] = {}
    for key in ("agent_id", "name", "role"):
        match = re.search(rf'^\s*- {key}: "([^"]*)"', prompt, re.MULTILINE)
        if not match:
            raise ValueError(f"the prompt names no {key}")
        fields[key] = match.group(1)
    skills = re.search(r"^\s*- skills: (\[.*\])", prompt, re.MULTILINE)
    if not skills:
        raise ValueError("the prompt names no skills")
    return Identity(
        fields["agent_id"], fields["name"], fields["role"], json.loads(skills.group(1))
    )


def run_git(workspace: Path, *args: str) -> str:
    """Run git in the workspace and return its output."""
    return subprocess.run(  # nosec B603 B607 - fixed git argv
        ["git", "-C", str(workspace), *args],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


def play_chore(
    client: Any,
    workspace: Path,
    identity: Identity,
    project_id: str,
    plan: Dict[str, Any],
    next_attempt: Callable[[str], int],
    git: Callable[..., str] = run_git,
) -> str:
    """
    Play one chore: register, take a card, do its planned attempt, close it.

    Parameters
    ----------
    client : Any
        A connected MCP client with ``call_tool(name, arguments)``.
    workspace : Path
        The session's worktree.
    identity : Identity
        Who the builder registers as.
    project_id : str
        The project from ``project_info.json``.
    plan : Dict[str, Any]
        ``{"cards": {<card name>: [<attempt>, ...]}}``; each attempt has
        ``files`` (path to text) and optionally ``tests_run``, and
        ``"commit": false`` for a builder that forgets to commit.
    next_attempt : Callable[[str], int]
        Returns how many times a card id has been played before, and counts
        this play.
    git : Callable[..., str]
        Runs git in the workspace; a stand-in for tests.

    Returns
    -------
    str
        ``drained``, ``waiting``, ``closed`` or ``refused``.
    """
    client.call_tool(
        "register_agent",
        {
            "agent_id": identity.agent_id,
            "name": identity.name,
            "role": identity.role,
            "skills": list(identity.skills),
            "project_id": project_id,
        },
    )
    reply = client.call_tool("request_next_task", {"agent_id": identity.agent_id}) or {}
    if reply.get("status") == "BOARD_DRAINED":
        (workspace / SESSION_DONE_MARKER).touch()
        print("SESSION DONE: board drained")
        return "drained"
    task = reply.get("task")
    if not isinstance(task, dict) or not task.get("id"):
        wait = reply.get("retry_after_seconds") or DEFAULT_RETRY_SECONDS
        (workspace / RETRY_MARKER).write_text(f"{int(wait)}\n")
        print(f"no card this chore; waiting {int(wait)}s")
        return "waiting"
    card_id, name = str(task["id"]), str(task.get("name", ""))
    attempts: Sequence[Dict[str, Any]] = (plan.get("cards") or {}).get(name) or [{}]
    played = next_attempt(card_id)
    attempt = attempts[min(played, len(attempts) - 1)]
    # The worker contract: take the latest completed work before each task.
    git(workspace, "merge", "main", "--no-edit")
    files: Dict[str, str] = dict(attempt.get("files") or {})
    for path, text in files.items():
        target = workspace / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)
    if attempt.get("commit", True):
        if files:
            git(workspace, "add", *files)
        git(
            workspace,
            "commit",
            "-q",
            "--allow-empty",
            "-m",
            f"{name}, attempt {played + 1}",
        )
    evidence: Dict[str, Any] = {
        "files_changed": sorted(files),
        "tests_run": list(attempt.get("tests_run") or []),
        "branch": git(workspace, "rev-parse", "--abbrev-ref", "HEAD"),
        "commit": git(workspace, "rev-parse", "HEAD"),
    }
    if task.get("task_type") == "integration":
        evidence["composition"] = sorted(files)
        evidence["start_command"] = attempt.get("start_command")
    arguments: Dict[str, Any] = {
        "agent_id": identity.agent_id,
        "task_id": card_id,
        "status": "completed",
        "progress": 100,
        "message": f"Scripted attempt {played + 1} of {name!r}.",
        "evidence": evidence,
    }
    if reply.get("lease_epoch") is not None:
        arguments["lease_epoch"] = reply["lease_epoch"]
    # Real builders say "100%" before they say "completed". That closed the
    # card without its evidence once (#1210), so every rehearsal does it.
    nearly = {k: v for k, v in arguments.items() if k != "evidence"}
    client.call_tool("report_task_progress", {**nearly, "status": "in_progress"})
    closed = client.call_tool("report_task_progress", arguments) or {}
    if closed.get("success") is True:
        (workspace / CHORE_DONE_MARKER).touch()
        print(f"closed {name!r} with attempt {played + 1}")
        return "closed"
    print(f"the close of {name!r} was refused: {json.dumps(closed)[:500]}")
    return "refused"


def shared_counter(path: Path) -> Callable[[str], int]:
    """
    Return a ``next_attempt`` that counts plays in a file every session shares.

    Parameters
    ----------
    path : Path
        The JSON file; created on first use.

    Returns
    -------
    Callable[[str], int]
        Reads and increments a card's count under an exclusive lock.
    """

    def next_attempt(card_id: str) -> int:
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a+", encoding="utf-8") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            handle.seek(0)
            text = handle.read()
            counts: Dict[str, int] = json.loads(text) if text.strip() else {}
            played = int(counts.get(card_id, 0))
            counts[card_id] = played + 1
            handle.seek(0)
            handle.truncate()
            handle.write(json.dumps(counts))
            handle.flush()
        return played

    return next_attempt


def main(argv: Optional[Sequence[str]] = None) -> int:
    """
    Run one chore from the command line.

    Parameters
    ----------
    argv : Optional[Sequence[str]]
        The arguments; ``sys.argv`` by default.

    Returns
    -------
    int
        0 when the chore ended as the contract allows; 1 when the close was
        refused or the server could not be reached.
    """
    from runners.marcus_client import MarcusMCPClient

    parser = argparse.ArgumentParser(prog="python -m runners.scripted_builder")
    for flag in ("--workspace", "--prompt", "--plan", "--state"):
        parser.add_argument(flag, required=True, type=Path)
    args = parser.parse_args(argv)
    identity = parse_identity(args.prompt.read_text())
    project_id = json.loads((args.workspace / "project_info.json").read_text())[
        "project_id"
    ]
    plan = json.loads(args.plan.read_text()) if args.plan.exists() else {}
    client = MarcusMCPClient(os.environ["MARCUS_MCP_URL"], timeout=120)
    if not client.connect():
        print("could not reach the Marcus server")
        return 1
    outcome = play_chore(
        client, args.workspace, identity, project_id, plan, shared_counter(args.state)
    )
    return 1 if outcome == "refused" else 0


if __name__ == "__main__":
    sys.exit(main())
