"""
Unit tests: a refresh replaces what the server holds with what the board says.
"""

from datetime import datetime, timezone
from unittest.mock import AsyncMock, Mock

import pytest

from src.core.models import Priority, Task, TaskStatus
from src.marcus_mcp.server import MarcusServer

pytestmark = pytest.mark.unit


def _card(task_id: str, status: TaskStatus = TaskStatus.TODO) -> Task:
    """Build a card."""
    now = datetime.now(timezone.utc)
    return Task(
        id=task_id,
        name=f"Card {task_id}",
        description="",
        status=status,
        priority=Priority.MEDIUM,
        assigned_to=None,
        created_at=now,
        updated_at=now,
        due_date=None,
        estimated_hours=1.0,
    )


class TestRefreshProjectState:
    """``refresh_project_state`` (``src/marcus_mcp/server.py``)."""

    @pytest.mark.asyncio
    async def test_the_board_replaces_the_servers_copy(self) -> None:
        """A changed status is taken over, and a card that is gone is dropped."""
        server = MarcusServer()
        server.log_event = Mock()
        server.kanban_client = Mock()
        on_board = [_card("a", TaskStatus.IN_PROGRESS), _card("new")]
        server.kanban_client.get_all_tasks = AsyncMock(return_value=on_board)
        server.project_tasks = [_card("a"), _card("gone")]

        await server.refresh_project_state()

        assert server.project_tasks == on_board
        assert server.project_tasks is not on_board
