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


def _failing_board(state: Mock, refuses: set, times: int = 10**6) -> List[tuple]:
    """Make the board refuse writes to ``refuses`` the first ``times`` tries."""
    written: List[tuple] = []
    failures = {"left": times}

    async def update_task(card_id: str, data: dict) -> None:
        if card_id in refuses and failures["left"] > 0:
            failures["left"] -= 1
            raise ConnectionError(f"board refused {card_id}")
        written.append((card_id, dict(data)))

    state.kanban_client.update_task = AsyncMock(side_effect=update_task)
    return written


@pytest.fixture
def _no_retry_pause(monkeypatch: pytest.MonkeyPatch) -> None:
    """Retry the board at once, so the tests stay fast."""
    monkeypatch.setattr(task_module, "_VERIFIER_RESET_WRITE_DELAYS", (0.0, 0.0, 0.0))


@pytest.mark.asyncio
@pytest.mark.usefixtures("_no_retry_pause")
async def test_a_board_that_refuses_a_reset_refuses_the_redo() -> None:
    """Codex P2s on #1145: the reset is all or nothing on the board.

    Y2's write keeps failing, so the redo is refused as retryable, before
    anything else changes: X is still done, the checker still holds Y, and
    nothing is voided.
    """
    cards, state = _board()
    _failing_board(state, {"y2"})

    reply = await _redo(state)

    assert (
        reply.get("error"),
        reply.get("retryable"),
        cards["x"].status,
        "checker" in state.agent_tasks,
        state.assignment_persistence.void_claims_on.await_count,
    ) == ("board_write_failed", True, TaskStatus.DONE, True, 0)


@pytest.mark.asyncio
@pytest.mark.usefixtures("_no_retry_pause")
async def test_a_reset_already_written_is_rolled_back_when_another_fails() -> None:
    """Y was written TODO before Y2 failed; Y goes back to what it was."""
    _, state = _board()
    written = _failing_board(state, {"y2"})

    await _redo(state)

    assert written[-1] == (
        "y",
        {"status": TaskStatus.IN_PROGRESS, "assigned_to": "checker"},
    )


@pytest.mark.asyncio
@pytest.mark.usefixtures("_no_retry_pause")
async def test_a_board_that_fails_once_is_retried() -> None:
    """A transient refusal does not fail the redo."""
    cards, state = _board()
    _failing_board(state, {"y"}, times=1)

    reply = await _redo(state)

    assert (reply["success"], cards["y"].status) == (True, TaskStatus.TODO)


@pytest.mark.asyncio
async def test_the_verifiers_are_written_before_the_redone_card() -> None:
    """X changes only once every verifier's reset is on the board."""
    _, state = _board()

    await _redo(state)

    order = [c.args[0] for c in state.kanban_client.update_task.await_args_list]
    assert order.index("x") > max(order.index("y"), order.index("y2"))


@pytest.mark.asyncio
async def test_a_board_that_updates_the_cards_in_memory_still_releases_the_claim() -> (
    None
):
    """The sqlite board updates the card objects it holds when it writes.

    The live check caught this: the reset read the holder after writing the
    board, saw nobody, and left the checker's claim in place, so its stale
    verdict was accepted.
    """
    cards, state = _board()

    async def update_task(card_id: str, data: dict) -> None:
        card = cards.get(card_id)
        if card is not None:
            card.status = data.get("status", card.status)
            card.assigned_to = data.get("assigned_to", card.assigned_to)

    state.kanban_client.update_task = AsyncMock(side_effect=update_task)

    await _redo(state)

    assert "checker" not in state.agent_tasks


@pytest.mark.asyncio
async def test_the_redo_holds_the_verifiers_until_the_redone_card_is_back() -> None:
    """Codex P2s on #1145: no claim of Y can commit while X still reads done.

    The redo holds every verifier's close lock from before the reset until X
    is back on the board; a claim of a verifier takes the same lock.
    """
    _, state = _board()
    held_at: dict = {}

    def both_held() -> bool:
        return all(task_module._close_lock(c).locked() for c in ("y", "y2"))

    async def add_comment(card_id: str, text: str) -> None:
        held_at[card_id] = both_held()

    async def update_task(card_id: str, data: dict) -> None:
        if card_id == "x":
            held_at["x-write"] = both_held()

    state.kanban_client.add_comment = AsyncMock(side_effect=add_comment)
    state.kanban_client.update_task = AsyncMock(side_effect=update_task)

    await _redo(state)

    assert (held_at, both_held()) == (
        {"y": True, "y2": True, "x-write": True, "x": True},
        False,
    )


