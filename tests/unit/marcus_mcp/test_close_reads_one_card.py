"""
Unit tests for the board reads a close makes (issue #1085).

A close read the whole board from storage three times, to find the one card
being closed each time: once for the completion fence, once for the
validation gate and once when a completion is accepted. On a 241-card board
that rebuilt 728 cards to change one. Each of those now asks the board for
that card by its id.
"""

from datetime import datetime, timezone
from typing import Any, Dict, Optional
from unittest.mock import AsyncMock, Mock, patch

import pytest

from src.core.models import Priority, Task, TaskAssignment, TaskStatus
from src.marcus_mcp.tools.task import _board_card, report_task_progress

pytestmark = pytest.mark.unit


def _card(task_id: str = "card-1", project_id: Optional[str] = None) -> Task:
    """Build a card an agent is working on."""
    now = datetime.now(timezone.utc)
    return Task(
        id=task_id,
        name="Load 1",
        description="",
        status=TaskStatus.IN_PROGRESS,
        priority=Priority.MEDIUM,
        assigned_to="agent-1",
        created_at=now,
        updated_at=now,
        due_date=None,
        estimated_hours=1.0,
        labels=[],
        dependencies=[],
        project_id=project_id,
    )


def _board(
    card: Optional[Task],
    project_id: Optional[str] = None,
    registry_project_id: Optional[str] = None,
) -> Mock:
    """Build a board that can be asked for one card, and counts full reads."""
    board = Mock()
    board.project_id = project_id
    board.registry_project_id = registry_project_id
    board.get_task_by_id = AsyncMock(return_value=card)
    board.get_all_tasks = AsyncMock(return_value=[card] if card else [])
    board.update_task = AsyncMock()
    board.update_task_progress = AsyncMock()
    board._load_workspace_state = Mock(return_value={"project_root": "/project/root"})
    return board


class TestBoardCard:
    """Reading one card from the board's own record."""

    @pytest.mark.asyncio
    async def test_returns_the_card_the_board_holds(self) -> None:
        """The card comes from a by-id read."""
        card = _card()
        state = Mock(kanban_client=_board(card))

        assert await _board_card(state, "card-1") is card

    @pytest.mark.asyncio
    async def test_makes_no_full_board_read(self) -> None:
        """One card is asked for, not every card."""
        state = Mock(kanban_client=_board(_card()))

        await _board_card(state, "card-1")

        state.kanban_client.get_all_tasks.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_card_of_another_project_is_not_returned(self) -> None:
        """A board scoped to one project shows only that project's cards.

        The full read it replaces was filtered by the board's project.
        """
        state = Mock(kanban_client=_board(_card(project_id="p2"), project_id="p1"))

        assert await _board_card(state, "card-1") is None

    @pytest.mark.asyncio
    async def test_card_of_the_boards_project_is_returned(self) -> None:
        """The scoped board's own card is found."""
        card = _card(project_id="p1")
        state = Mock(kanban_client=_board(card, project_id="p1"))

        assert await _board_card(state, "card-1") is card

    @pytest.mark.asyncio
    async def test_card_stamped_with_the_registry_id_is_returned(self) -> None:
        """A Planka or Linear board's own id is not the id its cards carry.

        Such a board's ``project_id`` is the provider's id, and its cards are
        stamped with the registry's id (``registry_project_id``). Comparing a
        card with the provider's id would discard every card on the board
        (Codex P1 on PR #1089).
        """
        card = _card(project_id="registry-7")
        board = _board(card, project_id="planka-1555", registry_project_id="registry-7")
        state = Mock(kanban_client=board)

        assert await _board_card(state, "card-1") is card

    @pytest.mark.asyncio
    async def test_card_of_another_registry_project_is_not_returned(self) -> None:
        """The registry id is what scopes such a board."""
        card = _card(project_id="registry-8")
        board = _board(card, project_id="planka-1555", registry_project_id="registry-7")
        state = Mock(kanban_client=board)

        assert await _board_card(state, "card-1") is None

    @pytest.mark.asyncio
    async def test_board_failure_is_tolerated_when_asked(self) -> None:
        """The fence names the card when it can; a failed read is not a failed close."""
        board = _board(_card())
        board.get_task_by_id = AsyncMock(side_effect=RuntimeError("board down"))
        state = Mock(kanban_client=board)

        assert await _board_card(state, "card-1", tolerate_failure=True) is None

    @pytest.mark.asyncio
    async def test_board_failure_is_raised_otherwise(self) -> None:
        """The validation gate must not guess at a card it could not read."""
        board = _board(_card())
        board.get_task_by_id = AsyncMock(side_effect=RuntimeError("board down"))
        state = Mock(kanban_client=board)

        with pytest.raises(RuntimeError, match="board down"):
            await _board_card(state, "card-1")

    @pytest.mark.asyncio
    async def test_no_board_gives_no_card(self) -> None:
        """A server with no board holds no card."""
        assert await _board_card(Mock(kanban_client=None), "card-1") is None


def _state(card: Task) -> Mock:
    """Build a server state in which ``agent-1`` holds ``card``."""
    state = Mock()
    state.initialize_kanban = AsyncMock()
    state.kanban_client = _board(card)
    state.agent_tasks = {
        "agent-1": TaskAssignment(
            task_id=card.id,
            task_name=card.name,
            description="",
            instructions="",
            estimated_hours=1.0,
            priority=Priority.MEDIUM,
            dependencies=[],
            assigned_to="agent-1",
            assigned_at=datetime.now(timezone.utc),
            due_date=None,
        )
    }
    state.agent_project_map = {}
    state.project_tasks = [card]
    state.lease_manager = None
    state.agent_status = {
        "agent-1": Mock(skills=[], current_tasks=[], completed_tasks_count=0)
    }
    state.assignment_persistence = Mock()
    state.assignment_persistence.remove_assignment = AsyncMock()
    state.memory = None
    state.provider = "sqlite"
    state.code_analyzer = None
    state.subtask_manager = None
    return state


class TestACloseReadsOneCard:
    """A whole close, with the git steps stubbed out."""

    @pytest.mark.asyncio
    async def test_successful_close_makes_no_full_board_read(self) -> None:
        """The close goes through, and the board is never read whole."""
        card = _card()
        state = _state(card)
        with (
            patch(
                "src.marcus_mcp.tools.task._verify_agent_has_commits", return_value=True
            ),
            patch(
                "src.marcus_mcp.tools.task._merge_agent_branch_to_main",
                new=AsyncMock(return_value=None),
            ),
        ):
            result: Dict[str, Any] = await report_task_progress(
                agent_id="agent-1",
                task_id=card.id,
                status="completed",
                progress=100,
                message="done",
                state=state,
            )

        assert (
            result.get("success"),
            state.kanban_client.get_all_tasks.await_count,
        ) == (True, 0)
