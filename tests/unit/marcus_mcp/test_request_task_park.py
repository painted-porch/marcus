"""
Unit tests for ``request_task_park`` (issue #979).

An agent keeps its card while a person puts right what stops the work. The
lease manager is the real one, so what is tested is the claim an agent has.
"""

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional
from unittest.mock import AsyncMock, Mock, patch

import pytest
import pytest_asyncio

from src.core.assignment_lease import AssignmentLeaseManager
from src.core.models import Priority, Task, TaskStatus
from src.marcus_mcp.tools.task import PARKED_RETRY_SECONDS, request_task_park

pytestmark = [pytest.mark.unit, pytest.mark.asyncio]

WHY = "the test database does not answer"
WHAT = "start the test database"


@pytest.fixture
def card() -> Task:
    """A check in progress."""
    now = datetime.now(timezone.utc)
    return Task(
        id="verify-1",
        name="Verify",
        description="",
        status=TaskStatus.IN_PROGRESS,
        priority=Priority.MEDIUM,
        assigned_to="checker",
        created_at=now,
        updated_at=now,
        due_date=None,
        estimated_hours=0.05,
        project_id="project-7",
    )


@pytest_asyncio.fixture
async def state(card: Task) -> Mock:
    """A server on which ``checker`` holds the card, near the end of its time."""
    persistence = AsyncMock()
    persistence.get_assignment = AsyncMock(return_value=None)
    manager = AssignmentLeaseManager(Mock(), persistence)
    lease = await manager.create_lease(card.id, "checker", card)
    lease.budget_deadline = datetime.now(timezone.utc) + timedelta(minutes=1)
    state = Mock()
    state.project_tasks = [card]
    state.lease_manager = manager
    state.kanban_client.add_comment = AsyncMock(return_value=True)
    state.kanban_client.update_task = AsyncMock()
    state.log_event = Mock()
    return state


async def _park(state: Any, agent: str = "checker", **changed: str) -> Dict[str, Any]:
    """Call the tool as an agent does."""
    arguments = {"task_id": "verify-1", "reason": WHY, "operator_action": WHAT}
    return await request_task_park(agent, state=state, **{**arguments, **changed})


async def test_the_claim_is_held_past_the_next_try(state: Mock, card: Task) -> None:
    """Its time was nearly up; the wait is not taken from it."""
    reply = await _park(state)

    lease = state.lease_manager.active_leases[card.id]
    left = lease.effective_expiry - datetime.now(timezone.utc)
    assert (
        reply["success"],
        reply["status"],
        reply["held_until"],
        left > timedelta(seconds=1.9 * PARKED_RETRY_SECONDS),
    ) == (True, "parked", lease.lease_expires.isoformat(), True)


async def test_the_card_keeps_its_status_and_its_agent(state: Mock, card: Task) -> None:
    """Parking is not an outcome."""
    await _park(state)

    state.kanban_client.update_task.assert_not_awaited()
    assert (card.status, card.assigned_to) == (TaskStatus.IN_PROGRESS, "checker")


async def test_a_person_is_told_on_the_card_and_by_an_event(state: Mock) -> None:
    """Both say why, and what to do; the event names the card's project."""
    await _park(state)

    comment = state.kanban_client.add_comment.await_args.args[1]
    name, event = state.log_event.call_args.args
    assert (WHY in comment, WHAT in comment, name, event) == (
        True,
        True,
        "operator_needed",
        {
            "task_id": "verify-1",
            "agent_id": "checker",
            "project_id": "project-7",
            "reason": WHY,
            "operator_action": WHAT,
            "source": "agent",
        },
    )