def _claim_state(x_status: TaskStatus) -> tuple[Mock, Task]:
    """A board where an agent has chosen Y, which checks X."""
    cards, state = _board()
    cards["x"].status = x_status
    cards["y"].status, cards["y"].assigned_to = TaskStatus.TODO, None
    return state, cards["y"]


@pytest.mark.asyncio
async def test_a_verifier_whose_work_is_done_may_be_claimed() -> None:
    """The claim holds Y's close lock while it commits."""
    state, y = _claim_state(TaskStatus.DONE)

    allowed, lock = await task_module._hold_verifier_for_claim(state, y)

    assert (allowed, lock is not None and lock.locked()) == (True, True)
    lock.release()


@pytest.mark.asyncio
async def test_a_verifier_whose_work_was_sent_back_is_not_claimed() -> None:
    """Codex P2 on #1145: a claim chosen before the redo rechecks the gate."""
    state, y = _claim_state(TaskStatus.TODO)

    allowed, lock = await task_module._hold_verifier_for_claim(state, y)

    assert (allowed, lock, task_module._close_lock("y").locked()) == (
        False,
        None,
        False,
    )


@pytest.mark.asyncio
async def test_a_claim_waits_for_a_redo_and_then_sees_the_work_sent_back() -> None:
    """The claim waits on Y's lock while the redo holds it, then refuses."""
    state, y = _claim_state(TaskStatus.DONE)
    lock = task_module._close_lock("y")
    await lock.acquire()
    claim = asyncio.create_task(task_module._hold_verifier_for_claim(state, y))
    for _ in range(50):
        await asyncio.sleep(0)
    waiting = claim.done()
    next(c for c in state.project_tasks if c.id == "x").status = TaskStatus.TODO
    lock.release()

    assert (waiting, await claim) == (False, (False, None))


@pytest.mark.asyncio
async def test_a_card_that_checks_nothing_is_claimed_without_the_lock() -> None:
    """Every other claim on the hot path is unchanged."""
    _, state = _board()
    z = _card("z2", "ship", TaskStatus.TODO, None, ["x"])

    assert await task_module._hold_verifier_for_claim(state, z) == (True, None)


@pytest.mark.asyncio
async def test_a_card_another_agent_is_being_assigned_keeps_its_mark() -> None:
    """The redo removes only the reservations it made."""
    _, state = _board()
    state.tasks_being_assigned.add("doc")

    await _redo(state)

    assert state.tasks_being_assigned == {"doc"}


@pytest.mark.asyncio
async def test_a_claims_recheck_reads_the_board_not_a_stale_object() -> None:
    """Codex P2 on #1145: a refresh may swap in an object that still says done.

    In memory X reads done; the board, which the redo wrote under the lock,
    says TODO. The board decides.
    """
    state, y = _claim_state(TaskStatus.DONE)
    on_board = {"x": _card("x", "build", TaskStatus.TODO, None)}
    state.kanban_client.get_task_by_id = AsyncMock(
        side_effect=lambda card_id: on_board.get(card_id)
    )

    allowed, lock = await task_module._hold_verifier_for_claim(state, y)

    assert (allowed, lock, task_module._close_lock("y").locked()) == (
        False,
        None,
        False,
    )


@pytest.mark.asyncio
async def test_a_claim_whose_board_read_fails_lets_go_of_the_lock() -> None:
    """Codex P2 on #1145: nothing after the acquire may strand the lock."""
    state, y = _claim_state(TaskStatus.DONE)
    state.kanban_client.get_task_by_id = AsyncMock(side_effect=ConnectionError("x"))

    with pytest.raises(ConnectionError):
        await task_module._hold_verifier_for_claim(state, y)

    assert task_module._close_lock("y").locked() is False


@pytest.mark.asyncio
async def test_a_cancelled_redo_lets_go_of_the_locks_it_took() -> None:
    """Codex P2 on #1145: cancelled while waiting for Y2, it releases Y."""
    _, state = _board()
    y2 = task_module._close_lock("y2")
    await y2.acquire()
    redo = asyncio.create_task(_redo(state))
    for _ in range(50):
        await asyncio.sleep(0)
    held_while_waiting = task_module._close_lock("y").locked()
    redo.cancel()
    with pytest.raises(asyncio.CancelledError):
        await redo
    y2.release()

    assert (held_while_waiting, task_module._close_lock("y").locked()) == (
        True,
        False,
    )


