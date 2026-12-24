"""
Unit tests for the request_task_redo MCP tool (issue #627).

request_task_redo lets an integration-verification agent send a
completed (DONE) task back to the board for a fresh implementer to
redo, instead of rewriting a sibling agent's implementation in place
(Invariant #2) or abandoning the project. Marcus resets the task to
TODO, populates RecoveryInfo with the redo diagnostic, and the next
agent claims it through the normal request_next_task cycle
(Invariant #1).
"""

from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, Mock, patch

import pytest

from src.core.models import Priority, RecoveryInfo, Task, TaskStatus
from src.marcus_mcp.tools.task import request_task_redo

pytestmark = pytest.mark.unit


def _make_task(
    task_id: str = "task-impl-1",
    status: TaskStatus = TaskStatus.DONE,
    assigned_to: str = "agent_unicorn_1_3",
    recovery_info: RecoveryInfo | None = None,
) -> Task:
    """Create a minimal Task in the given status."""
    now = datetime(2026, 8, 4, 12, 0, 0, tzinfo=timezone.utc)
    return Task(
        id=task_id,
        name="Implement Task Management",
        description="Build the task management lane",
        status=status,
        priority=Priority.MEDIUM,
        assigned_to=assigned_to,
        created_at=now,
        updated_at=now,
        due_date=None,
        estimated_hours=4.0,
        recovery_info=recovery_info,
    )


def _make_state(task: Task, caller_id: str = "agent_integration") -> Mock:
    """Create a mock Marcus server state holding one task and an active caller."""
    state = Mock()
    state.project_tasks = [task]
    state.agent_tasks = {caller_id: Mock()}
    state.initialize_kanban = AsyncMock()
    state.kanban_client = Mock()
    state.kanban_client.update_task = AsyncMock()
    state.kanban_client.add_comment = AsyncMock()
    state.kanban_client._load_workspace_state = MagicMock(
        return_value={"project_root": "/srv/marcus/proj/repo"}
    )
    return state


