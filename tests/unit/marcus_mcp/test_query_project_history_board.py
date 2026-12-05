"""
Unit tests for ``query_project_history`` reading the project's own board (#1024).

The tool hands the history aggregator two readers built from the server:
the project's cards, from that project's own kanban client (active or not),
and the agents registered to the project, from the server's roster. These
tests drive the tool function with a server stand-in and check that the
``summary``, ``tasks`` and ``agent_history`` answers come from them.
"""

from datetime import datetime, timezone
from pathlib import Path
from typing import Any, List
from unittest.mock import AsyncMock, Mock, patch

import pytest

from src.core.models import Priority, Task, TaskStatus
from src.marcus_mcp.tools.history import query_project_history

pytestmark = pytest.mark.unit

NOW = datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc)
PROJECT = "proj-1"


def _card(task_id: str, status: TaskStatus, assigned_to: Any = None) -> Task:
    return Task(
        id=task_id,
        name=task_id,
        description="",
        status=status,
        priority=Priority.MEDIUM,
        assigned_to=assigned_to,
        created_at=NOW,
        updated_at=NOW,
        due_date=None,
        estimated_hours=0.0,
        project_id=PROJECT,
    )


def _state(cards: List[Task]) -> Mock:
    client = Mock()
    client.get_all_tasks = AsyncMock(return_value=cards)
    state = Mock()
    state.project_manager.get_kanban_client_for_project = AsyncMock(
        side_effect=lambda pid: client if pid == PROJECT else None
    )
    state.agent_project_map = {"finder": PROJECT, "elsewhere": "proj-2"}
    return state


@pytest.fixture
def isolated_history(tmp_path: Path) -> Any:
    """Point the history store and logs at an empty directory."""
    from src.analysis import aggregator as module

    real = module.ProjectHistoryAggregator

    def build(*args: Any, **kwargs: Any) -> Any:
        return real(tmp_path, *args[1:], **kwargs)

    with patch("src.marcus_mcp.tools.history.ProjectHistoryAggregator", build):
        yield


CARDS = [
    _card("about", TaskStatus.DONE),
    _card("find", TaskStatus.DONE, "finder"),
    _card("later", TaskStatus.TODO),
]


class TestHistoryReadsTheBoard:
    """The three answers come from the project's board and roster."""

    @pytest.mark.asyncio
    async def test_summary_counts_the_cards(self, isolated_history: Any) -> None:
        """Three cards, two done."""
        reply = await query_project_history(PROJECT, "summary", _state(CARDS))

        assert (reply["data"]["total_tasks"], reply["data"]["completed_tasks"]) == (
            3,
            2,
        )

    @pytest.mark.asyncio
    async def test_tasks_by_status_lists_the_done_cards(
        self, isolated_history: Any
    ) -> None:
        """``status: "done"`` finds the done cards."""
        reply = await query_project_history(
            PROJECT, "tasks", _state(CARDS), status="done"
        )

        assert sorted(t["task_id"] for t in reply["data"]) == ["about", "find"]

    @pytest.mark.asyncio
    async def test_agent_history_finds_a_registered_agent(
        self, isolated_history: Any
    ) -> None:
        """An agent registered to the project is found, with its done card."""
        reply = await query_project_history(
            PROJECT, "agent_history", _state(CARDS), agent_id="finder"
        )

        assert (reply["success"], reply["data"]["tasks_completed"]) == (True, 1)

    @pytest.mark.asyncio
    async def test_an_agent_of_another_project_is_not_found(
        self, isolated_history: Any
    ) -> None:
        """The roster is read per project."""
        reply = await query_project_history(
            PROJECT, "agent_history", _state(CARDS), agent_id="elsewhere"
        )

        assert reply["success"] is False