@pytest.mark.asyncio
@pytest.mark.usefixtures("_no_retry_pause")
async def test_a_refused_write_of_the_redone_card_rolls_back_its_verifiers() -> None:
    """Codex P2 on #1145: X's own board write is part of the same transaction.

    The board refuses X after Y and Y2 were written: both go back to what
    they were and the redo is refused, so no claim can find X done while its
    verifiers are reset.
    """
    _, state = _board()
    written = _failing_board(state, {"x"})

    reply = await _redo(state)

    last = {card_id: data for card_id, data in written}
    assert (reply.get("error"), last["y"]["status"], last["y2"]["status"]) == (
        "board_write_failed",
        TaskStatus.IN_PROGRESS,
        TaskStatus.DONE,
    )


@pytest.mark.asyncio
@pytest.mark.usefixtures("_no_retry_pause")
async def test_with_no_verifier_type_a_refused_write_of_the_card_is_as_before() -> None:
    """A project that declares no verifier keeps today's best-effort write."""
    _, state = _board(declared=False)
    _failing_board(state, {"x"})

    reply = await _redo(state)

    assert reply["success"] is True


@pytest.mark.asyncio
async def test_a_verifier_memory_shows_todo_but_someone_holds_is_reset() -> None:
    """Codex P2 on #1145: a refresh left a stale TODO object for a held card.

    The board says in progress and the checker holds Y; the redo decides
    from those, resets Y and releases the claim.
    """
    cards, state = _board()
    cards["y"].status, cards["y"].assigned_to = TaskStatus.TODO, None
    on_board = {"y": _card("y", "check", TaskStatus.IN_PROGRESS, "checker", ["x"])}
    state.kanban_client.get_task_by_id = AsyncMock(
        side_effect=lambda card_id: on_board.get(card_id)
    )

    reply = await _redo(state)

    assert (reply["verifiers_reset"], "checker" in state.agent_tasks) == (
        ["y", "y2"],
        False,
    )


@pytest.mark.asyncio
async def test_a_verifier_held_only_by_a_lease_is_released() -> None:
    """Ownership comes from the live records, whatever any card object says."""
    cards, state = _board()
    cards["y"].status, cards["y"].assigned_to = TaskStatus.TODO, None
    state.agent_tasks["checker"] = Mock(task_id="w")
    state.agent_status["checker"].current_tasks = []
    state.lease_manager.active_leases = {"y": Mock(agent_id="checker-b")}

    reply = await _redo(state)

    assert (
        reply["verifiers_reset"],
        state.lease_manager.release_lease.await_args.args[0],
    ) == (["y", "y2"], "y")


@pytest.mark.asyncio
async def test_a_verifier_that_names_its_work_by_design_slug_is_reset() -> None:
    """Codex P2 on #1145: dependencies may name a design card by its slug."""
    cards, state = _board()
    x = cards["x"]
    x.name, x.labels = "Design the parser", ["design", "architecture", "parser"]
    cards["y"].dependencies = ["design_parser"]

    reply = await _redo(state)

    assert reply["verifiers_reset"] == ["y", "y2"]


@pytest.mark.asyncio
async def test_a_redo_cancelled_mid_write_rolls_the_board_back() -> None:
    """Codex P2 on #1145: cancellation takes the rollback path too.

    Y is written TODO, then the redo is cancelled while Y2's write waits.
    Y goes back to what it was, and the checker still holds it.
    """
    _, state = _board()
    written: List[tuple] = []
    stuck = asyncio.Event()

    async def update_task(card_id: str, data: dict) -> None:
        if card_id == "y2" and data.get("status") == TaskStatus.TODO:
            await stuck.wait()
        written.append((card_id, dict(data)))

    state.kanban_client.update_task = AsyncMock(side_effect=update_task)
    redo = asyncio.create_task(_redo(state))
    for _ in range(50):
        await asyncio.sleep(0)
    redo.cancel()
    with pytest.raises(asyncio.CancelledError):
        await redo

    assert (written[-1], "checker" in state.agent_tasks) == (
        ("y", {"status": TaskStatus.IN_PROGRESS, "assigned_to": "checker"}),
        True,
    )


