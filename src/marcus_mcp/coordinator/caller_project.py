"""Which project a tool call is about, from what the caller said (issue #1014).

One Marcus server can hold several projects, each with its own board. The
server also has an *active* project: whichever was created or switched to
last. ADR-0013 K6 (accepted 2026-11-06) says a write is stamped from what the
caller says, never from the active project, because on a server holding
several projects the active one need not be the caller's. ``create_tasks``
and ``get_project_status`` were the last contract tools that still used it;
a card meant for one project landed on another without an error.

A caller names its project in any of three ways, and every one it gives must
agree:

``project_id``
    The registry id ``create_project`` replies with. The key; never
    ambiguous.
``agent_id``
    A registered agent; its project is the one it registered to
    (:func:`~src.marcus_mcp.coordinator.agent_project.project_for_agent`).
``project_name``
    Either the name ``create_project`` replied with or the registered name
    ``list_projects`` shows (a SQLite project registers as
    ``"<name> - Main Board"``). Names are not unique, so a name more than
    one project carries is refused, naming each id.

A write that names no project is refused. A read that names none describes
the active project and says so (:attr:`CallerProject.from_active_project`);
its reply carries the project's id, so the caller can see which it got.
"""

import difflib
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from src.core.project_registry import ProjectConfig
from src.marcus_mcp.coordinator.agent_project import project_for_agent

#: How many similar names a refusal suggests for an unknown name.
_SUGGESTIONS = 5


@dataclass(frozen=True)
class CallerProject:
    """The outcome of resolving a caller's project.

    Attributes
    ----------
    project : Optional[ProjectConfig]
        The project the call is about, or ``None`` when it was refused or,
        for a read, when no project is active.
    error : Optional[Dict[str, Any]]
        A tool reply refusing the call (``success: False`` with an
        ``error_code``), or ``None`` when the project resolved.
    from_active_project : bool
        True when the caller named no project and the read fell back to the
        active project.
    """

    project: Optional[ProjectConfig]
    error: Optional[Dict[str, Any]]
    from_active_project: bool = False


def _refusal(tool: str, code: str, message: str, **extra: Any) -> CallerProject:
    """Build a refusal in the shape every contract tool replies with."""
    reply: Dict[str, Any] = {
        "success": False,
        "error": f"{tool}: {message}",
        "error_code": code,
        "hint": (
            "Name the project with project_id (the id create_project replied "
            "with), agent_id (a registered agent of the project), or "
            "project_name."
        ),
    }
    reply.update(extra)
    return CallerProject(project=None, error=reply)


def _plain_name(project: ProjectConfig) -> str:
    """Return the name ``create_project`` replied with for this project."""
    config = project.provider_config or {}
    return str(config.get("project_name") or project.name or "")


async def _by_name(state: Any, tool: str, name: str) -> "ProjectConfig | CallerProject":
    """Resolve a project name, or return the refusal."""
    wanted = name.strip()
    projects: List[ProjectConfig] = await state.project_registry.list_projects()
    matches = [p for p in projects if wanted in {p.name, _plain_name(p)}]
    if len(matches) == 1:
        return matches[0]
    if matches:
        return _refusal(
            tool,
            "project_ambiguous",
            f"{len(matches)} projects are named {wanted!r}; pass project_id.",
            matches=[{"id": p.id, "name": p.name} for p in matches],
        )
    names = sorted({n for p in projects for n in (p.name, _plain_name(p)) if n})
    return _refusal(
        tool,
        "project_not_found",
        f"no project is named {wanted!r}.",
        similar=difflib.get_close_matches(wanted, names, n=_SUGGESTIONS),
    )


async def resolve_caller_project(
    state: Any,
    *,
    tool: str,
    require: bool,
    project_id: Optional[str] = None,
    agent_id: Optional[str] = None,
    project_name: Optional[str] = None,
) -> CallerProject:
    """Return the project a call is about, or the refusal to send back.

    Parameters
    ----------
    state : Any
        Marcus server state; ``project_registry`` and ``agent_project_map``
        are read, nothing is written.
    tool : str
        The calling tool's name, for the refusal message.
    require : bool
        True for a write: naming no project is refused. False for a read:
        naming none describes the active project.
    project_id : Optional[str]
        The registry id of the project.
    agent_id : Optional[str]
        A registered agent whose project is meant.
    project_name : Optional[str]
        The name ``create_project`` replied with, or the registered name.

    Returns
    -------
    CallerProject
        The project, or a refusal. The active project is consulted only for
        a read that names no project; it never replaces a project the
        caller named, and the server's active project is never changed.
    """
    registry = state.project_registry
    resolved: Dict[str, ProjectConfig] = {}

    if project_id:
        project = await registry.get_project(str(project_id))
        if project is None:
            return _refusal(
                tool, "project_not_found", f"no project has id {project_id!r}."
            )
        resolved["project_id"] = project

    if agent_id:
        owner = project_for_agent(str(agent_id), state)
        if owner is None:
            return _refusal(
                tool,
                "agent_not_registered",
                f"agent {agent_id!r} is not registered to any project.",
            )
        project = await registry.get_project(owner)
        if project is None:
            return _refusal(
                tool,
                "project_not_found",
                f"agent {agent_id!r} is registered to project {owner!r}, "
                "which the registry no longer holds.",
            )
        resolved["agent_id"] = project

    if project_name and str(project_name).strip():
        found = await _by_name(state, tool, str(project_name))
        if isinstance(found, CallerProject):
            return found
        resolved["project_name"] = found

    ids = {p.id for p in resolved.values()}
    if len(ids) > 1:
        return _refusal(
            tool,
            "project_conflict",
            "the project selectors name different projects: "
            + ", ".join(f"{k} -> {p.id}" for k, p in resolved.items())
            + ".",
        )
    if resolved:
        return CallerProject(project=next(iter(resolved.values())), error=None)

    if require:
        return _refusal(
            tool,
            "project_required",
            "the call names no project. A write is never sent to the "
            "server's active project, which need not be yours (ADR-0013 K6).",
        )
    active = await registry.get_active_project()
    return CallerProject(project=active, error=None, from_active_project=True)
