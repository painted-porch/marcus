"""
Unit tests for finding the card a completion is about (issue #557).

``report_task_progress`` looks the card up by id. It used to look only at the
board, which holds parent tasks only. Subtasks (``is_subtask=True``) live in
``state.project_tasks``, so a subtask's completion was about no card at all and
every step that needs the card was skipped.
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
    labels: list[str] | None = None,
    is_subtask: bool = False,
    parent_task_id: str | None = None,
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
        labels=labels or [],
        is_subtask=is_subtask,
        parent_task_id=parent_task_id,
    )


class TestResolveCompletedTask:
    """``_resolve_completed_task`` must find board tasks AND subtasks."""

    def test_resolves_parent_task_from_board(self) -> None:
        """A parent task id resolves from the kanban board list."""
        board = [_task("parent-1"), _task("parent-2")]
        result = _resolve_completed_task("parent-2", board, project_tasks=[])
        assert result is not None
        assert result.id == "parent-2"

    def test_resolves_subtask_from_project_tasks_on_board_miss(self) -> None:
        """
        REGRESSION #557: a subtask id is absent from the board but present
        in project_tasks — it must still resolve, not return None.
        """
        board = [_task("parent-1")]
        subtask = _task("parent-1_sub_3", is_subtask=True, parent_task_id="parent-1")
        project_tasks = [_task("parent-1"), subtask]

        result = _resolve_completed_task("parent-1_sub_3", board, project_tasks)

        assert result is not None
        assert result.id == "parent-1_sub_3"
        assert result.is_subtask is True

    def test_board_takes_precedence_over_project_tasks(self) -> None:
        """A board hit is used even when project_tasks also has the id."""
        board = [_task("t-1", name="fresh")]
        project_tasks = [_task("t-1", name="stale")]
        result = _resolve_completed_task("t-1", board, project_tasks)
        assert result is not None and result.name == "fresh"

    def test_returns_none_when_id_matches_neither_store(self) -> None:
        """An unknown id resolves to None (no crash)."""
        assert _resolve_completed_task("ghost", [_task("a")], [_task("b")]) is None