class TestRequestTaskRedoHappyPath:
    """Happy path: a DONE task is sent back to the board with recovery info."""

    @pytest.mark.asyncio
    async def test_done_task_is_reset_to_todo_with_recovery_info(self) -> None:
        """A valid redo resets the task to TODO and populates RecoveryInfo."""
        task = _make_task()
        state = _make_state(task)

        with patch("src.marcus_mcp.tools.task.log_agent_event"):
            result = await request_task_redo(
                agent_id="agent_integration",
                task_id="task-impl-1",
                reason="API response missing required 'data.task' wrapper",
                state=state,
            )

        assert result["success"] is True
        assert result["task_id"] == "task-impl-1"
        assert task.status == TaskStatus.TODO
        assert task.assigned_to is None
        assert task.recovery_info is not None
        assert task.recovery_info.redo_reason == (
            "API response missing required 'data.task' wrapper"
        )
        assert task.recovery_info.requested_by == "agent_integration"
        assert task.recovery_info.recovered_from_agent == "agent_unicorn_1_3"
        assert task.recovery_info.redo_count == 1

    @pytest.mark.asyncio
    async def test_redo_boosts_priority_and_updates_board(self) -> None:
        """The redone task is boosted to URGENT and dual-written to kanban."""
        task = _make_task()
        state = _make_state(task)

        with patch("src.marcus_mcp.tools.task.log_agent_event"):
            await request_task_redo(
                agent_id="agent_integration",
                task_id="task-impl-1",
                reason="wrong shape",
                state=state,
            )

        assert task.priority == Priority.URGENT
        # Priority must be in the BOARD write too: request_next_task refreshes
        # project state from kanban, so an in-memory-only boost would be lost
        # (observed live in Tier-1 verification — reclaim showed 'medium').
        state.kanban_client.update_task.assert_awaited_once_with(
            "task-impl-1",
            {
                "status": TaskStatus.TODO,
                "assigned_to": None,
                "priority": Priority.URGENT,
            },
        )
        state.kanban_client.add_comment.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_redo_resolves_previous_worktree_and_branch(self) -> None:
        """RecoveryInfo points at the previous attempt's branch and worktree."""
        task = _make_task(assigned_to="agent_unicorn_1_3")
        state = _make_state(task)

        with patch("src.marcus_mcp.tools.task.log_agent_event"):
            await request_task_redo(
                agent_id="agent_integration",
                task_id="task-impl-1",
                reason="wrong shape",
                state=state,
            )

        info = task.recovery_info
        assert info is not None
        assert info.previous_agent_branch == "marcus/agent_unicorn_1_3"
        assert (
            info.previous_worktree_path
            == "/srv/marcus/proj/worktrees/agent_unicorn_1_3"
        )

    @pytest.mark.asyncio
    async def test_redo_does_not_tell_the_claimant_to_merge_the_branch(
        self,
    ) -> None:
        """The redo note does not say to merge the previous session's branch.

        A branch spans a session and can hold several cards, so merging it
        would bring in other cards' work (issue #730, ADR-0012 D1). The note
        must also not claim the previous attempt is on main: the kernel puts
        nothing there, and a rejected attempt never lands (issue #969).
        """
        task = _make_task(assigned_to="agent_unicorn_1_3")
        state = _make_state(task)

        with patch("src.marcus_mcp.tools.task.log_agent_event"):
            await request_task_redo(
                agent_id="agent_integration",
                task_id="task-impl-1",
                reason="wrong shape",
                state=state,
            )

        info = task.recovery_info
        assert info is not None
        assert "git merge marcus/agent_unicorn_1_3" not in info.instructions
        assert "already on main" not in info.instructions

    @pytest.mark.asyncio
    async def test_redo_names_the_attempt_the_board_holds(self) -> None:
        """A second redo points at the second attempt, not the cached first.

        A completion writes its evidence to the board and leaves the cached
        card alone until the next refresh (Codex P2 on #1160).
        """
        task = _make_task(assigned_to="agent_unicorn_1_3")
        task.source_context = {"evidence": {"commit": "1" * 40}}
        fresh = _make_task(assigned_to="agent_unicorn_1_3")
        fresh.source_context = {"evidence": {"commit": "2" * 40}}
        state = _make_state(task)
        state.kanban_client.get_task_by_id = AsyncMock(return_value=fresh)

        with patch("src.marcus_mcp.tools.task.log_agent_event"):
            await request_task_redo(
                agent_id="agent_integration",
                task_id="task-impl-1",
                reason="wrong shape",
                state=state,
            )

        assert task.recovery_info is not None
        instructions = task.recovery_info.instructions
        assert (
            f"git diff --binary main...{'2' * 12} | git apply --3way" in instructions,
            "1" * 12 in instructions,
        ) == (True, False)

    @pytest.mark.asyncio
    async def test_redo_emits_task_redo_requested_event(self) -> None:
        """The redo emits a task_redo_requested event for observability."""
        task = _make_task()
        state = _make_state(task)

        with patch("src.marcus_mcp.tools.task.log_agent_event") as mock_event:
            await request_task_redo(
                agent_id="agent_integration",
                task_id="task-impl-1",
                reason="wrong shape",
                state=state,
            )

        mock_event.assert_called_once()
        event_name, payload = mock_event.call_args[0]
        assert event_name == "task_redo_requested"
        assert payload["task_id"] == "task-impl-1"
        assert payload["requested_by"] == "agent_integration"
        assert payload["redo_count"] == 1

    @pytest.mark.asyncio
    async def test_redo_survives_workspace_state_failure(self) -> None:
        """Worktree resolution is best-effort; a workspace-state error
        leaves previous_worktree_path unset without failing the redo."""
        task = _make_task()
        state = _make_state(task)
        state.kanban_client._load_workspace_state = MagicMock(
            side_effect=RuntimeError("no workspace state")
        )

        with patch("src.marcus_mcp.tools.task.log_agent_event"):
            result = await request_task_redo(
                agent_id="agent_integration",
                task_id="task-impl-1",
                reason="wrong shape",
                state=state,
            )

        assert result["success"] is True
        assert task.recovery_info is not None
        assert task.recovery_info.previous_worktree_path is None

    @pytest.mark.asyncio
    async def test_redo_survives_kanban_failure(self) -> None:
        """A kanban write failure must not fail the redo (model is truth)."""
        task = _make_task()
        state = _make_state(task)
        state.kanban_client.update_task = AsyncMock(side_effect=RuntimeError("down"))
        state.kanban_client.add_comment = AsyncMock(side_effect=RuntimeError("down"))

        with patch("src.marcus_mcp.tools.task.log_agent_event"):
            result = await request_task_redo(
                agent_id="agent_integration",
                task_id="task-impl-1",
                reason="wrong shape",
                state=state,
            )

        assert result["success"] is True
        assert task.status == TaskStatus.TODO

    @pytest.mark.asyncio
    async def test_second_redo_increments_count(self) -> None:
        """A task redone once before gets redo_count=2 on the next redo."""
        first_redo = RecoveryInfo(
            recovered_at=datetime(2026, 8, 4, 10, 0, 0, tzinfo=timezone.utc),
            recovered_from_agent="agent_unicorn_1_3",
            previous_progress=100,
            time_spent_minutes=0.0,
            recovery_reason="redo_requested",
            instructions="fix it",
            redo_count=1,
        )
        task = _make_task(assigned_to="agent_unicorn_2_8", recovery_info=first_redo)
        state = _make_state(task)

        with patch("src.marcus_mcp.tools.task.log_agent_event"):
            result = await request_task_redo(
                agent_id="agent_integration",
                task_id="task-impl-1",
                reason="still the wrong shape",
                state=state,
            )

        assert result["success"] is True
        assert result["redo_count"] == 2
        assert task.recovery_info is not None
        assert task.recovery_info.redo_count == 2
        assert task.recovery_info.recovered_from_agent == "agent_unicorn_2_8"


