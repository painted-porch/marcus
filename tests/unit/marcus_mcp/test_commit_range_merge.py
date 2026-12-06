"""
Unit tests for per-card commit-range merging (issue #730).

Background
----------
Marcus decides *whether* an agent's work is accepted. Until this change
it did not control *which commits* reach ``main``:
``_merge_agent_branch_to_main`` merged the agent's whole branch.

That is harmless while one throwaway agent works one card, because the
branch holds exactly that card's commits. Under ADR-0012 D1 the worktree
and branch are scoped to the **session**, so one branch spans many cards.
A card whose completion was refused (by the D11 epoch fence, say) leaves
its commits on the branch, and the next accepted completion merges them
into ``main`` anyway. Nobody decided that.

The fix merges only ``baseline..HEAD`` for the card, where the baseline is
the session branch tip captured when the card was claimed. The same
baseline rescues the commit-verification gate, which otherwise passes
every later card in a session once any earlier commit is left unmerged.

These tests drive real git repositories in ``tmp_path`` rather than
mocking ``subprocess``. The defect is about git semantics (ranges,
merge commits, conflict rollback), so asserting against mocked git calls
would assert the mock, not the behaviour. No network or service is
involved. Precedent: ``test_merge_conflict_recovery.py``.

The tests in this module that start real processes live in
``tests/integration/local_processes/marcus_mcp/test_commit_range_merge.py``
(#1020).
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import pytest

from src.core.models import Priority, TaskAssignment
from src.marcus_mcp.tools.task import (
    _baseline_commit_for_task,
)

pytestmark = pytest.mark.unit


def _assignment(task_id: str, agent_id: str) -> TaskAssignment:
    """Build a minimal TaskAssignment.

    Parameters
    ----------
    task_id : str
        Task id for the assignment.
    agent_id : str
        Agent holding the assignment.

    Returns
    -------
    TaskAssignment
        Assignment with no baseline captured yet.
    """
    return TaskAssignment(
        task_id=task_id,
        task_name="Card",
        description="d",
        instructions="i",
        estimated_hours=1.0,
        priority=Priority.MEDIUM,
        dependencies=[],
        assigned_to=agent_id,
        assigned_at=datetime.now(timezone.utc),
        due_date=None,
    )


class TestBaselineLookup:
    """The baseline must survive a Marcus restart."""

    @pytest.mark.asyncio
    async def test_reads_the_in_memory_assignment_first(self) -> None:
        """The live assignment is authoritative while it exists."""
        # Arrange
        assignment = _assignment("card-c", "session_1")
        assignment.baseline_commit = "abc1234"
        state = Mock()
        state.agent_tasks = {"session_1": assignment}
        state.assignment_persistence = Mock()
        state.assignment_persistence.get_assignment = AsyncMock(return_value=None)

        # Act
        baseline = await _baseline_commit_for_task(state, "session_1", "card-c")

        # Assert
        assert baseline == "abc1234"

    @pytest.mark.asyncio
    async def test_falls_back_to_the_persisted_record(self) -> None:
        """After a restart the baseline comes off disk."""
        # Arrange
        state = Mock()
        state.agent_tasks = {}
        state.assignment_persistence = Mock()
        state.assignment_persistence.get_assignment = AsyncMock(
            return_value={
                "task_id": "card-c",
                "task_data": {"baseline_commit": "def5678"},
            }
        )

        # Act
        baseline = await _baseline_commit_for_task(state, "session_1", "card-c")

        # Assert
        assert baseline == "def5678"

    @pytest.mark.asyncio
    async def test_a_different_task_is_not_trusted(self) -> None:
        """A record for another card must not supply this card's baseline."""
        # Arrange
        state = Mock()
        state.agent_tasks = {}
        state.assignment_persistence = Mock()
        state.assignment_persistence.get_assignment = AsyncMock(
            return_value={
                "task_id": "card-b",
                "task_data": {"baseline_commit": "def5678"},
            }
        )

        # Act
        baseline = await _baseline_commit_for_task(state, "session_1", "card-c")

        # Assert
        assert baseline is None

    @pytest.mark.asyncio
    async def test_missing_everything_returns_none(self) -> None:
        """No assignment anywhere degrades to the whole-branch merge."""
        state = Mock(spec=[])
        assert await _baseline_commit_for_task(state, "session_1", "card-c") is None


class TestBaselineSurvivesTheAssignmentRelease:
    """The retry after a conflict must not widen the merge (Codex P1, #790)."""

    @pytest.mark.asyncio
    async def test_the_store_keeps_one_baseline_per_holder(
        self, tmp_path: Path
    ) -> None:
        """Two agents that held the same task each keep their own start point.

        A recovery gives the task to a second agent, whose branch starts
        somewhere else entirely.
        """
        from src.core.assignment_persistence import AssignmentPersistence

        persistence = AssignmentPersistence(storage_dir=tmp_path / "assignments")
        await persistence.record_task_baseline("card-c", "session_1", "a" * 40)
        await persistence.record_task_baseline("card-c", "session_2", "b" * 40)

        assert await persistence.get_task_baseline("card-c", "session_1") == "a" * 40
        assert await persistence.get_task_baseline("card-c", "session_2") == "b" * 40
        assert await persistence.get_task_baseline("card-c", "session_3") is None
        assert await persistence.get_task_baseline("card-x", "session_1") is None

    @pytest.mark.asyncio
    async def test_a_write_does_not_truncate_marks_it_never_read(
        self, tmp_path: Path
    ) -> None:
        """A fresh process writing one baseline must keep the others.

        The epoch store lost every other task's mark this way; the baseline
        store reads before it writes for the same reason.
        """
        from src.core.assignment_persistence import AssignmentPersistence

        first = AssignmentPersistence(storage_dir=tmp_path / "assignments")
        await first.record_task_baseline("card-a", "session_1", "a" * 40)
        await first.record_task_baseline("card-b", "session_1", "b" * 40)

        # A second instance, as a restart would have: nothing read yet.
        second = AssignmentPersistence(storage_dir=tmp_path / "assignments")
        await second.record_task_baseline("card-c", "session_1", "c" * 40)

        third = AssignmentPersistence(storage_dir=tmp_path / "assignments")
        assert await third.get_task_baseline("card-a", "session_1") == "a" * 40
        assert await third.get_task_baseline("card-b", "session_1") == "b" * 40
        assert await third.get_task_baseline("card-c", "session_1") == "c" * 40
