"""Verification for session runs: the config block, the kernel option, the verifier.

Issue #967 (modularization step 34). A run's ``config.yaml`` may carry a
``verification`` block naming the commands every check card runs::

    verification:
      commands: ["python -m pytest -q"]          # every verify card
      product_commands: ["python -m app --help"]  # every verify-product card
      python: /path/to/marcus-software/.venv/bin/python

When it does, the launcher turns on the kernel's ``verification_cards``
option (contract 2.10.0, #966), so the decomposer writes a check card after
every builder's card, and starts one verifier agent from marcus-software
(``python -m marcus_software.verifier``) beside the builder sessions to take
them. Without the block nothing changes.

The commands come from the run's config, not from the builders and not from
a model: Larry decided this on 2026-12-22 (option 1 of the step 34 decision;
Marcus authoring them at setup is a later step, with #932). Verification
commands are part of the task contract, never the builder's choice
(Multi-Agency Proclamation v2, #636).

The kernel never imports marcus-software; the verifier runs as its own
process, in whichever interpreter has marcus-software installed.
"""

from __future__ import annotations

import shlex
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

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
#: Keys the ``verification`` block may carry.
KNOWN_KEYS = ("commands", "product_commands", "python")
#: Provider keys the verifier's environment never holds: it makes no model
#: calls, so a key there could only be spent by mistake.
PROVIDER_KEYS = ("ANTHROPIC_API_KEY", "CLAUDE_API_KEY", "OPENAI_API_KEY")


def _commands(raw: Any, key: str) -> List[str]:
    if (
        not isinstance(raw, list)
        or not raw
        or not all(isinstance(c, str) and c.strip() for c in raw)
    ):
        raise ValueError(
            f"verification.{key} in config.yaml must be a non-empty list of "
            f"shell commands (got {raw!r})"
        )
    return [c.strip() for c in raw]


def parse_verification(raw: Any) -> Optional[Dict[str, Any]]:
    """
    Read the ``verification`` block of ``config.yaml``.

    Parameters
    ----------
    raw : Any
        The block as YAML loaded it, or None when the config has none.

    Returns
    -------
    Optional[Dict[str, Any]]
        None when verification is off; otherwise ``commands``, maybe
        ``product_commands``, and ``python``, the interpreter that runs the
        verifier (the launcher's own when the block names none).

    Raises
    ------
    ValueError
        When the block is not a mapping, names an unknown key, or would run
        no command.
    """
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ValueError(
            "verification in config.yaml must be a mapping with a commands list "
            f"(got {raw!r})"
        )
    unknown = sorted(set(raw) - set(KNOWN_KEYS))
    if unknown:
        raise ValueError(
            f"verification in config.yaml has unknown key(s) {unknown}; "
            f"expected only {list(KNOWN_KEYS)}"
        )
    parsed: Dict[str, Any] = {"commands": _commands(raw.get("commands"), "commands")}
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

    Returns
    -------
    str
        The script text.
    """
    agent_id = agent_id or verifier_agent_id(project_id)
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
        )
    )
    log = shlex.quote(str(log_file))
    return f"""#!/bin/bash
# The verifier for this run (issue #967): it takes the check cards, runs the
# commands written on them at the builder's commit, and closes each card
# passed or sends the work back. It makes no model calls.
unset {" ".join(PROVIDER_KEYS)}
set -o pipefail
mkdir -p {shlex.quote(str(log_file.parent))}
echo "[verifier] project {project_id}, repository {repo}" | tee -a {log}
{command} 2>&1 | tee -a {log}
rc=$?
echo "[verifier] verifier ended rc=$rc" | tee -a {log}
"""