class TestRequestTaskRedoRejections:
    """Every validation failure returns success=False without mutating the task."""

    @pytest.mark.asyncio
    async def test_empty_reason_is_rejected(self) -> None:
        """A blank reason is rejected — the next agent needs a diagnostic."""
        task = _make_task()
        state = _make_state(task)

        result = await request_task_redo(
            agent_id="agent_integration",
            task_id="task-impl-1",
            reason="   ",
            state=state,
        )

        assert result["success"] is False
        assert result["error"] == "reason_required"
        assert task.status == TaskStatus.DONE

    @pytest.mark.asyncio
    async def test_unknown_task_is_rejected(self) -> None:
        """A task_id not in project_tasks returns task_not_found."""
        state = _make_state(_make_task())

        result = await request_task_redo(
            agent_id="agent_integration",
            task_id="no-such-task",
            reason="wrong shape",
            state=state,
        )

        assert result["success"] is False
        assert result["error"] == "task_not_found"

    @pytest.mark.asyncio
    async def test_non_done_task_is_rejected(self) -> None:
        """Only DONE tasks can be redone; in-flight work uses report_blocker."""
        task = _make_task(status=TaskStatus.IN_PROGRESS)
        state = _make_state(task)

        result = await request_task_redo(
            agent_id="agent_integration",
            task_id="task-impl-1",
            reason="wrong shape",
            state=state,
        )

        assert result["success"] is False
        assert result["error"] == "task_not_done"
        assert task.status == TaskStatus.IN_PROGRESS

    @pytest.mark.asyncio
    async def test_inactive_caller_is_rejected(self) -> None:
        """A caller with no claimed task cannot request a redo."""
        task = _make_task()
        state = _make_state(task, caller_id="someone_else")

        result = await request_task_redo(
            agent_id="agent_integration",
            task_id="task-impl-1",
            reason="wrong shape",
            state=state,
        )

        assert result["success"] is False
        assert result["error"] == "caller_not_active"
        assert task.status == TaskStatus.DONE


