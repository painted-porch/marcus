"""
Unit tests for the ``list_project_history_files`` tool (issue #1028).

The tool lists every project that has stored history. It used to find the
projects, and each project's task ids, by reading every conversation log; it
now asks the history store, which knows them from the stamp on its own rows.
"""

from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any, List
from unittest.mock import AsyncMock, patch

import pytest

from src.marcus_mcp.tools.history import list_project_history_files

pytestmark = pytest.mark.unit


def _store(project_ids: List[str], decisions: List[Any], artifacts: List[Any]) -> Any:
    """Build a stand-in for the history store."""
    store = SimpleNamespace()
    store.list_project_ids = AsyncMock(return_value=project_ids)
    store.load_decisions = AsyncMock(return_value=decisions)
    store.load_artifacts = AsyncMock(return_value=artifacts)
    return store


class TestListProjectHistoryFiles:
    """Which projects the tool lists, and what it says about each."""

    @pytest.mark.asyncio
    async def test_lists_a_project_the_store_names(self) -> None:
        """A project with stamped rows is listed with its counts."""
        when = datetime(2026, 12, 11, 12, 0, tzinfo=timezone.utc)
        store = _store(
            ["proj_a"],
            [SimpleNamespace(timestamp=when)],
            [SimpleNamespace(timestamp=when)],
        )
        with patch(
            "src.core.project_history.ProjectHistoryPersistence", return_value=store
        ):
            result = await list_project_history_files(state=None)

        assert result["projects"] == [
            {
                "project_id": "proj_a",
                "project_name": "proj_a",
                "has_decisions": True,
                "has_artifacts": True,
                "decision_count": 1,
                "artifact_count": 1,
                "last_updated": when.isoformat(),
            }
        ]

    @pytest.mark.asyncio
    async def test_lists_nothing_when_no_row_is_stamped(self) -> None:
        """An empty store gives an empty, successful answer."""
        store = _store([], [], [])
        with patch(
            "src.core.project_history.ProjectHistoryPersistence", return_value=store
        ):
            result = await list_project_history_files(state=None)

        assert result == {"success": True, "projects": [], "count": 0}

    @pytest.mark.asyncio
    async def test_lists_a_project_that_has_only_project_level_opinions(self) -> None:
        """A project whose rows name no task is still listed.

        The old listing dropped any project for which the conversation logs
        named no task id, even when the store held rows for it.
        """
        when = datetime(2026, 12, 11, 12, 0, tzinfo=timezone.utc)
        store = _store(["proj_marks"], [SimpleNamespace(timestamp=when)], [])
        with patch(
            "src.core.project_history.ProjectHistoryPersistence", return_value=store
        ):
            result = await list_project_history_files(state=None)

        assert [p["project_id"] for p in result["projects"]] == ["proj_marks"]
