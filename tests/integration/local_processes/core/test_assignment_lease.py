"""
The tests from ``tests/unit/core/test_assignment_lease.py`` that start real
processes (``git``, ``bash``, a shell). A unit test may not start one, so
they live here, where the pull-request job ``Internal Integration Tests``
runs them (#1020).

Tests for the assignment lease system.
"""

import asyncio
from datetime import datetime, timezone
from unittest.mock import AsyncMock, Mock

import pytest

from src.core.assignment_lease import (
    AssignmentLeaseManager,
)

pytestmark = [pytest.mark.integration, pytest.mark.internal]


class TestMergeConflictExtension:
    """
    Lease grants a one-shot extension when the agent's worktree has
    unresolved git merge conflicts.

    Regression for dashboard-v73: agent_unicorn_2 was actively
    resolving merge conflicts when its lease silently expired. The
    work was discarded and recovery handed the task to a fresh agent
    that re-did everything (and the same merge conflicts) from
    scratch. The fix grants up to ``MAX_MERGE_CONFLICT_EXTENSIONS``
    extensions of ``MERGE_CONFLICT_EXTENSION_SECONDS`` each when the
    worktree's git porcelain status reports unmerged paths.

    Truth-grounded: the worktree git state IS the source of truth.
    No new agent API surface, no agent self-declaration, agent
    cannot lie or forget.
    """

    @pytest.fixture
    def mock_kanban_client(self, tmp_path):
        client = Mock()
        client.update_task_status = AsyncMock()
        client.update_task = AsyncMock()
        # Workspace state points at a fake project_root so the
        # worktree convention (../worktrees/<agent_id>) lands inside
        # tmp_path. Tests that need the worktree to "exist" populate
        # it manually via Path.mkdir.
        impl_dir = tmp_path / "implementation"
        impl_dir.mkdir()
        client._load_workspace_state = Mock(
            return_value={"project_root": str(impl_dir)}
        )
        return client

    @pytest.fixture
    def mock_persistence(self):
        persistence = Mock()
        persistence.save_assignment = AsyncMock()
        persistence.update_assignment_fields = AsyncMock()
        persistence.remove_assignment = AsyncMock()
        persistence.load_assignments = AsyncMock(return_value={})
        persistence.record_task_epoch = AsyncMock()
        persistence.load_task_epochs = AsyncMock(return_value={})
        # Default to returning an assignment dict so _persist_lease's
        # "if assignment:" branch fires when extensions are granted.
        # Tests that need a different shape override this directly.
        persistence.get_assignment = AsyncMock(
            return_value={
                "task_id": "task-build",
                "assigned_at": datetime.now(timezone.utc).isoformat(),
            }
        )
        return persistence

    @pytest.fixture
    def lease_manager(self, mock_kanban_client, mock_persistence):
        return AssignmentLeaseManager(
            mock_kanban_client,
            mock_persistence,
            default_lease_hours=4.0,
            grace_period_minutes=0.001,  # ~0s grace so tests don't wait
        )

    @pytest.mark.asyncio
    async def test_has_unresolved_conflicts_real_git_clean_worktree(
        self, lease_manager, tmp_path
    ):
        """Real git invocation on a clean worktree returns False."""
        worktree = tmp_path / "clean"
        worktree.mkdir()
        # Initialize a real git repo
        proc = await asyncio.create_subprocess_exec(
            "git",
            "init",
            "-q",
            "-b",
            "main",
            str(worktree),
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        await proc.communicate()

        result = await lease_manager._has_unresolved_conflicts(worktree)
        assert result is False

    @pytest.mark.asyncio
    async def test_has_unresolved_conflicts_real_git_with_conflict(
        self, lease_manager, tmp_path
    ):
        """
        Real git invocation on a worktree with an unmerged path returns True.

        Sets up a minimal git repo with an actual merge conflict by
        creating two divergent branches that touch the same line and
        then attempting (and failing) the merge. The resulting
        porcelain status has a UU line that the helper must detect.
        """
        worktree = tmp_path / "conflicted"
        worktree.mkdir()

        async def run(*args):
            proc = await asyncio.create_subprocess_exec(
                "git",
                "-C",
                str(worktree),
                *args,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            await proc.communicate()
            return proc.returncode

        await run("init", "-q", "-b", "main")
        await run("config", "user.email", "test@test")
        await run("config", "user.name", "Test")
        (worktree / "f.txt").write_text("base\n")
        await run("add", "f.txt")
        await run("commit", "-q", "-m", "base")
        await run("checkout", "-q", "-b", "branch-a")
        (worktree / "f.txt").write_text("a\n")
        await run("commit", "-aq", "-m", "a")
        await run("checkout", "-q", "main")
        (worktree / "f.txt").write_text("b\n")
        await run("commit", "-aq", "-m", "b")
        # This merge will fail with a conflict, leaving UU in status
        await run("merge", "branch-a", "--no-edit")

        result = await lease_manager._has_unresolved_conflicts(worktree)
        assert result is True

    @pytest.mark.asyncio
    async def test_has_unresolved_conflicts_returns_false_on_non_git_dir(
        self, lease_manager, tmp_path
    ):
        """Non-git directory → defensive False, no exception."""
        worktree = tmp_path / "not_git"
        worktree.mkdir()
        result = await lease_manager._has_unresolved_conflicts(worktree)
        assert result is False
