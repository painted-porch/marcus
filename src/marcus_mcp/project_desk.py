"""What the server has at hand of each project (issue #1227).

A server can know many projects. It used to keep one board, one list of cards
and one summary, those of the project that was opened last, so the agents of
every other project were told that there is no work.

Now each project has a :class:`ProjectDesk` with these of its own. One of them
is the **open** project's: it is what the tools that name no project are about.
An agent's call never goes by that. :func:`state_for_agent` and
:func:`state_for_card` give it a :class:`ProjectView`, the server's state with
the desk of the agent's project on it, for as long as the call lasts. Opening
another project in the meantime changes nothing for the call.

Agents, leases, file locks and records are the server's, one of each for all
projects.
"""

import inspect
import logging
from datetime import datetime, timezone
from typing import Any, Dict, Iterator, List, Optional, Tuple

from src.core.gridlock_detector import GridlockDetector
from src.core.kanban_project_scope import bound_project_id
from src.core.models import ProjectState, RiskLevel, Task, TaskStatus
from src.marcus_mcp.coordinator.caller_project import resolve_caller_project
from src.marcus_mcp.kanban_task_sync import TaskSyncingKanbanClient, sync_on_write

logger = logging.getLogger(__name__)


class ProjectDesk:
    """A project's board, its cards as they were last read, and their summary.

    Parameters
    ----------
    project_id : Optional[str]
        The project's registry id. None for a board that belongs to no
        registered project: a server's plain board, or the board of a project
        that is being made.

    Attributes
    ----------
    name : str
        The project's name.
    client : Any
        Its board. A write through it also lands on ``cards`` (ADR-0013 K13).
    cards : List[Task]
        Its cards.
    summary : Optional[ProjectState]
        How many cards there are, and how many are done. None until a board
        with cards has been read.
    gridlock : GridlockDetector
        Who was told that there is no work, and when somebody was last warned
        that nothing can go on. Two projects must not share these.
    """

    def __init__(self, project_id: Optional[str] = None) -> None:
        self.project_id = project_id
        self.name = project_id or ""
        self.client: Any = None
        self.cards: List[Task] = []
        self.summary: Optional[ProjectState] = None
        self.gridlock = GridlockDetector(
            request_threshold=3, time_window_minutes=5, alert_cooldown_minutes=10
        )

    def serve(self, client: Any, name: Optional[str] = None) -> None:
        """
        Put a board on the desk.

        Parameters
        ----------
        client : Any
            The board's client, or None. One that syncs another list of cards
            is taken out of that wrapping first.
        name : Optional[str]
            The project's name, when it is known.
        """
        self.name = name or self.name
        inner = client._inner if isinstance(client, TaskSyncingKanbanClient) else client
        mine = self.client
        if isinstance(mine, TaskSyncingKanbanClient) and mine._inner is inner:
            return
        self.client = sync_on_write(inner, lambda: self.cards)

    def card(self, task_id: str) -> Optional[Task]:
        """Return a card as it was last read, or None.

        Parameters
        ----------
        task_id : str
            The card.

        Returns
        -------
        Optional[Task]
            The card in memory.
        """
        return next((card for card in self.cards if card.id == task_id), None)

    async def read(self, server: Any) -> None:
        """
        Read the cards from the board again, and tell who works with them.

        Parameters
        ----------
        server : Any
            Marcus server state: its memory, its leases and its log.

        Raises
        ------
        Exception
            Whatever the board raises when it cannot be read.
        """
        try:
            if self.client is not None:
                before = {
                    card.id: card.recovery_info
                    for card in self.cards
                    if card.recovery_info
                }
                self.cards = list(await self.client.get_all_tasks())
                logger.info(f"Refreshed {len(self.cards)} cards from the board")
                self._keep_notes(before)
                self._forget_foundation_contract()
            memory = getattr(server, "memory", None)
            if memory and self.cards:
                memory.update_project_tasks(self.cards, self.project_id)
            self._sum_up()
            leases = getattr(server, "lease_manager", None)
            if leases:
                leases.update_task_list(self.cards, self.project_id)
            server.log_event(
                "project_state_refreshed",
                {
                    "project_id": self.project_id,
                    "task_count": len(self.cards),
                    "project_state": self._summary_as_data(),
                },
            )
        except Exception as error:
            server.log_event("project_state_refresh_error", {"error": str(error)})
            raise

    def _keep_notes(self, before: Dict[str, Any]) -> None:
        """Put notes for a card's next agent back that the board did not give.

        Boards other than SQLite keep no note, and a write can fail; otherwise
        the board's is the newer one (issue #1216).
        """
        for card in self.cards:
            kept, on_board = before.get(card.id), card.recovery_info
            if kept and (on_board is None or kept.recovered_at > on_board.recovered_at):
                card.recovery_info = kept

    def _forget_foundation_contract(self) -> None:
        """Drop the cached documents of the shared cards: the cards may differ."""
        try:
            from src.marcus_mcp.tools.context import (
                invalidate_foundation_contract_cache,
            )

            invalidate_foundation_contract_cache(self.project_id)
        except Exception as error:  # noqa: BLE001 - never break a refresh
            logger.debug(f"The foundation contract's cache was kept: {error}")

    def _sum_up(self) -> None:
        """Count the cards."""
        if not self.cards:
            return
        total = len(self.cards)
        done = sum(card.status == TaskStatus.DONE for card in self.cards)
        self.summary = ProjectState(
            board_id=getattr(self.client, "board_id", "unknown"),
            project_name=self.name or "Current Project",
            total_tasks=total,
            completed_tasks=done,
            in_progress_tasks=sum(
                card.status == TaskStatus.IN_PROGRESS for card in self.cards
            ),
            blocked_tasks=0,
            progress_percent=done / total * 100,
            overdue_tasks=[],
            team_velocity=0.0,
            risk_level=RiskLevel.LOW,
            last_updated=datetime.now(timezone.utc),
        )

    def _summary_as_data(self) -> Optional[Dict[str, Any]]:
        """Return the summary as the log can write it."""
        if self.summary is None:
            return None
        return {
            "board_id": self.summary.board_id,
            "project_name": self.summary.project_name,
            "total_tasks": self.summary.total_tasks,
            "completed_tasks": self.summary.completed_tasks,
            "in_progress_tasks": self.summary.in_progress_tasks,
            "blocked_tasks": self.summary.blocked_tasks,
            "progress_percent": self.summary.progress_percent,
            "team_velocity": self.summary.team_velocity,
            "risk_level": self.summary.risk_level.value,
            "last_updated": self.summary.last_updated.isoformat(),
        }