class TestRequestTaskRedoCap:
    """The redo ceiling: after 3 redos the tool refuses (issue #627 spec)."""

    @pytest.mark.asyncio
    async def test_fourth_redo_is_rejected(self) -> None:
        """redo_count=3 means the cap is reached; the 4th request fails."""
        capped = RecoveryInfo(
            recovered_at=datetime(2026, 8, 4, 10, 0, 0, tzinfo=timezone.utc),
            recovered_from_agent="agent_unicorn_3_1",
            previous_progress=100,
            time_spent_minutes=0.0,
            recovery_reason="redo_requested",
            instructions="fix it",
            redo_count=3,
        )
        task = _make_task(recovery_info=capped)
        state = _make_state(task)

        result = await request_task_redo(
            agent_id="agent_integration",
            task_id="task-impl-1",
            reason="still wrong",
            state=state,
        )

        assert result["success"] is False
        assert result["error"] == "max_redo_count_exceeded"
        assert result["redo_count"] == 3
        assert task.status == TaskStatus.DONE
        assert task.recovery_info is capped


class TestRedoReadsTheBoardNotAStaleInMemoryStatus:
    """#816: completion never sets the in-memory Task.status to DONE.

    ``report_task_progress`` writes DONE into the board but never
    touches the matching ``Task`` object's ``.status`` in
    ``state.project_tasks`` directly; that object stays fresh only
    because ``request_next_task`` happens to call
    ``refresh_project_state`` on every poll. If ``request_task_redo``
    is reached without an intervening refresh, the in-memory object
    can still read IN_PROGRESS while the board already says DONE.
    """

    @pytest.mark.asyncio
    async def test_a_board_done_task_is_redone_even_if_memory_is_stale(
        self,
    ) -> None:
        """The board says DONE; the in-memory object hasn't caught up yet."""
        task = _make_task(status=TaskStatus.IN_PROGRESS)
        state = _make_state(task)
        state.kanban_client.get_task_by_id = AsyncMock(
            return_value=_make_task(status=TaskStatus.DONE)
        )

        with patch("src.marcus_mcp.tools.task.log_agent_event"):
            result = await request_task_redo(
                agent_id="agent_integration",
                task_id="task-impl-1",
                reason="wrong shape",
                state=state,
            )

        assert result["success"] is True
        assert task.status == TaskStatus.TODO

    @pytest.mark.asyncio
    async def test_a_board_in_progress_task_is_still_rejected(self) -> None:
        """The board and memory agree it isn't done: still task_not_done."""
        task = _make_task(status=TaskStatus.IN_PROGRESS)
        state = _make_state(task)
        state.kanban_client.get_task_by_id = AsyncMock(
            return_value=_make_task(status=TaskStatus.IN_PROGRESS)
        )

        result = await request_task_redo(
            agent_id="agent_integration",
            task_id="task-impl-1",
            reason="wrong shape",
            state=state,
        )

        assert result["success"] is False
        assert result["error"] == "task_not_done"

    @pytest.mark.asyncio
    async def test_a_board_read_failure_falls_back_to_the_memory_status(
        self,
    ) -> None:
        """A board outage degrades to the old, stale-but-functional check."""
        task = _make_task(status=TaskStatus.DONE)
        state = _make_state(task)
        state.kanban_client.get_task_by_id = AsyncMock(
            side_effect=RuntimeError("board unreachable")
        )

        with patch("src.marcus_mcp.tools.task.log_agent_event"):
            result = await request_task_redo(
                agent_id="agent_integration",
                task_id="task-impl-1",
                reason="wrong shape",
                state=state,
            )

        assert result["success"] is True

    @pytest.mark.asyncio
    async def test_the_board_not_knowing_the_task_falls_back_to_memory(
        self,
    ) -> None:
        """``get_task_by_id`` returning None degrades the same way."""
        task = _make_task(status=TaskStatus.DONE)
        state = _make_state(task)
        state.kanban_client.get_task_by_id = AsyncMock(return_value=None)

        with patch("src.marcus_mcp.tools.task.log_agent_event"):
            result = await request_task_redo(
                agent_id="agent_integration",
                task_id="task-impl-1",
                reason="wrong shape",
                state=state,
            )

        assert result["success"] is True


