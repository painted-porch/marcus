"""
Unit tests for how a card ends when its completions keep being refused (#978).

The third refusal declines the card, through the same code as
``request_task_decline``. It used to be a function of its own that wrote
``blocked`` on the board by hand, left the cached card in progress, and did
so for an agent that no longer held the card.
"""

from datetime import datetime, timezone
from typing import Any, Dict, Iterator, List
from unittest.mock import AsyncMock, Mock, patch

import pytest

from src.core.models import Priority, Task, TaskStatus
from src.marcus_mcp.tools import task as task_module
from tests.utils.task_types import FIND_VERIFY_SYNTHESIZE, declaring_registry

pytestmark = [pytest.mark.unit, pytest.mark.asyncio]

HOLDER = "agent-1"
CARD = "find-1"


@pytest.fixture(autouse=True)
def _fresh_counts() -> Iterator[None]:
    """No refusal is left over from another test."""
    task_module._smoke_behavior_evidence_attempts.clear()
    yield
    task_module._smoke_behavior_evidence_attempts.clear()


@pytest.fixture
def events() -> Iterator[Mock]:
    """The agent events written while a test runs."""
    with patch.object(task_module, "log_agent_event") as log:
        yield log


@pytest.fixture
def card() -> Task:
    """A declared card in progress."""
    now = datetime(2026, 12, 27, tzinfo=timezone.utc)
    return Task(
        id=CARD,
        name="Find",
        description="",
        status=TaskStatus.IN_PROGRESS,
        priority=Priority.MEDIUM,
        assigned_to=HOLDER,
        created_at=now,
        updated_at=now,
        due_date=None,
        estimated_hours=1.0,
        task_type="find",
        output_schema={"type": "object", "required": ["url", "date"]},
    )


@pytest.fixture
def state(card: Task) -> Mock:
    """A server on which ``HOLDER`` holds the card."""
    state = Mock()
    state.project_registry = declaring_registry(FIND_VERIFY_SYNTHESIZE)
    state.project_tasks = [card]
    state.agent_status = {HOLDER: Mock(current_tasks=[card])}
    state.agent_tasks = {HOLDER: Mock(task_id=CARD)}
    state.kanban_client.update_task = AsyncMock()
    state.kanban_client.add_comment = AsyncMock()
    state.kanban_client.move_task_to_column = AsyncMock(return_value=True)
    state.assignment_persistence.get_assignment = AsyncMock(
        return_value={"task_id": CARD}
    )
    state.assignment_persistence.remove_assignment = AsyncMock()
    state.file_lock_registry.release = AsyncMock(return_value=1)
    leases = {CARD: Mock(agent_id=HOLDER)}
    state.lease_manager.active_leases = leases

    async def release(task_id: str, reason: str = "released") -> bool:
        return leases.pop(task_id, None) is not None

    state.lease_manager.release_lease = AsyncMock(side_effect=release)
    return state


async def _refused(
    card: Task, state: Any, times: int, agent: str = HOLDER
) -> List[Dict[str, Any]]:
    """Report the card completed without evidence, ``times`` times."""
    replies = []
    for _ in range(times):
        reply = await task_module._apply_typed_evidence_gate(card, agent, None, state)
        assert reply is not None
        replies.append(reply)
    return replies


async def test_two_refusals_leave_the_card_with_its_agent(
    card: Task, state: Mock, events: Mock
) -> None:
    """The agent may still send what is missing."""
    replies = await _refused(card, state, 2)

    assert (
        [r.get("terminal") for r in replies],
        card.status,
        CARD in state.lease_manager.active_leases,
    ) == ([None, None], TaskStatus.IN_PROGRESS, True)


async def test_the_third_refusal_is_final_and_says_so(
    card: Task, state: Mock, events: Mock
) -> None:
    """The reply names the count and the fields, and asks for no other report."""
    last = (await _refused(card, state, 3))[-1]

    assert (
        last["success"],
        last["terminal"],
        last["error"],
        sorted(last["missing_fields"]),
        "3 times" in last["message"],
        "Re-call" in last["blocker"],
    ) == (False, True, "typed_evidence_escalated", ["date", "url"], True, False)


