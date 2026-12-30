"""Which board the server serves (issue #984).

``state.kanban_client`` is the server's one board: agents are offered its
cards, and what they report is written to it. Only the kernel may replace it.
The planner, which turns a description into cards, used to do that itself, in
three places; it now asks for a board here and is handed one.
"""

import logging
from typing import Any, Optional

logger = logging.getLogger(__name__)


def _provider_of(client: Any) -> Optional[str]:
    """Return the name of a board's provider, for the log."""
    provider = getattr(client, "provider", None)
    return None if provider is None else str(getattr(provider, "value", provider))


async def open_board_for_new_project(
    state: Any, provider: str, project_name: str
) -> Any:
    """
    Open a board for a project that is about to be made, and serve it.

    The board is always a new client, never the served one with its project
    taken out. That one is often the very object the project manager keeps for
    the active project; pointing it at another project sent the first one's
    agents to the second one's cards (issue #856).

    It takes its place only once it is connected. The caller has to call
    :func:`serve_active_board` when nothing comes of the project, and to see
    to it that one project is made at a time, as ``create_project`` does with
    its lock (issue #610).

    Parameters
    ----------
    state : Any
        Marcus server state.
    provider : str
        The kind of board, such as ``sqlite``.
    project_name : str
        The new project, for the log.

    Returns
    -------
    Any
        The new board's client.

    Raises
    ------
    Exception
        Whatever the provider raises when it cannot be made or connected. The
        served board is then the one it was.
    """
    from src.integrations.kanban_factory import KanbanFactory

    before = _provider_of(getattr(state, "kanban_client", None))
    board = KanbanFactory.create(provider)
    if hasattr(board, "connect"):
        await board.connect()
    state.kanban_client = board
    logger.info(
        f"Initialized kanban client (provider={provider}, was={before}) "
        f"for new project '{project_name}'"
    )
    return state.kanban_client


async def serve_active_board(state: Any, otherwise: Any) -> None:
    """
    Serve the board of the active project.

    Parameters
    ----------
    state : Any
        Marcus server state.
    otherwise : Any
        The board to serve when there is no active project to ask for one, as
        on a server that runs on one plain board, or when it cannot be had.
    """
    board = None
    manager = getattr(state, "project_manager", None)
    if manager is not None:
        try:
            board = await manager.get_kanban_client()
        except Exception as e:  # noqa: BLE001 - must not hide why it was called
            logger.warning(f"Could not get the active project's board: {e}")
    state.kanban_client = board if board is not None else otherwise
