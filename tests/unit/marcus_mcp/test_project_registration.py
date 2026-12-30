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