@pytest.mark.asyncio
async def test_a_progress_report_waiting_on_a_redo_does_not_undo_it() -> None:
    """Codex P2 on #1145: an in-progress report on Y waits for a redo of X.

    The redo holds Y's lock and releases the checker's claim; the report,
    rechecking ownership once it has the lock, writes nothing.
    """
    state = _closing_state()
    y = _card("y", "check", TaskStatus.IN_PROGRESS, "checker", ["x"])
    state.project_tasks = [y]
    state.project_registry = declaring_registry(DECLARATION, PROJECT)
    state.lease_manager = Mock(active_leases={"y": Mock(agent_id="checker")})
    lock = task_module._close_lock("y")
    await lock.acquire()
    report = asyncio.create_task(
        report_task_progress(
            agent_id="checker",
            task_id="y",
            status="in_progress",
            progress=50,
            message="halfway",
            state=state,
        )
    )
    for _ in range(50):
        await asyncio.sleep(0)
    waited = not report.done()
    # The redo releases the checker's claim and lease while the report waits.
    state.agent_tasks.clear()
    state.lease_manager.active_leases.clear()
    lock.release()
    reply = await report

    assert (
        waited,
        reply.get("status"),
        state.kanban_client.update_task.await_count,
        state.kanban_client.update_task_progress.await_count,
    ) == (True, "lease_recovered", 0, 0)


@pytest.mark.asyncio
async def test_a_progress_report_on_a_card_that_checks_nothing_takes_no_lock() -> None:
    """Every other card's progress reports are unchanged."""
    state = _closing_state()
    lock = task_module._close_lock("y")
    await lock.acquire()

    await asyncio.wait_for(
        report_task_progress(
            agent_id="checker",
            task_id="y",
            status="in_progress",
            progress=50,
            message="halfway",
            state=state,
        ),
        timeout=1.0,
    )
    lock.release()


_STATUS_TOOLS = [
    (
        "report_blocker",
        lambda state: task_module.report_blocker(
            agent_id="checker",
            task_id="y",
            blocker_description="stuck",
            severity="medium",
            state=state,
            skip_ai_analysis=True,
        ),
    ),
    (
        "request_task_decline",
        lambda state: task_module.request_task_decline(
            agent_id="checker", task_id="y", reason="cannot verify", state=state
        ),
    ),
    (
        "request_task_park",
        lambda state: task_module.request_task_park(
            agent_id="checker",
            task_id="y",
            reason="no database",
            operator_action="start it",
            state=state,
        ),
    ),
    (
        "unassign_task",
        lambda state: task_module.unassign_task(
            task_id="y", agent_id="checker", state=state
        ),
    ),
]


@pytest.mark.asyncio
@pytest.mark.parametrize("name,call", _STATUS_TOOLS, ids=[n for n, _ in _STATUS_TOOLS])
async def test_every_status_write_on_a_verifier_waits_for_a_redo(
    name: str, call: Any
) -> None:
    """Codex P2 on #1145: each tool that writes a verifier's status serializes.

    While a redo holds Y's lock, the tool does not start; once released, it
    runs to its end.
    """
    _, state = _board()
    lock = task_module._close_lock("y")
    await lock.acquire()
    running = asyncio.create_task(call(state))
    for _ in range(50):
        await asyncio.sleep(0)
    waited = not running.done()
    lock.release()
    try:
        await asyncio.wait_for(running, timeout=2.0)
    except asyncio.TimeoutError:
        raise
    except Exception:  # noqa: BLE001 - the mock board may refuse; only order matters
        pass

    assert waited is True


@pytest.mark.asyncio
@pytest.mark.usefixtures("_no_retry_pause")
async def test_a_board_that_keeps_the_old_status_refuses_the_redo() -> None:
    """Codex P2 on #1145: a provider may accept a write and keep the status.

    Linear's update_task ignores TODO. The card it returns still says in
    progress, so the reset is not on the board, and the redo is refused.
    """
    cards, state = _board()

    async def update_task(card_id: str, data: dict) -> Task:
        kept = _card(card_id, cards[card_id].task_type, cards[card_id].status)
        return kept

    state.kanban_client.update_task = AsyncMock(side_effect=update_task)

    reply = await _redo(state)

    assert (reply.get("error"), "checker" in state.agent_tasks) == (
        "board_write_failed",
        True,
    )


