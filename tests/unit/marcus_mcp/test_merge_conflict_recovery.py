"""Unit tests for merge-conflict recovery (#651 follow-up, Option A).

Background
----------
PR #653 marked tasks BLOCKED on merge failure (closed the
kanban/filesystem divergence) but didn't recover them.  verify-snake-8
(test71, 2026-05-25) hit a single content conflict that left task
``f76f890d`` BLOCKED; the runner then spawned 49 ephemeral agents
chasing the unclaimed downstream task before the 20-minute stall
watchdog gave up.  Roughly $25-50 of wasted spawn cost from one
recoverable conflict.

Recovery no longer rebases (#796, PR #799). A sweep retries the same
per-task landing the completion path uses: it succeeds when the agent's
branch has moved on since the failure, and an unresolved conflict fails
again, leaving the task BLOCKED.

The tests in this module that start real processes live in ``tests/integrati
on/local_processes/marcus_mcp/test_merge_conflict_recovery.py`` (#1020).
"""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import MagicMock

import pytest

from src.core.models import Priority, Task, TaskStatus

pytestmark = pytest.mark.unit


class TestAttemptMergeRecoveryDefensive:
    """No-op gracefully when inputs are missing or malformed."""

    @pytest.mark.asyncio
    async def test_no_merge_conflict_in_source_context_returns_none(
        self,
    ) -> None:
        """Task without merge_conflict source_context is a no-op.

        Defensive: the helper might be called speculatively on any
        BLOCKED task; only those marked by ``_apply_merge_failure_to_
        update_data`` should be attempted.
        """
        from src.marcus_mcp.tools.task import _attempt_merge_recovery

        now = datetime.now(timezone.utc)
        task = Task(
            id="task_X",
            name="X",
            description="...",
            status=TaskStatus.BLOCKED,
            priority=Priority.HIGH,
            assigned_to=None,
            created_at=now,
            updated_at=now,
            due_date=None,
            estimated_hours=1.0,
            source_context=None,  # No merge_conflict record
        )
        state = MagicMock()
        state.kanban_client = MagicMock()

        result = await _attempt_merge_recovery(task=task, state=state)

        assert result is None
        state.kanban_client.update_task.assert_not_called()