async def test_the_same_reason_again_only_holds_the_card(
    state: Mock, card: Task
) -> None:
    """An agent that tries every five minutes does not fill the card."""
    await _park(state)
    lease = state.lease_manager.active_leases[card.id]
    lease.lease_expires = datetime.now(timezone.utc) + timedelta(minutes=1)

    again = await _park(state)

    left = lease.lease_expires - datetime.now(timezone.utc)
    assert (
        again["status"],
        left > timedelta(minutes=5),
        state.kanban_client.add_comment.await_count,
        state.log_event.call_count,
    ) == ("parked", True, 1, 1)


@pytest.mark.parametrize("between", ["another reason", "work went on"])
async def test_a_person_is_told_again_when_it_is_a_new_problem(
    state: Mock, card: Task, between: str
) -> None:
    """Another reason, or the same one after the agent had worked again."""
    await _park(state)
    reason: Optional[str] = WHY
    if between == "another reason":
        reason = "the disk is full"
    else:
        await state.lease_manager.renew_lease(card.id, 50, "on", agent_id="checker")

    await _park(state, reason=str(reason))

    assert state.kanban_client.add_comment.await_count == 2


@pytest.mark.parametrize(
    ("agent", "changed", "status", "error"),
    [
        ("checker", {"reason": " "}, "in_progress", "reason_required"),
        (
            "checker",
            {"operator_action": ""},
            "in_progress",
            "operator_action_required",
        ),
        ("checker", {"task_id": "gone"}, "in_progress", "task_not_found"),
        ("checker", {}, "todo", "task_not_held"),
        ("checker", {}, "done", "task_not_held"),
        ("another", {}, "in_progress", "not_task_holder"),
    ],
)
async def test_a_call_that_may_not_park_tells_nobody(
    state: Mock,
    card: Task,
    agent: str,
    changed: Dict[str, str],
    status: str,
    error: str,
) -> None:
    """Refused with its reason, and no person is called."""
    card.status = TaskStatus(status)

    reply = await _park(state, agent, **changed)

    state.kanban_client.add_comment.assert_not_awaited()
    assert (reply["success"], reply["error"]) == (False, error)


async def test_a_claim_that_ran_out_is_not_revived(state: Mock, card: Task) -> None:
    """The card is on its way to another agent; the reply says so."""
    past = datetime.now(timezone.utc) - timedelta(minutes=1)
    state.lease_manager.active_leases[card.id].budget_deadline = past

    reply = await _park(state)

    state.kanban_client.add_comment.assert_not_awaited()
    assert (reply["success"], reply["error"]) == (False, "not_task_holder")


@pytest.mark.parametrize("failure", [False, RuntimeError("the board is down")])
async def test_a_comment_that_failed_is_written_at_the_next_try(
    state: Mock, failure: Any
) -> None:
    """Codex P2 on #1207: a provider says no with ``False`` or raises."""
    state.kanban_client.add_comment.side_effect = [failure, True, True]

    for _ in range(3):
        await _park(state)

    assert state.kanban_client.add_comment.await_count == 2


async def test_a_board_and_a_log_that_fail_do_not_lose_the_card(state: Mock) -> None:
    """What cannot be told is logged; the card is held all the same."""
    state.kanban_client.add_comment.side_effect = RuntimeError("boom")
    state.log_event.side_effect = RuntimeError("boom")

    assert (await _park(state))["status"] == "parked"


async def test_the_wrapper_passes_every_argument_on() -> None:
    """The HTTP tool names its parameters itself, apart from the function's."""
    from mcp.server.fastmcp import FastMCP

    from src.marcus_mcp.server import MarcusServer

    server: Any = MarcusServer.__new__(MarcusServer)
    app = FastMCP("test")
    server._register_endpoint_tools(app, "agent")
    sent = {
        "agent_id": "checker",
        "task_id": "verify-1",
        "reason": WHY,
        "operator_action": WHAT,
    }
    impl = AsyncMock(return_value={"success": True})
    with patch("src.marcus_mcp.tools.task.request_task_park", impl):
        await app.call_tool("request_task_park", sent)

    impl.assert_awaited_once_with(**sent, state=server)