#: What a view has of its own, and where the desk keeps it. Everything else a
#: tool reads or writes is the server's.
_ON_THE_DESK = {
    "project_tasks": "cards",
    "project_state": "summary",
    "kanban_client": "client",
    "current_project_id": "project_id",
    "current_project_name": "name",
    "gridlock_detector": "gridlock",
}


class ProjectView:
    """The server's state with one project's desk on it, for one call."""

    def __init__(self, state: Any, desk: ProjectDesk) -> None:
        """
        Put a desk in front of the server's state.

        Parameters
        ----------
        state : Any
            Marcus server state.
        desk : ProjectDesk
            The project the call is about.
        """
        # Past __setattr__ below, which writes everything else to the server.
        object.__setattr__(self, "_state", state)
        object.__setattr__(self, "_desk", desk)

    def __getattr__(self, name: str) -> Any:
        """Read what is the project's from its desk, and the rest from the server."""
        if name in _ON_THE_DESK:
            return getattr(self._desk, _ON_THE_DESK[name])
        return getattr(self._state, name)

    def __setattr__(self, name: str, value: Any) -> None:
        """Write what is the project's to its desk, and the rest to the server."""
        if name in _ON_THE_DESK:
            setattr(self._desk, _ON_THE_DESK[name], value)
        else:
            setattr(self._state, name, value)

    async def refresh_project_state(self) -> None:
        """Read this project's cards again, not the open one's."""
        await self._desk.read(self._state)

    async def initialize_kanban(self) -> None:
        """Do nothing: a desk in a view has its board."""


