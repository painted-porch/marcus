"""
Unit tests for finding the card a completion is about (issue #557).

``report_task_progress`` looks the card up by id on the board, and falls back
to the server's own copy.
"""

from datetime import datetime, timezone

import pytest

from src.core.models import Priority, Task, TaskStatus
from src.marcus_mcp.tools.task import _resolve_completed_task

pytestmark = pytest.mark.unit


def _task(
    task_id: str,
    *,
    name: str = "Task",
) -> Task:
    """Build a minimal Task for resolution tests."""
    now = datetime.now(timezone.utc)
    return Task(
        id=task_id,
        name=name,
        description="",
        status=TaskStatus.TODO,
        priority=Priority.MEDIUM,
        assigned_to=None,
        created_at=now,
        updated_at=now,
        due_date=None,
        estimated_hours=1.0,
    )


class TestResolveCompletedTask:
    """``_resolve_completed_task`` reads the board first, then the server's copy."""

    def test_resolves_a_card_from_the_board(self) -> None:
        """The board is asked first."""
        board = [_task("card-1"), _task("card-2")]
        result = _resolve_completed_task("card-2", board, project_tasks=[])
        assert result is not None
        assert result.id == "card-2"

    def test_falls_back_to_the_servers_copy(self) -> None:
        """A card the board did not return is still found."""
        result = _resolve_completed_task("t-2", [_task("t-1")], [_task("t-2")])

        assert result is not None and result.id == "t-2"

    def test_board_takes_precedence_over_project_tasks(self) -> None:
        """A board hit is used even when project_tasks also has the id."""
        board = [_task("t-1", name="fresh")]
        project_tasks = [_task("t-1", name="stale")]
        result = _resolve_completed_task("t-1", board, project_tasks)
        assert result is not None and result.name == "fresh"

    def test_returns_none_when_id_matches_neither_store(self) -> None:
        """An unknown id resolves to None (no crash)."""
        assert _resolve_completed_task("ghost", [_task("a")], [_task("b")]) is None
