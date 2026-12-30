"""
Unit tests for which board the server serves (issue #984).

A project is made on a board of its own. The server takes it up before the
project exists, because the cards are written through it; when nothing comes
of the project, the active project's board is served again.
"""

import ast
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, Optional
from unittest.mock import AsyncMock, Mock, patch

import pytest

from src.marcus_mcp.project_board import (
    open_board_for_new_project,
    serve_active_board,
)
from src.marcus_mcp.tools import nlp

FACTORY = "src.integrations.kanban_factory.KanbanFactory.create"


@pytest.fixture
def served() -> Mock:
    """The active project's board."""
    return Mock(name="active board", provider="sqlite", project_id="active")


@pytest.fixture
def state(served: Mock) -> SimpleNamespace:
    """A server whose active project's board is ``served``."""
    return SimpleNamespace(
        kanban_client=served,
        project_manager=SimpleNamespace(
            get_kanban_client=AsyncMock(return_value=served)
        ),
    )


@pytest.mark.unit
class TestOpeningABoard:
    """``open_board_for_new_project``."""

    @pytest.mark.asyncio
    async def test_the_server_serves_a_board_of_its_own(
        self, state: Any, served: Mock
    ) -> None:
        """Never the active one with its project taken out (#856)."""
        new = Mock(connect=AsyncMock())
        with patch(FACTORY, return_value=new) as create:
            board = await open_board_for_new_project(state, "sqlite", "New")

        assert (board, state.kanban_client, create.call_args.args) == (
            new,
            new,
            ("sqlite",),
        )
        new.connect.assert_awaited_once()
        assert served.project_id == "active"

    @pytest.mark.asyncio
    @pytest.mark.parametrize("fails", ["to be made", "to connect"])
    async def test_a_board_that_does_not_open_is_never_served(
        self, state: Any, served: Mock, fails: str
    ) -> None:
        """It used to be put in place before it was connected."""
        new = Mock(connect=AsyncMock(side_effect=OSError("disk")))
        made: Dict[str, Any] = {"return_value": new}
        if fails == "to be made":
            made = {"side_effect": OSError("disk")}

        with patch(FACTORY, **made), pytest.raises(OSError):
            await open_board_for_new_project(state, "sqlite", "New")

        assert state.kanban_client is served


@pytest.mark.unit
class TestServingTheActiveBoard:
    """``serve_active_board``."""

    @pytest.mark.asyncio
    async def test_the_active_projects_board_is_served(
        self, state: Any, served: Mock
    ) -> None:
        """Whatever was served before."""
        state.kanban_client = Mock(name="left over")

        await serve_active_board(state, otherwise=Mock(name="not this one"))

        assert state.kanban_client is served

    @pytest.mark.asyncio
    @pytest.mark.parametrize("manager", ["none", "no active project", "an error"])
    async def test_without_an_active_project_it_is_the_one_named(
        self, state: Any, manager: str
    ) -> None:
        """A server may run on one plain board and know no projects."""
        plain = Mock(name="plain board")
        state.kanban_client = Mock(name="left over")
        state.project_manager.get_kanban_client.return_value = None
        if manager == "none":
            del state.project_manager
        if manager == "an error":
            state.project_manager.get_kanban_client.side_effect = OSError("disk")

        await serve_active_board(state, otherwise=plain)

        assert state.kanban_client is plain


async def _create(state: Any, root: Path, outcome: Any) -> Optional[Dict[str, Any]]:
    """Call ``create_project`` with a planner that ends in ``outcome``."""
    new = Mock(name="new board", provider="sqlite", connect=AsyncMock())
    planner = Mock()
    planner.return_value.create_project_from_description = AsyncMock(
        side_effect=outcome if isinstance(outcome, Exception) else None,
        return_value=outcome,
    )
    nlp._recent_create_project_calls.clear()
    try:
        with (
            patch(FACTORY, return_value=new),
            patch("src.integrations.nlp_tools.NaturalLanguageProjectCreator", planner),
        ):
            options = {"provider": "sqlite", "project_root": str(root)}
            return await nlp.create_project("a tool", "New", options, state)
    finally:
        nlp._recent_create_project_calls.clear()
        assert planner.call_args.kwargs["kanban_client"] is new


@pytest.mark.unit
class TestAProjectThatComesToNothing:
    """The server showed the cards of every project until something reset it."""

    @pytest.fixture
    def server(self, state: Any) -> Any:
        """The server with what ``create_project`` asks of it."""
        vars(state).update(
            ai_engine=Mock(), subtask_manager=None, log_event=Mock(), events=None
        )
        return state

    @pytest.mark.asyncio
    async def test_a_refusal_puts_the_active_board_back(
        self, server: Any, served: Mock, tmp_path: Path
    ) -> None:
        """The planner says that it made nothing."""
        nothing = {"success": False, "error": "no cards"}
        reply = await _create(server, tmp_path, nothing)

        assert (reply or {}).get("error") == "no cards"
        assert server.kanban_client is served

    @pytest.mark.asyncio
    async def test_a_planner_that_raises_does_too(
        self, server: Any, served: Mock, tmp_path: Path
    ) -> None:
        """The error still reaches the caller."""
        with pytest.raises(RuntimeError, match="broke"):
            await _create(server, tmp_path, RuntimeError("it broke"))

        assert server.kanban_client is served


@pytest.mark.unit
def test_the_planner_never_replaces_the_servers_board() -> None:
    """Issue #984: it is the kernel's to choose."""
    replaced = [
        node.lineno
        for node in ast.walk(ast.parse(Path(nlp.__file__).read_text()))
        if isinstance(node, (ast.Assign, ast.AnnAssign))
        for target in getattr(node, "targets", None) or [node.target]
        if isinstance(target, ast.Attribute) and target.attr == "kanban_client"
    ]

    assert replaced == []