def desks_of(state: Any) -> Dict[str, ProjectDesk]:
    """Return the server's desks by project id."""
    desks = getattr(state, "desks", None)
    if not isinstance(desks, dict):
        desks = {}
        state.desks = desks
    return desks


def card_in_memory(
    state: Any, task_id: str, project_id: Optional[str]
) -> Optional[Task]:
    """
    Return a card as the server last read it, and read nothing.

    Parameters
    ----------
    state : Any
        Marcus server state.
    task_id : str
        The card.
    project_id : Optional[str]
        Its project, when that is known.

    Returns
    -------
    Optional[Task]
        The card on its project's desk, else among the open project's cards,
        else None.
    """
    desk = desks_of(state).get(project_id) if isinstance(project_id, str) else None
    if desk is not None and (card := desk.card(task_id)) is not None:
        return card
    cards = getattr(state, "project_tasks", None) or []
    return next((card for card in cards if card.id == task_id), None)


async def desk_of(state: Any, project_id: Optional[str]) -> Optional[ProjectDesk]:
    """
    Return a project's desk with its board on it, and open no project.

    Parameters
    ----------
    state : Any
        Marcus server state.
    project_id : Optional[str]
        The project.

    Returns
    -------
    Optional[ProjectDesk]
        The desk. Its cards are those of the last reading, and none before the
        first. None when the server knows no such project, or cannot open its
        board; the log says which.
    """
    resolve = getattr(
        getattr(state, "project_manager", None), "get_project_board", None
    )
    if not project_id or resolve is None:
        return None
    try:
        # Asked for at each call: a board that was not used for a while is
        # closed, and one that is registered again is another object.
        board = await resolve(project_id)
    except Exception as error:  # noqa: BLE001 - the caller goes on without it
        logger.warning("Could not open the board of project %s: %s", project_id, error)
        return None
    if board is None:
        return None
    client, name = board
    desk = desks_of(state).setdefault(project_id, ProjectDesk(project_id))
    desk.serve(client, name)
    if getattr(state, "lease_manager", False) is None:
        # A server that has opened no project has no leases yet (issue #1022).
        ensure = getattr(state, "ensure_lease_monitor_running", None)
        begun = ensure(desk.client) if callable(ensure) else None
        if inspect.isawaitable(begun):
            await begun
    return desk


async def state_for_agent(state: Any, agent_id: str) -> Any:
    """
    Return the server's state with the desk of an agent's project on it.

    Parameters
    ----------
    state : Any
        Marcus server state.
    agent_id : str
        The agent that called.

    Returns
    -------
    Any
        A :class:`ProjectView` of the project the agent is registered to.
        ``state`` itself when the agent is not registered, or its project has
        no board of its own here, as on a server with one plain board.
    """
    desk = await desk_of(state, _registered_project(state, agent_id))
    return state if desk is None else ProjectView(state, desk)


def _registered_project(state: Any, agent_id: str) -> Optional[str]:
    """Return the project an agent is registered to, or None."""
    registered = getattr(state, "agent_project_map", None)
    project_id = registered.get(agent_id) if isinstance(registered, dict) else None
    return project_id if isinstance(project_id, str) and project_id else None


def _leased_project(state: Any, task_id: str) -> Optional[str]:
    """Return the project a card's live claim names, or None."""
    leases = getattr(getattr(state, "lease_manager", None), "active_leases", None)
    lease = leases.get(task_id) if isinstance(leases, dict) else None
    project_id = getattr(lease, "project_id", None)
    return project_id if isinstance(project_id, str) and project_id else None


def _other_projects(state: Any) -> Iterator[str]:
    """Name the projects a card can be in that no claim and no agent names."""
    open_project = bound_project_id(getattr(state, "kanban_client", None))
    if isinstance(open_project, str) and open_project:
        yield open_project
    yield from desks_of(state)
    registered = getattr(state, "agent_project_map", None)
    if isinstance(registered, dict):
        yield from (p for p in registered.values() if isinstance(p, str) and p)