@pytest.mark.asyncio
async def test_a_verifier_close_waiting_on_a_redo_writes_nothing() -> None:
    """Codex P2 on #1145: a close takes the lock before validation can write.

    A close's validation may mark the card blocked; on a verifier it waits
    for the redo, then finds its claim voided and writes nothing.
    """
    state = _closing_state()
    state.project_tasks = [
        _card("y", "check", TaskStatus.IN_PROGRESS, "checker", ["x"])
    ]
    state.project_registry = declaring_registry(DECLARATION, PROJECT)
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
    waited = not close.done()
    state.agent_tasks.clear()
    state.assignment_persistence.completion_refused_after_void = AsyncMock(
        return_value=True
    )
    lock.release()
    reply = await close

    assert (
        waited,
        reply.get("error"),
        state.kanban_client.update_task.await_count,
    ) == (True, "claim_voided", 0)


@pytest.mark.asyncio
async def test_a_redo_cancelled_after_the_board_writes_still_releases_the_claim() -> (
    None
):
    """Codex P2 on #1145: once the board holds the reset, the bookkeeping finishes.

    The redo is cancelled while it releases the checker's claim. The claim is
    still released and Y still voided before the locks are let go, and the
    cancellation then goes through.
    """
    _, state = _board()
    gate = asyncio.Event()

    async def slow_remove(agent_id: str) -> None:
        await gate.wait()

    state.assignment_persistence.remove_assignment = AsyncMock(side_effect=slow_remove)
    redo = asyncio.create_task(_redo(state))
    for _ in range(100):
        await asyncio.sleep(0)
    redo.cancel()
    for _ in range(10):
        await asyncio.sleep(0)
    locked_while_finishing = task_module._close_lock("y").locked()
    gate.set()
    with pytest.raises(asyncio.CancelledError):
        await redo

    voided = [
        c.args[0] for c in state.assignment_persistence.void_claims_on.await_args_list
    ]
    assert (
        locked_while_finishing,
        "checker" in state.agent_tasks,
        "y" in voided,
        state.lease_manager.release_lease.await_args.args[0],
        task_module._close_lock("y").locked(),
    ) == (True, False, True, "y", False)


@pytest.mark.asyncio
@pytest.mark.usefixtures("_no_retry_pause")
async def test_a_write_that_landed_and_then_raised_is_rolled_back_too() -> None:
    """Codex P2 on #1145: a provider may change the board, then fail to return.

    Planka moves the card before reading it back. Y2's write lands and then
    raises; Y2 is rolled back as well as Y.
    """
    _, state = _board()
    written: List[tuple] = []

    async def update_task(card_id: str, data: dict) -> None:
        written.append((card_id, dict(data)))
        if card_id == "y2" and data.get("status") == TaskStatus.TODO:
            raise ConnectionError("moved, then the read-back failed")

    state.kanban_client.update_task = AsyncMock(side_effect=update_task)

    reply = await _redo(state)

    last = {card_id: data for card_id, data in written}
    assert (reply.get("error"), last["y2"], last["y"]["status"]) == (
        "board_write_failed",
        {"status": TaskStatus.DONE, "assigned_to": "checker-2"},
        TaskStatus.IN_PROGRESS,
    )


@pytest.mark.asyncio
@pytest.mark.usefixtures("_no_retry_pause")
async def test_a_refused_write_of_the_redone_card_is_rolled_back_itself() -> None:
    """The redone card's own attempted write is restored too."""
    cards, state = _board()
    written: List[tuple] = []

    async def update_task(card_id: str, data: dict) -> None:
        written.append((card_id, dict(data)))
        if card_id == "x" and data.get("status") == TaskStatus.TODO:
            raise ConnectionError("moved, then failed")

    state.kanban_client.update_task = AsyncMock(side_effect=update_task)

    await _redo(state)

    last = {card_id: data for card_id, data in written}
    assert last["x"]["status"] == TaskStatus.DONE


@pytest.mark.asyncio
async def test_a_failing_assignment_store_does_not_stop_the_claim_release() -> None:
    """Codex P2 on #1145: each part of releasing a claim goes ahead alone."""
    _, state = _board()
    state.assignment_persistence.remove_assignment = AsyncMock(
        side_effect=OSError("disk full")
    )

    reply = await _redo(state)

    assert (
        reply["success"],
        state.lease_manager.release_lease.await_args.args[0],
    ) == (True, "y")
