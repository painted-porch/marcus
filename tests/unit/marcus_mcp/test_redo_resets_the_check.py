"""
Unit tests: sending work back also resets the cards that check it (issue #963).

When a verifier rejects work it calls ``request_task_redo`` on the card it
checked, X. Until #963 only X went back to the board; the verifier's own card
stayed claimed, and any way of closing it released the cards downstream while
X was being redone. Now every card that depends on X and whose declared type
verifies X's type goes back to TODO, and whoever held one has the claim
released. A dependent that is not a verifier is untouched, and a project that
declares no verifier type behaves exactly as before.
"""

from datetime import datetime, timezone
from typing import Any, List, Optional
from unittest.mock import AsyncMock, MagicMock, Mock, patch

import pytest

from src.core.models import Priority, Task, TaskStatus
from src.marcus_mcp.tools.task import _voided_claim_refusal, request_task_redo
from tests.utils.task_types import declaring_registry

pytestmark = pytest.mark.unit

PROJECT = "proj-1"
DECLARATION = {
    "build": {"evidence_schema": {"type": "object", "required": ["done"]}},
    "check": {"verifies_task_type": "build"},
}


def _card(
    card_id: str,
    task_type: str,
    status: TaskStatus,
    assigned_to: Optional[str] = None,
    dependencies: Optional[List[str]] = None,
) -> Task:
    """One card in the redo project."""
    now = datetime(2026, 12, 21, tzinfo=timezone.utc)
    return Task(
        id=card_id,
        name=f"Card {card_id}",
        description="",
        status=status,
        priority=Priority.MEDIUM,
        assigned_to=assigned_to,
        created_at=now,
        updated_at=now,
        due_date=None,
        estimated_hours=1.0,
        dependencies=dependencies or [],
        task_type=task_type,
        project_id=PROJECT,
    )


def _board(declared: bool = True) -> tuple[dict, Mock]:
    """X built and done; Y, the checker's card, in progress; more around them.

    - ``y``: verifies X, held by ``checker``.
    - ``y2``: a second verifier of X, already done.
    - ``z``: waits on Y.
    - ``doc``: depends on X but checks nothing.
    """
    cards = {
        "x": _card("x", "build", TaskStatus.DONE, "builder"),
        "y": _card("y", "check", TaskStatus.IN_PROGRESS, "checker", ["x"]),
        "y2": _card("y2", "check", TaskStatus.DONE, "checker-2", ["x"]),
        "z": _card("z", "ship", TaskStatus.TODO, None, ["y"]),
        "doc": _card("doc", "write", TaskStatus.DONE, "writer", ["x"]),
    }
    state = Mock()
    state.project_tasks = list(cards.values())
    state.agent_tasks = {"checker": Mock(task_id="y")}
    state.agent_status = {"checker": Mock(current_tasks=[cards["y"]])}
    state.tasks_being_assigned = set()
    state.assignment_persistence = Mock()
    state.assignment_persistence.remove_assignment = AsyncMock()
    state.assignment_persistence.get_assignment = AsyncMock(return_value=None)
    state.assignment_persistence.record_voided_claim = AsyncMock()
    state.lease_manager = Mock()
    state.lease_manager.active_leases = {"y": Mock()}
    state.lease_manager.release_lease = AsyncMock()
    state.kanban_client = Mock()
    state.kanban_client.get_task_by_id = AsyncMock(return_value=None)
    state.kanban_client.update_task = AsyncMock()
    state.kanban_client.add_comment = AsyncMock()
    state.kanban_client._load_workspace_state = MagicMock(return_value={})
    state.file_lock_registry = Mock(release=AsyncMock(return_value=0))
    state.project_registry = declaring_registry(
        DECLARATION if declared else {}, PROJECT
    )
    return cards, state


async def _redo(state: Any) -> dict:
    with patch("src.marcus_mcp.tools.task.log_agent_event"):
        return await request_task_redo(
            agent_id="checker",
            task_id="x",
            reason="the parser drops quotes",
            state=state,
        )


@pytest.mark.asyncio
async def test_the_checkers_card_goes_back_to_the_board() -> None:
    """Y is TODO and unassigned, in memory and on the board."""
    cards, state = _board()

    await _redo(state)

    written = {
        c.args[0]: c.args[1] for c in state.kanban_client.update_task.await_args_list
    }
    assert (cards["y"].status, cards["y"].assigned_to, written["y"]["status"]) == (
        TaskStatus.TODO,
        None,
        TaskStatus.TODO,
    )


