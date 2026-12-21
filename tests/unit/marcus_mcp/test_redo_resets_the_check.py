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

import asyncio
from datetime import datetime, timezone
from typing import Any, Iterator, List, Optional
from unittest.mock import AsyncMock, MagicMock, Mock, patch

import pytest

from src.core.models import Priority, Task, TaskAssignment, TaskStatus
from src.marcus_mcp.tools import task as task_module
from src.marcus_mcp.tools.task import (
    _voided_claim_refusal,
    report_task_progress,
    request_task_redo,
)
from tests.utils.board_mocks import cards_by_id
from tests.utils.task_types import declaring_registry

pytestmark = pytest.mark.unit


@pytest.fixture(autouse=True)
def _fresh_module_locks() -> Iterator[None]:
    """Each test runs on its own event loop; module-level locks must not leak."""
    task_module._CLOSE_LOCKS.clear()
    task_module._completion_in_flight.clear()
    yield
    task_module._CLOSE_LOCKS.clear()
    task_module._completion_in_flight.clear()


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
    state.assignment_persistence.void_claims_on = AsyncMock()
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
async def test_every_verifier_of_the_redone_card_is_voided() -> None:
    """Y and Y2 may be closed only by an agent that claims them after the redo."""
    _, state = _board()

    await _redo(state)

    voided = sorted(
        c.args[0] for c in state.assignment_persistence.void_claims_on.await_args_list
    )
    assert voided == ["y", "y2"]


def _reporting_state(voided: bool, holds: bool) -> Mock:
    state = Mock()
    state.agent_tasks = {"checker": Mock(task_id="y")} if holds else {}
    state.lease_manager = Mock(active_leases={})
    state.assignment_persistence = Mock()
    state.assignment_persistence.completion_refused_after_void = AsyncMock(
        return_value=voided
    )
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


@pytest.mark.asyncio
async def test_a_verifier_already_on_the_board_is_voided_too() -> None:
    """Y is TODO after its lease lapsed; nobody may close it on the old work.

    Codex P2 on #1145: the late-completion rule (issue #667) takes a close
    from any idle agent when nobody holds the card, so the card itself is
    voided, not one named agent.
    """
    cards, state = _board()
    cards["y"].status, cards["y"].assigned_to = TaskStatus.TODO, None
    # The caller is active on another card; nobody holds Y.
    state.agent_tasks["checker"] = Mock(task_id="w")
    state.agent_status["checker"].current_tasks = []

    reply = await _redo(state)

    voided = [
        c.args[0] for c in state.assignment_persistence.void_claims_on.await_args_list
    ]
    assert ("y" in voided, reply["verifiers_reset"]) == (True, ["y2"])


@pytest.mark.asyncio
async def test_a_blocked_verifier_with_no_assignee_is_voided_and_reset() -> None:
    """Codex P2 on #1145: a blocked report clears the assignee; Y is still voided."""
    cards, state = _board()
    cards["y"].status, cards["y"].assigned_to = TaskStatus.BLOCKED, None
    state.agent_tasks["checker"] = Mock(task_id="w")
    state.agent_status["checker"].current_tasks = []

    await _redo(state)

    voided = [
        c.args[0] for c in state.assignment_persistence.void_claims_on.await_args_list
    ]
    assert ("y" in voided, cards["y"].status) == (True, TaskStatus.TODO)


@pytest.mark.asyncio
async def test_a_reset_waits_for_a_close_of_the_same_card_in_flight() -> None:
    """Codex P2 on #1145: the reset and a close of Y never interleave.

    While a close holds Y's lock the reset does not touch Y. Once the close
    has committed, the reset runs and sends the closed card back.
    """
    cards, state = _board()
    lock = task_module._close_lock("y")
    await lock.acquire()
    redo = asyncio.create_task(_redo(state))
    for _ in range(50):
        await asyncio.sleep(0)
    untouched = (cards["y"].status, redo.done())
    cards["y"].status = TaskStatus.DONE
    lock.release()
    reply = await redo

    assert (untouched, cards["y"].status, reply["verifiers_reset"]) == (
        (TaskStatus.IN_PROGRESS, False),
        TaskStatus.TODO,
        ["y", "y2"],
    )


