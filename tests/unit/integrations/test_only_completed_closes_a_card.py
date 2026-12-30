"""
Unit tests: on every board, a card is closed by its status and never by a number.

Issue #1210. An agent reported a card as in progress at 100 percent, and the
board closed it: without its evidence, which came six seconds later and was
refused, and with the card behind it handed out.
"""

from typing import Any, List
from unittest.mock import AsyncMock, Mock

import pytest

from src.integrations.providers import (
    GitHubKanban,
    LinearKanban,
    Planka,
    PlankaKanban,
    SQLiteKanban,
)

pytestmark = pytest.mark.unit

BOARDS = [GitHubKanban, LinearKanban, Planka, PlankaKanban, SQLiteKanban]


async def _closed(board: Any, **report: Any) -> bool:
    """Report on a card and say whether the board moved it to done."""
    # GitHub's class lacks four methods of the interface (issue #1212), so it
    # is completed here to be made at all.
    missing = {name: AsyncMock() for name in board.__abstractmethods__}
    provider = object.__new__(type("Complete", (board,), missing))
    provider.connected = True
    provider.mcp_caller = AsyncMock(return_value={"success": True})
    provider.client = Mock(add_comment=AsyncMock(), complete_task=AsyncMock())
    provider.add_comment = AsyncMock(return_value=True)
    provider._update_checklist_progress = AsyncMock()
    provider.move_task_to_column = AsyncMock(return_value=True)

    await provider.update_task_progress("c1", {"message": "m", **report})

    moves: List[str] = [
        str(call.args[1]).lower() for call in provider.move_task_to_column.mock_calls
    ]
    return "done" in moves or provider.client.complete_task.await_count > 0


@pytest.mark.asyncio
@pytest.mark.parametrize("board", BOARDS)
@pytest.mark.parametrize("status", ["in_progress", "blocked", "done", ""])
async def test_a_hundred_percent_closes_nothing(board: Any, status: str) -> None:
    """The agent is not finished, cannot finish, or used a word of its own.

    The kernel looks for evidence only at ``completed`` (Codex P2 on #1213).
    """
    assert await _closed(board, status=status, progress=100) is False


@pytest.mark.asyncio
@pytest.mark.parametrize("board", BOARDS)
@pytest.mark.parametrize("progress", [0, 100])
async def test_completed_closes_whatever_the_number_says(
    board: Any, progress: int
) -> None:
    """``progress`` is optional and 0 when an agent leaves it out."""
    assert await _closed(board, status="completed", progress=progress) is True