async def _has(state: Any, desk: ProjectDesk, task_id: str) -> bool:
    """Say whether a card is in a project, reading its board if need be."""
    if desk.card(task_id) is not None:
        return True
    try:
        await desk.read(state)
    except Exception as error:  # noqa: BLE001 - the tool says it has no card
        logger.warning(
            "Could not read project %s to find card %s: %s",
            desk.project_id,
            task_id,
            error,
        )
    return desk.card(task_id) is not None


async def state_for_card(state: Any, agent_id: str, task_id: str) -> Any:
    """
    Return the server's state with the desk of a card's project on it.

    The card's claim says which project that is, and then its agent's
    registration; an agent reaches no card of another project. Only a call that
    has neither, as ``get_task_context`` for a card that nobody holds, looks
    through the projects the server knows.

    Parameters
    ----------
    state : Any
        Marcus server state.
    agent_id : str
        The agent that called, or an empty string for a tool that an operator
        calls or that names no agent.
    task_id : str
        The card it named.

    Returns
    -------
    Any
        A :class:`ProjectView` in which the card is found. When it is nowhere,
        one of the agent's project, or ``state`` itself, in which the tool then
        says that there is no such card.
    """
    own: Optional[ProjectDesk] = None
    named = (_leased_project(state, task_id), _registered_project(state, agent_id))
    for project_id in dict.fromkeys(named):
        desk = await desk_of(state, project_id)
        if desk is not None:
            own = own or desk
            if await _has(state, desk, task_id):
                return ProjectView(state, desk)
    if own is not None:
        # Not looked for elsewhere: an agent has no business with a card of
        # another project, and the tool says that there is no such card.
        return ProjectView(state, own)

    others: List[ProjectDesk] = []
    for project_id in dict.fromkeys(_other_projects(state)):
        if project_id not in named:
            desk = await desk_of(state, project_id)
            if desk is not None:
                others.append(desk)
    for desk in others:
        if desk.card(task_id) is not None:
            return ProjectView(state, desk)
    for desk in others:
        if await _has(state, desk, task_id):
            return ProjectView(state, desk)

    # A server with one plain board, whose cards belong to no project it knows.
    cards = getattr(state, "project_tasks", None)
    if isinstance(cards, list) and any(card.id == task_id for card in cards):
        return state
    try:
        await state.refresh_project_state()
    except Exception as error:  # noqa: BLE001 - the tool says it has no card
        logger.warning("Could not read the cards to find %s: %s", task_id, error)
    return state


async def state_to_describe(
    state: Any, tool: str, project_id: Optional[str] = None
) -> Tuple[Any, Dict[str, Optional[str]], Optional[Dict[str, Any]]]:
    """
    Return the state of the project that a tool describes, and its name.

    Parameters
    ----------
    state : Any
        Marcus server state.
    tool : str
        The tool, for a refusal.
    project_id : Optional[str]
        The project the caller named. Without one it is the open project.

    Returns
    -------
    Tuple[Any, Dict[str, Optional[str]], Optional[Dict[str, Any]]]
        The state with the project's desk on it; the project's ``id`` and
        ``name`` for the reply, both None on a server with one plain board; and
        the reply to send instead when the project is not known or its board
        cannot be opened, else None. No project is opened.
    """
    wanted = project_id or getattr(state, "current_project_id", None)
    if project_id:
        found = await resolve_caller_project(
            state, tool=tool, require=False, project_id=project_id
        )
        if found.error is not None:
            return state, {}, found.error
    desk = await desk_of(state, wanted if isinstance(wanted, str) else None)
    if desk is None:
        if not project_id:
            return state, {"id": None, "name": None}, None
        return (
            state,
            {},
            {
                "success": False,
                "error": f"{tool}: the board of project {project_id!r} "
                "could not be opened",
                "error_code": "board_unavailable",
            },
        )
    return ProjectView(state, desk), {"id": desk.project_id, "name": desk.name}, None