@pytest.mark.asyncio
async def test_the_checkers_claim_is_released() -> None:
    """No assignment, no persisted row, no lease, no current card."""
    _, state = _board()

    await _redo(state)

    assert (
        "checker" in state.agent_tasks,
        state.agent_status["checker"].current_tasks,
        state.lease_manager.release_lease.await_args.args[0],
    ) == (False, [], "y")
    state.assignment_persistence.remove_assignment.assert_awaited_with("checker")


@pytest.mark.asyncio
async def test_every_verifier_of_the_redone_card_is_reset() -> None:
    """A verdict on work being replaced is void, whoever gave it."""
    cards, state = _board()

    reply = await _redo(state)

    assert (cards["y2"].status, cards["y2"].assigned_to, reply["verifiers_reset"]) == (
        TaskStatus.TODO,
        None,
        ["y", "y2"],
    )


@pytest.mark.asyncio
async def test_a_dependent_that_checks_nothing_is_untouched() -> None:
    """``doc`` depends on X but verifies nothing, so it stays done."""
    cards, state = _board()

    await _redo(state)

    assert (cards["doc"].status, cards["doc"].assigned_to) == (
        TaskStatus.DONE,
        "writer",
    )


@pytest.mark.asyncio
async def test_each_reset_card_says_why() -> None:
    """The comment names the redone card and the reason."""
    _, state = _board()

    await _redo(state)

    comments = {
        c.args[0]: c.args[1] for c in state.kanban_client.add_comment.await_args_list
    }
    assert "x" in comments["y"] and "the parser drops quotes" in comments["y"]


@pytest.mark.asyncio
async def test_a_project_with_no_verifier_type_behaves_as_before() -> None:
    """Software building's integration agent keeps its card and can re-verify."""
    cards, state = _board(declared=False)

    reply = await _redo(state)

    assert (
        cards["y"].status,
        "checker" in state.agent_tasks,
        reply["verifiers_reset"],
    ) == (TaskStatus.IN_PROGRESS, True, [])


@pytest.mark.asyncio
async def test_a_finished_verifiers_old_holder_keeps_the_card_it_holds_now() -> None:
    """Issue #900's rule: release only records that name the card being reset.

    ``checker-2`` closed Y2 earlier and now holds another card, W. Resetting
    Y2 must not remove checker-2's assignment, persisted row or lease on W.
    """
    cards, state = _board()
    state.agent_tasks["checker-2"] = Mock(task_id="w")
    state.lease_manager.active_leases["w"] = Mock()

    await _redo(state)

    removed = [
        c.args[0]
        for c in state.assignment_persistence.remove_assignment.await_args_list
    ]
    released = [c.args[0] for c in state.lease_manager.release_lease.await_args_list]
    assert (
        "checker-2" in state.agent_tasks,
        "checker-2" in removed,
        "w" in released,
    ) == (
        True,
        False,
        False,
    )


@pytest.mark.asyncio
async def test_each_reset_cards_last_holder_has_its_claim_voided() -> None:
    """Y's holder and the agent that closed Y2 may not close them on old work."""
    _, state = _board()

    await _redo(state)

    voided = sorted(
        c.args for c in state.assignment_persistence.record_voided_claim.await_args_list
    )
    assert voided == [("y", "checker"), ("y2", "checker-2")]


def _reporting_state(voided: bool, holds: bool) -> Mock:
    state = Mock()
    state.agent_tasks = {"checker": Mock(task_id="y")} if holds else {}
    state.lease_manager = Mock(active_leases={})
    state.assignment_persistence = Mock()
    state.assignment_persistence.claim_is_voided = AsyncMock(return_value=voided)
    return state


@pytest.mark.asyncio
async def test_a_voided_claims_completion_is_refused() -> None:
    """The checker no longer holds Y and its claim was voided: refused."""
    refusal = await _voided_claim_refusal(_reporting_state(True, False), "y", "checker")

    assert (refusal or {}).get("status") == "sent_back_for_recheck"


@pytest.mark.asyncio
async def test_a_checker_that_took_the_card_again_may_complete_it() -> None:
    """Holding the card again is a new claim; nothing is refused."""
    assert (
        await _voided_claim_refusal(_reporting_state(True, True), "y", "checker")
        is None
    )


@pytest.mark.asyncio
async def test_a_claim_never_voided_is_not_refused() -> None:
    """The ordinary late completion (issue #667) is untouched."""
    assert (
        await _voided_claim_refusal(_reporting_state(False, False), "y", "checker")
        is None
    )