async def test_the_card_is_declined_here_and_on_the_board(
    card: Task, state: Mock, events: Mock
) -> None:
    """The cached card too: the next claim reads it before any refresh."""
    await _refused(card, state, 3)

    state.kanban_client.update_task.assert_awaited_once_with(
        CARD, {"status": TaskStatus.DECLINED, "assigned_to": None}
    )
    assert (card.status, card.assigned_to) == (TaskStatus.DECLINED, None)


async def test_the_claim_and_the_file_locks_are_released(
    card: Task, state: Mock, events: Mock
) -> None:
    """The agent can ask for work, and other cards can use the files."""
    await _refused(card, state, 3)

    assert (state.agent_tasks, state.lease_manager.active_leases) == ({}, {})
    state.assignment_persistence.remove_assignment.assert_awaited_once_with(HOLDER)
    state.file_lock_registry.release.assert_awaited_once_with(CARD)


async def test_the_record_says_that_marcus_did_it(
    card: Task, state: Mock, events: Mock
) -> None:
    """The agent did not decline, and what was missing is on the card."""
    await _refused(card, state, 3)

    name, payload = events.call_args.args
    comment = state.kanban_client.add_comment.await_args.args[1]
    assert (
        name,
        payload["declined_by"],
        payload["held_by"],
        "DECLINED by Marcus" in comment,
        "date, url" in comment,
    ) == ("task_declined", "marcus", HOLDER, True, True)


async def test_refusals_of_an_agent_without_the_card_never_end_it(
    card: Task, state: Mock, events: Mock
) -> None:
    """Its claim ended and the card is on offer; the next holder starts at none."""
    state.agent_tasks.clear()
    state.lease_manager.active_leases.clear()
    late = await _refused(card, state, 5)
    state.agent_tasks["agent-2"] = Mock(task_id=CARD)
    next_holder = await _refused(card, state, 2, agent="agent-2")

    assert [r.get("terminal") for r in late + next_holder] == [None] * 7
    state.kanban_client.update_task.assert_not_awaited()


async def test_after_a_restart_the_lease_says_who_holds_the_card(
    card: Task, state: Mock, events: Mock
) -> None:
    """The assignments in memory are empty then; the leases are read back."""
    state.agent_tasks.clear()

    last = (await _refused(card, state, 3))[-1]

    assert (last.get("terminal"), card.status) == (True, TaskStatus.DECLINED)


async def test_whatever_fails_the_agent_is_freed(
    card: Task, state: Mock, events: Mock
) -> None:
    """The board, the subtask store and the assignment file all refuse."""
    boom = RuntimeError("boom")
    state.kanban_client.update_task.side_effect = boom
    state.kanban_client.add_comment.side_effect = boom
    state.kanban_client.move_task_to_column.side_effect = boom
    state.assignment_persistence.remove_assignment.side_effect = boom
    state.subtask_manager.subtasks = {CARD: Mock()}
    state.subtask_manager.update_subtask_status.side_effect = boom

    last = (await _refused(card, state, 3))[-1]

    assert (last["terminal"], state.agent_tasks, state.lease_manager.active_leases) == (
        True,
        {},
        {},
    )


async def test_the_product_check_ends_its_card_the_same_way(
    card: Task, state: Mock, events: Mock
) -> None:
    """The other caller: evidence that the product runs, below the bar."""
    rejection = {"success": False, "error": "behavior_evidence_failed", "blocker": "b"}
    replies = [
        await task_module._refuse_or_end_card(
            state,
            CARD,
            HOLDER,
            rejection,
            task_module._escalate_behavior_evidence_response,
            "the evidence that the product runs did not meet the bar",
        )
        for _ in range(3)
    ]

    assert (
        [r["error"] for r in replies],
        card.status,
    ) == (
        ["behavior_evidence_failed"] * 2 + ["behavior_evidence_escalated"],
        TaskStatus.DECLINED,
    )