def _closing_state() -> Mock:
    """A board where ``checker`` holds Y and closes it."""
    state = Mock()
    state.initialize_kanban = AsyncMock()
    state.kanban_client = Mock()
    state.kanban_client.get_all_tasks = AsyncMock(return_value=[])
    cards_by_id(state.kanban_client)
    state.kanban_client.update_task = AsyncMock()
    state.kanban_client.update_task_progress = AsyncMock()
    state.kanban_client._load_workspace_state = Mock(return_value=None)
    state.agent_tasks = {
        "checker": TaskAssignment(
            task_id="y",
            task_name="Card y",
            description="",
            instructions="check it",
            estimated_hours=1.0,
            priority=Priority.MEDIUM,
            dependencies=[],
            assigned_to="checker",
            assigned_at=datetime(2026, 12, 21, tzinfo=timezone.utc),
            due_date=None,
        )
    }
    state.project_tasks = []
    state.lease_manager = None
    state.agent_status = {}
    state.assignment_persistence = Mock()
    state.assignment_persistence.remove_assignment = AsyncMock()
    state.assignment_persistence.completion_refused_after_void = AsyncMock(
        return_value=False
    )
    state.memory = None
    state.provider = "sqlite"
    state.code_analyzer = None
    state.subtask_manager = None
    state.file_lock_registry = Mock(release=AsyncMock(return_value=0))
    return state


@pytest.mark.asyncio
async def test_a_close_waiting_on_a_reset_is_refused_once_the_reset_lands() -> None:
    """Codex P2 on #1145: a close that passed the first check is checked again.

    The checker's close passes the early check, then waits while a reset of Y
    holds Y's lock. The reset releases the claim and voids it. The close must
    be refused, and must not write DONE.
    """
    state = _closing_state()
    lock = task_module._close_lock("y")
    await lock.acquire()
    close = asyncio.create_task(
        report_task_progress(
            agent_id="checker",
            task_id="y",
            status="completed",
            progress=100,
            message="rejected",
            state=state,
        )
    )
    for _ in range(50):
        await asyncio.sleep(0)
    # The reset lands while the close waits on the lock.
    state.agent_tasks.clear()
    state.assignment_persistence.completion_refused_after_void = AsyncMock(
        return_value=True
    )
    lock.release()
    reply = await close

    done_writes = [
        c
        for c in state.kanban_client.update_task.await_args_list
        if (c.args[1] or {}).get("status") == TaskStatus.DONE
    ]
    assert (reply.get("error"), done_writes) == ("claim_voided", [])


@pytest.mark.asyncio
async def test_a_reset_verifier_gets_a_fresh_retry_budget() -> None:
    """Codex P2 on #1145: the next verifier is not charged the last one's rejections."""
    _, state = _board()
    task_module._smoke_behavior_evidence_attempts["y"] = 2
    task_module._smoke_missing_verification_attempts["y"] = 2

    await _redo(state)

    assert (
        "y" in task_module._smoke_behavior_evidence_attempts,
        "y" in task_module._smoke_missing_verification_attempts,
    ) == (False, False)


@pytest.mark.asyncio
async def test_a_close_by_the_holder_ends_the_void() -> None:
    """A committed DONE on a fresh claim closes the card's void record."""
    state = _closing_state()
    state.assignment_persistence.close_void_on = AsyncMock()

    await report_task_progress(
        agent_id="checker",
        task_id="y",
        status="completed",
        progress=100,
        message="passed",
        state=state,
    )

    state.assignment_persistence.close_void_on.assert_awaited_with("y")


def _refresh_state(pending: set) -> Mock:
    """State whose board reloaded Y as done although a redo sent it back."""
    cards = {
        "y": _card("y", "check", TaskStatus.DONE, "checker", ["x"]),
        "y2": _card("y2", "check", TaskStatus.DONE, "checker-2", ["x"]),
        "w": _card("w", "check", TaskStatus.IN_PROGRESS, "fresh", ["x"]),
    }
    state = Mock()
    state.project_tasks = list(cards.values())
    state.assignment_persistence = Mock()
    state.assignment_persistence.pending_verifier_resets = AsyncMock(
        return_value=pending
    )
    state.assignment_persistence.reset_is_pending = AsyncMock(
        side_effect=lambda card_id: card_id in pending
    )
    state.kanban_client = Mock()
    state.kanban_client.update_task = AsyncMock()
    state.agent_tasks = {}
    state.lease_manager = Mock(active_leases={})
    state.tasks_being_assigned = set()
    return state