class TestRedoDefectTypeTagging:
    """#809: a rejection can be tagged with which of three defect kinds
    it was (arXiv 2609.12039), without changing what this tool does.
    """

    @pytest.mark.asyncio
    async def test_unspecified_defect_type_defaults_to_implementation_gap(
        self,
    ) -> None:
        """Omitting defect_type keeps today's only-repair semantics."""
        task = _make_task()
        state = _make_state(task)

        with patch("src.marcus_mcp.tools.task.log_agent_event"):
            result = await request_task_redo(
                agent_id="agent_integration",
                task_id="task-impl-1",
                reason="wrong shape",
                state=state,
            )

        assert result["success"] is True
        assert result["recovery_info"]["defect_type"] == "implementation_gap"
        assert task.recovery_info.defect_type == "implementation_gap"

    @pytest.mark.asyncio
    async def test_a_requirement_gap_can_be_tagged_explicitly(self) -> None:
        """A caller that diagnosed a requirement gap can say so."""
        task = _make_task()
        state = _make_state(task)

        with patch("src.marcus_mcp.tools.task.log_agent_event"):
            result = await request_task_redo(
                agent_id="agent_integration",
                task_id="task-impl-1",
                reason="the spec never asked for this",
                state=state,
                defect_type="requirement_gap",
            )

        assert result["success"] is True
        assert result["recovery_info"]["defect_type"] == "requirement_gap"

    @pytest.mark.asyncio
    async def test_a_model_gap_can_be_tagged_explicitly(self) -> None:
        """A caller that diagnosed a model gap can say so."""
        task = _make_task()
        state = _make_state(task)

        with patch("src.marcus_mcp.tools.task.log_agent_event"):
            result = await request_task_redo(
                agent_id="agent_integration",
                task_id="task-impl-1",
                reason="the check assumed a library version we don't have",
                state=state,
                defect_type="model_gap",
            )

        assert result["success"] is True
        assert result["recovery_info"]["defect_type"] == "model_gap"

    @pytest.mark.asyncio
    async def test_an_unrecognized_defect_type_is_rejected(self) -> None:
        """A typo or made-up value is refused, not silently stored."""
        task = _make_task()
        state = _make_state(task)

        result = await request_task_redo(
            agent_id="agent_integration",
            task_id="task-impl-1",
            reason="wrong shape",
            state=state,
            defect_type="the_vibes_were_off",
        )

        assert result["success"] is False
        assert result["error"] == "invalid_defect_type"
        assert task.status == TaskStatus.DONE

    @pytest.mark.asyncio
    async def test_defect_type_is_included_in_the_redo_requested_event(
        self,
    ) -> None:
        """The tag reaches observability, not just RecoveryInfo."""
        task = _make_task()
        state = _make_state(task)

        with patch("src.marcus_mcp.tools.task.log_agent_event") as mock_event:
            await request_task_redo(
                agent_id="agent_integration",
                task_id="task-impl-1",
                reason="wrong shape",
                state=state,
                defect_type="model_gap",
            )

        _, payload = mock_event.call_args[0]
        assert payload["defect_type"] == "model_gap"


class TestRedoEndpointExposure:
    """Tier-1 regression (PR #712 review): the tool must reach agents.

    The live-server check found request_task_redo registered in the
    ANALYTICS tool group instead of AGENT — the agent HTTP endpoint
    (what spawned workers connect to) never exposed it, and no unit
    test asserted endpoint membership. These pin it to the right
    surface: agents can call it; the observational analytics endpoint
    cannot mutate task state.
    """

    def test_agent_endpoint_exposes_request_task_redo(self) -> None:
        """Spawned workers connect to the agent endpoint — redo must be there."""
        from src.marcus_mcp.tool_groups import get_tools_for_endpoint

        assert "request_task_redo" in get_tools_for_endpoint("agent")

    def test_analytics_endpoint_does_not_expose_request_task_redo(self) -> None:
        """Analytics is observational — it must not mutate task state."""
        from src.marcus_mcp.tool_groups import get_tools_for_endpoint

        assert "request_task_redo" not in get_tools_for_endpoint("analytics")
