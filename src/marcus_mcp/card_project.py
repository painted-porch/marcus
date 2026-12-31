"""A card an agent holds is found in its own project (issue #1216).

The server keeps the cards of one project in memory, the active one's, in
``state.project_tasks``. A tool that looks for a held card there misses it in
two cases: another project was opened after the card was claimed, or the
server restarted and nobody has asked for work yet. The completion path then
took a card it could not see for one that needs no evidence and closed it, and
``request_task_park`` and ``request_task_decline`` told the agent that its
card does not exist.

:func:`state_for_card` gives such a tool a state in which the card is there.
It never changes which project is active: new work is still offered from the
active project only (known gap 1 of ``docs/architecture/kernel-contract.md``).
"""

import logging
from typing import Any, List, Optional

from src.core.kanban_project_scope import bound_project_id
from src.core.models import Task
from src.marcus_mcp.kanban_task_sync import sync_on_write

logger = logging.getLogger(__name__)


#: What a view has of its own: everything on the server's state that says which
#: project is open. The id is also the key of what is cached for each project.
_OWN = ("project_tasks", "kanban_client", "current_project_id", "current_project_name")


class ProjectView:
    """The server's state, as it would be with another project open.

    Leases, agents, locks and everything else are the server's own, read and
    written through. Only the four in ``_OWN`` differ, so a tool that runs on
    a view does to a card's own project what it otherwise does to the active
    one.
    """

    def __init__(
        self, state: Any, project_id: str, name: str, client: Any, tasks: List[Task]
    ) -> None:
        """
        Put another project's board in front of the server's state.

        Parameters
        ----------
        state : Any
            Marcus server state.
        project_id : str
            The other project.
        name : str
            Its name.
        client : Any
            Its kanban client.
        tasks : List[Task]
            Its cards, read just now.
        """
        # Past __setattr__ below, which writes everything else to the server.
        object.__setattr__(self, "_state", state)
        object.__setattr__(self, "current_project_id", project_id)
        object.__setattr__(self, "current_project_name", name)
        object.__setattr__(self, "project_tasks", tasks)
        object.__setattr__(
            self, "kanban_client", sync_on_write(client, lambda: self.project_tasks)
        )

    def __getattr__(self, name: str) -> Any:
        """Read everything not defined here from the server's state."""
        return getattr(self._state, name)

    def __setattr__(self, name: str, value: Any) -> None:
        """Write to the server's state, except to the four that differ."""
        if name in _OWN:
            object.__setattr__(self, name, value)
            return
        setattr(self._state, name, value)


def _in_memory(state: Any, task_id: str) -> Optional[Task]:
    """Return the card, if the server has it in memory.

    Parameters
    ----------
    state : Any
        Marcus server state.
    task_id : str
        The card.

    Returns
    -------
    Optional[Task]
        The card, which can be of a project that is no longer the open one:
        ``switch_project`` opens another board and reads no card of it.
    """
    cards = getattr(state, "project_tasks", None)
    if not isinstance(cards, list):
        return None
    return next((card for card in cards if card.id == task_id), None)


def _project_of(state: Any, agent_id: str, task_id: str) -> Optional[str]:
    """Return the project a card belongs to, as its claim has it.

    Parameters
    ----------
    state : Any
        Marcus server state.
    agent_id : str
        The agent that called.
    task_id : str
        The card.

    Returns
    -------
    Optional[str]
        The project of the card's live lease, else the one the agent is
        registered to, else the one the card in memory names, else None.
    """
    leases = getattr(getattr(state, "lease_manager", None), "active_leases", None)
    lease = leases.get(task_id) if isinstance(leases, dict) else None
    registered = getattr(state, "agent_project_map", None)
    for project_id in (
        getattr(lease, "project_id", None),
        registered.get(agent_id) if isinstance(registered, dict) else None,
        getattr(_in_memory(state, task_id), "project_id", None),
    ):
        if isinstance(project_id, str) and project_id:
            return project_id
    return None


async def load_open_project(state: Any, agent_id: str, task_id: str) -> bool:
    """Read the active project's cards again if a card of it is not in memory.

    That is so after a restart, until somebody asks for work, and after
    ``switch_project``.

    Parameters
    ----------
    state : Any
        Marcus server state.
    agent_id : str
        The agent that called.
    task_id : str
        The card it named.

    Returns
    -------
    bool
        True when there is nothing more to look for: the card was in memory
        and is the active project's, or the active project has just been read
        for it. False when the card's project is another one, or not known.
    """
    open_project = bound_project_id(getattr(state, "kanban_client", None))
    known = isinstance(open_project, str) and bool(open_project)
    card = _in_memory(state, task_id)
    if card is not None and not (
        known and card.project_id and card.project_id != open_project
    ):
        return True
    if not known:
        return False
    project_id = _project_of(state, agent_id, task_id)
    # With no claim to go by, a server that has read no card yet reads them.
    nothing_read = getattr(state, "project_tasks", None) == []
    if project_id != open_project and not (project_id is None and nothing_read):
        return False
    try:
        await state.refresh_project_state()
    except Exception as error:  # noqa: BLE001 - the tool says it has no card
        logger.warning("Could not read the cards again to find %s: %s", task_id, error)
    return True


async def state_for_card(state: Any, agent_id: str, task_id: str) -> Any:
    """Return a state in which the card an agent holds can be found.

    Parameters
    ----------
    state : Any
        Marcus server state.
    agent_id : str
        The agent that called.
    task_id : str
        The card it named.

    Returns
    -------
    Any
        ``state`` itself when the card is in memory and no other project was
        opened since, when its project is the active one, or when the card
        cannot be found anywhere, which the tool then says; otherwise a
        :class:`ProjectView` of the card's project.
    """
    if await load_open_project(state, agent_id, task_id):
        return state
    project_id = _project_of(state, agent_id, task_id)
    resolve = getattr(
        getattr(state, "project_manager", None), "get_project_board", None
    )
    if project_id is None or resolve is None:
        return state
    try:
        board = await resolve(project_id)
        if board is None:
            return state
        client, project_name = board
        tasks = await client.get_all_tasks()
    except Exception as error:  # noqa: BLE001 - the tool says it has no card
        logger.warning(
            "Could not read project %s to find card %s: %s", project_id, task_id, error
        )
        return state
    if not isinstance(tasks, list) or all(t.id != task_id for t in tasks):
        return state
    logger.info(
        "Card %s is in project %s, which is not the active one; working on its "
        "own board",
        task_id,
        project_id,
    )
    return ProjectView(state, project_id, project_name, client, list(tasks))