@pytest.mark.asyncio
async def test_a_reset_the_board_lost_is_applied_again() -> None:
    """Codex P2 on #1145: a failed TODO write must not let a refresh reopen the gate."""
    state = _refresh_state({"y"})

    again = await task_module.reapply_pending_verifier_resets(state)

    y = state.project_tasks[0]
    assert (again, y.status, y.assigned_to) == (["y"], TaskStatus.TODO, None)


@pytest.mark.asyncio
async def test_a_reapplied_reset_is_written_to_the_board_again() -> None:
    """The refresh retries the board write that failed."""
    state = _refresh_state({"y"})

    await task_module.reapply_pending_verifier_resets(state)

    state.kanban_client.update_task.assert_awaited_once_with(
        "y", {"status": TaskStatus.TODO, "assigned_to": None}
    )


@pytest.mark.asyncio
async def test_a_card_held_now_is_never_put_back_by_a_refresh() -> None:
    """A card someone holds, by assignment or lease, is left alone."""
    state = _refresh_state({"w"})
    state.agent_tasks = {"fresh": Mock(task_id="w")}

    again = await task_module.reapply_pending_verifier_resets(state)

    assert (again, state.project_tasks[2].status) == ([], TaskStatus.IN_PROGRESS)


@pytest.mark.asyncio
async def test_a_card_held_by_lease_alone_is_left_alone() -> None:
    """After a restart the lease is the record of who holds a card."""
    state = _refresh_state({"w"})
    state.lease_manager = Mock(active_leases={"w": Mock()})

    again = await task_module.reapply_pending_verifier_resets(state)

    assert again == []


@pytest.mark.asyncio
async def test_an_unheld_card_the_board_shows_in_progress_is_put_back() -> None:
    """Codex P2 on #1145: the reset released the claim, then its write failed.

    The board still shows IN_PROGRESS, but nobody holds the card, so it would
    never be offered again and the cards behind it would wait forever.
    """
    state = _refresh_state({"w"})

    again = await task_module.reapply_pending_verifier_resets(state)

    assert (again, state.project_tasks[2].status) == (["w"], TaskStatus.TODO)


@pytest.mark.asyncio
async def test_a_reset_that_ended_since_the_snapshot_is_not_reapplied() -> None:
    """Codex P2 on #1145: Y2 was claimed and closed while the loop wrote Y.

    The loop rechecks each card's record under its close lock, so a card
    whose void ended since the snapshot keeps its fresh verdict.
    """
    state = _refresh_state({"y", "y2"})
    state.assignment_persistence.reset_is_pending = AsyncMock(
        side_effect=lambda card_id: card_id == "y"
    )

    again = await task_module.reapply_pending_verifier_resets(state)

    assert (again, state.project_tasks[1].status) == (["y"], TaskStatus.DONE)


@pytest.mark.asyncio
async def test_a_card_being_closed_is_skipped_without_waiting() -> None:
    """A refresh never waits on a close in flight; the next refresh retries."""
    state = _refresh_state({"y"})
    lock = task_module._close_lock("y")
    await lock.acquire()

    again = await asyncio.wait_for(
        task_module.reapply_pending_verifier_resets(state), timeout=1.0
    )
    lock.release()

    assert (again, state.project_tasks[0].status) == ([], TaskStatus.DONE)


@pytest.mark.asyncio
async def test_the_board_refresh_reapplies_pending_resets() -> None:
    """``refresh_project_state`` calls the re-apply after loading the board."""
    from src.marcus_mcp.server import MarcusServer

    server = Mock()
    server.kanban_client = Mock()
    server.kanban_client.get_all_tasks = AsyncMock(return_value=[])
    server.project_tasks = []
    server._subtasks_migrated = False
    server.subtask_manager = None
    with patch(
        "src.marcus_mcp.tools.task.reapply_pending_verifier_resets",
        new=AsyncMock(return_value=[]),
    ) as reapply:
        await MarcusServer.refresh_project_state(server)

    reapply.assert_awaited_once_with(server)
