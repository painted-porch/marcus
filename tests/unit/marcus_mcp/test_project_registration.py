"""
Unit tests for ``src.marcus_mcp.project_registration`` (issue #985).

What a new project's record holds, and that it is the active project after.
"""

import ast
from pathlib import Path
from types import SimpleNamespace
from typing import Any, List
from unittest.mock import AsyncMock, Mock, patch

import pytest

from src.core.error_framework import KanbanIntegrationError
from src.core.persistence import FilePersistence, Persistence
from src.core.project_context_manager import ProjectContextManager
from src.core.project_registry import ProjectRegistry
from src.marcus_mcp.project_board import serve_active_board
from src.marcus_mcp.project_registration import register_new_project
from src.marcus_mcp.tools import nlp

pytestmark = pytest.mark.unit


@pytest.fixture
def done() -> List[str]:
    """What the server was asked to do, in order."""
    return []


@pytest.fixture
def state(done: List[str]) -> SimpleNamespace:
    """A server that keeps what it is given."""

    async def add(config: Any) -> str:
        done.append("registered")
        state.kept = config
        return str(config.id) or "made up"

    async def switch(project_id: str) -> bool:
        done.append(f"switched to {project_id}")
        return True

    state = SimpleNamespace(
        project_registry=SimpleNamespace(add_project=add),
        project_manager=SimpleNamespace(
            switch_project=switch,
            get_kanban_client=AsyncMock(return_value="the project's own client"),
        ),
        kanban_client="the board it was made on",
        _subtasks_migrated=True,
    )
    return state


def _board(**attributes: Any) -> Any:
    """A board that has just these."""
    return SimpleNamespace(**attributes)


@pytest.fixture
def config(tmp_path: Path) -> Any:
    """Settings with a board file of their own."""
    settings = Mock()
    settings.kanban.sqlite_db_path = str(tmp_path / "kanban.db")
    settings.kanban.sqlite_attachments_dir = str(tmp_path / "files")
    with patch("src.config.marcus_config.get_config", return_value=settings):
        yield settings


async def test_a_sqlite_project_can_be_opened_again_from_its_record(
    state: Any, config: Any, tmp_path: Path
) -> None:
    """The file, the project in it and the folder of its work."""
    board = _board(project_id="p-1", board_id="b-1", _project_root="/work")
    types = {"find": {"evidence_schema": {"required": ["url"]}}}

    project_id = await register_new_project(
        state,
        board,
        provider="sqlite",
        project_name="Tool",
        task_type_registrations=types,
    )

    kept = state.kept
    assert (project_id, kept.id, kept.name, kept.provider) == (
        "p-1",
        "p-1",
        "Tool - Main Board",
        "sqlite",
    )
    assert kept.provider_config == {
        "db_path": str(tmp_path / "kanban.db"),
        "attachments_dir": str(tmp_path / "files"),
        "project_name": "Tool",
        "project_id": "p-1",
        "board_id": "b-1",
        "project_root": "/work",
    }
    assert (kept.task_type_registrations, kept.tags) == (
        types,
        ["auto-created", "sqlite"],
    )


async def test_it_becomes_the_active_project_and_its_board_is_served(
    state: Any, config: Any, done: List[str]
) -> None:
    """In that order: only a registered project can be switched to."""
    await register_new_project(
        state, _board(project_id="p-1"), provider="sqlite", project_name="Tool"
    )

    assert (done, state.kanban_client, state._subtasks_migrated) == (
        ["registered", "switched to p-1"],
        "the project's own client",
        False,
    )


async def test_a_board_may_have_names_of_its_own(state: Any) -> None:
    """Planka gives a project the name it has there."""
    await register_new_project(
        state,
        _board(project_id=7, board_id=8),
        provider="planka",
        project_name="Tool",
        board_names={"project_name": "Tool (2)", "board_name": "Work"},
    )

    assert (state.kept.name, state.kept.provider_config) == (
        "Tool (2) - Work",
        {
            "project_id": "7",
            "project_name": "Tool (2)",
            "board_id": "8",
            "board_name": "Work",
        },
    )


async def test_a_board_that_does_not_say_which_it_is_is_refused(
    state: Any, done: List[str]
) -> None:
    """Nothing could open it again. It was passed over with a warning."""
    with pytest.raises(KanbanIntegrationError):
        await register_new_project(
            state, _board(project_id="7"), provider="planka", project_name="Tool"
        )

    assert done == []


def test_the_planner_neither_registers_nor_switches() -> None:
    """Issue #985: both are the kernel's."""
    called = {
        node.func.attr
        for node in ast.walk(ast.parse(Path(nlp.__file__).read_text()))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
    }

    assert called & {"add_project", "switch_project", "set_active_project"} == set()


class TestTheActiveProjectCannotBeSaved:
    """Codex P2s on #1224: registered, and then the next write fails.

    The registry and the project manager are the real ones, on files of their
    own; only the writing of which project is active is made to fail.
    """

    @pytest.fixture
    async def server(self, tmp_path: Path, config: Any) -> Any:
        """A server whose active project is ``older``."""
        registry = ProjectRegistry(Persistence(FilePersistence(tmp_path / "state")))
        manager = ProjectContextManager(registry)
        clients = {"older": Mock(name="older"), "newer": Mock(name="newer")}

        async def context(project: Any) -> Any:
            manager.contexts.setdefault(
                project.id, Mock(kanban_client=clients[project.id])
            )
            return manager.contexts[project.id]

        manager._get_or_create_context = context  # type: ignore[method-assign]
        manager._save_project_state = AsyncMock()  # type: ignore[method-assign]
        server = SimpleNamespace(
            project_registry=registry, project_manager=manager, kanban_client=None
        )
        await register_new_project(
            server, _board(project_id="older"), provider="sqlite", project_name="Older"
        )
        server.clients = clients
        return server

    @staticmethod
    def _fail_on_the_active_project(server: Any) -> Any:
        """Let every write through but that of the active project's id."""
        persistence = server.project_registry.persistence
        store = persistence.store

        async def full(collection: str, key: str, data: Any) -> None:
            if key == ProjectRegistry.ACTIVE_PROJECT_KEY:
                raise OSError("the disk is full")
            await store(collection, key, data)

        return patch.object(persistence, "store", side_effect=full)

    async def test_the_one_before_stays_active_and_the_new_one_is_unknown(
        self, server: Any
    ) -> None:
        """In memory, and for a server that starts from the same files."""
        with self._fail_on_the_active_project(server), pytest.raises(OSError):
            await register_new_project(
                server,
                _board(project_id="newer"),
                provider="sqlite",
                project_name="Newer",
            )
        await serve_active_board(server, otherwise=None)

        restarted = ProjectRegistry(server.project_registry.persistence)
        await restarted.initialize()
        seen = []
        for registry in (server.project_registry, restarted):
            active = await registry.get_active_project()
            seen.append(
                (active and active.id, [p.id for p in await registry.list_projects()])
            )
        assert (
            seen,
            server.project_manager.active_project_id,
            server.kanban_client is server.clients["older"],
        ) == ([("older", ["older"])] * 2, "older", True)

    async def test_an_undo_that_fails_does_not_hide_the_reason(
        self, server: Any
    ) -> None:
        """The caller is told about the first fault, not about the second."""
        server.project_registry.delete_project = AsyncMock(side_effect=ValueError("x"))

        with (
            self._fail_on_the_active_project(server),
            pytest.raises(OSError, match="disk is full"),
        ):
            await register_new_project(
                server,
                _board(project_id="newer"),
                provider="sqlite",
                project_name="Newer",
            )
