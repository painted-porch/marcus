"""A new project becomes one the server knows, and the active one (issue #985).

The planner turns a description into cards and puts them on a board. Entering
the project in the registry and making it the active one is the kernel's: the
registry is what a restarted server reads, and the active project is the one
whose cards agents are offered.
"""

import logging
from datetime import datetime, timezone
from typing import Any, Dict, Mapping, Optional

from src.core.error_framework import ErrorContext, KanbanIntegrationError
from src.core.project_registry import ProjectConfig
from src.marcus_mcp.project_board import serve_active_board
from src.marcus_mcp.project_creation_log import CreationLog

logger = logging.getLogger(__name__)

#: What a project's board is called when its provider does not say.
_MAIN_BOARD = "Main Board"


def _provider_config(
    board: Any, provider: str, project_name: str, board_name: str
) -> Dict[str, Any]:
    """
    Return what the registry has to keep to open the project's board again.

    Parameters
    ----------
    board : Any
        The project's kanban client, bound to it.
    provider : str
        The kind of board.
    project_name : str
        The project's name on the board.
    board_name : str
        The board's name.

    Returns
    -------
    Dict[str, Any]
        The registry's ``provider_config``.

    Raises
    ------
    KanbanIntegrationError
        The board does not say which project and board it is, so nothing could
        open it again.
    """
    if provider == "sqlite":
        from src.config.marcus_config import get_config
        from src.integrations.providers.sqlite_kanban import (
            default_sqlite_provider_paths,
        )

        kanban = get_config().kanban
        paths = default_sqlite_provider_paths(
            db_path=kanban.sqlite_db_path,
            attachments_dir=kanban.sqlite_attachments_dir,
        )
        config: Dict[str, Any] = {
            "db_path": paths["db_path"],
            "project_name": project_name,
            "attachments_dir": paths["attachments_dir"],
        }
        # A client made from this config later is bound to the same project
        # and finds the same folder.
        for key, attribute in (
            ("project_id", "project_id"),
            ("board_id", "board_id"),
            ("project_root", "_project_root"),
        ):
            if hasattr(board, attribute):
                config[key] = getattr(board, attribute)
        return config
    project_id = getattr(board, "project_id", None)
    board_id = getattr(board, "board_id", None)
    if not project_id or not board_id:
        raise KanbanIntegrationError(
            board_name=provider,
            operation="register_project",
            context=ErrorContext(
                operation="register_new_project",
                integration_name=provider,
                custom_context={
                    "details": "the board does not say which project it holds"
                },
            ),
        )
    return {
        "project_id": str(project_id),
        "project_name": project_name,
        "board_id": str(board_id),
        "board_name": board_name,
    }


async def _forget(state: Any, project_id: str) -> None:
    """
    Take a project out of the registry again, as far as that can be done.

    Parameters
    ----------
    state : Any
        Marcus server state.
    project_id : str
        The project, which may not have got there. Whatever goes wrong is
        logged: the caller is told why the project was not registered.
    """
    try:
        await state.project_registry.delete_project(project_id)
    except Exception as e:  # noqa: BLE001 - the first fault is the one to report
        logger.error(f"Project {project_id} is still in the registry: {e}")


async def register_new_project(
    state: Any,
    board: Any,
    *,
    provider: str,
    project_name: str,
    board_names: Optional[Mapping[str, str]] = None,
    task_type_registrations: Optional[Mapping[str, Dict[str, Any]]] = None,
) -> str:
    """
    Enter a new project in the registry, make it active and serve its board.

    Called once its cards are on the board.

    Parameters
    ----------
    state : Any
        Marcus server state.
    board : Any
        The project's kanban client, which its cards were written through.
    provider : str
        The kind of board, such as ``sqlite``.
    project_name : str
        The project's name, as its creator gave it.
    board_names : Optional[Mapping[str, str]]
        ``project_name`` and ``board_name`` as the board has them, where the
        provider may choose its own (Planka).
    task_type_registrations : Optional[Mapping[str, Dict[str, Any]]]
        The declaration of the project's card types (ADR-0013 K2), which goes
        on the project's record. It has been checked already.

    Returns
    -------
    str
        The project's id. It is the one its cards carry (GH-306), so that a
        decision or an artifact is kept under the id a card names.

    Raises
    ------
    Exception
        Whatever kept the project from being registered or made active. The
        project before it is then still the active one, the new one is not in
        the registry, and the caller must not report it as created.
    """
    names = board_names or {}
    name = names.get("project_name", project_name)
    board_name = names.get("board_name", _MAIN_BOARD)
    config = _provider_config(board, provider, name, board_name)
    now = datetime.now(timezone.utc)
    record = ProjectConfig(
        id=str(config.get("project_id") or ""),
        name=f"{name} - {board_name}",
        provider=provider,
        provider_config=config,
        created_at=now,
        last_used=now,
        tags=["auto-created", provider],
        task_type_registrations=dict(task_type_registrations or {}),
    )
    try:
        project_id: str = await state.project_registry.add_project(record)
        logger.info(f"Registered new project in registry: {project_id}")
        await state.project_manager.switch_project(project_id)
    except Exception:
        # Half done is not done (Codex P2 on #1224): a project that is known
        # and not active would be left behind each time it is tried again.
        await _forget(state, record.id)
        raise
    await serve_active_board(state, otherwise=board)
    # The new project's subtasks have not been read into memory yet.
    state._subtasks_migrated = False
    return project_id


async def open_new_project(
    state: Any, project_name: str, result: Dict[str, Any], log: CreationLog
) -> None:
    """
    Open the project that was just made, and read its cards into memory.

    A project that cannot be opened stays made: whoever wants it can open it
    with ``select_project``.

    Parameters
    ----------
    state : Any
        Marcus server state.
    project_name : str
        The project, for the server's own log.
    result : Dict[str, Any]
        The reply to be given, with ``success`` and ``project_id`` when there
        is a project to open.
    log : CreationLog
        The event log's account of this project.
    """
    from src.marcus_mcp.tools.project_management import select_project

    project_id = result.get("project_id")
    if not result.get("success") or not project_id:
        logger.warning(
            f"⚠️  AUTO-SELECT SKIPPED for project '{project_name}': "
            f"has_success={result.get('success')}, "
            f"has_project_id={'project_id' in result}"
        )
        log.nothing_to_open(result)
        return
    log.opening(project_id)
    selected = await select_project(state, {"project_id": project_id})
    if selected.get("success"):
        logger.info(
            f"✅ AUTO-SELECT SUCCEEDED for project '{project_name}' (ID: {project_id})"
        )
        log.opened(project_id)
    else:
        logger.warning(
            f"⚠️  AUTO-SELECT FAILED for project '{project_name}' "
            f"(ID: {project_id}): {selected.get('error')}"
        )
        log.not_opened(project_id, selected.get("error"))
