"""
Unit tests: a silent agent's card goes back on its own project's board.

One server keeps the claims of every project, and its lease manager holds the
board of one. Recovery wrote to that one: with each project in a file of its
own, the card of another project stayed in progress under the dead agent, its
claim was dropped, and nothing looked at it again (issue #1174).
"""

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, AsyncIterator, Dict, Optional, Tuple
from unittest.mock import AsyncMock, Mock

import pytest

from src.core.assignment_lease import AssignmentLease, AssignmentLeaseManager
from src.core.models import RecoveryInfo, TaskStatus
from src.integrations.providers.sqlite_kanban import SQLiteKanban

pytestmark = pytest.mark.unit

NOW = datetime.now(timezone.utc)


def _lease(project_id: Optional[str] = "xray") -> AssignmentLease:
    """A claim on project xray's card whose agent has been silent for hours."""
    return AssignmentLease(
        task_id="card",
        agent_id="silent",
        assigned_at=NOW - timedelta(hours=3),
        lease_expires=NOW - timedelta(hours=1),
        last_renewed=NOW - timedelta(hours=3),
        renewal_count=0,
        project_id=project_id,
    )


@pytest.fixture
async def boards(tmp_path: Path) -> AsyncIterator[Dict[str, SQLiteKanban]]:
    """Two projects, each with its board in a file of its own."""
    made: Dict[str, SQLiteKanban] = {}
    for name in ("alpha", "xray"):
        made[name] = SQLiteKanban(
            {"db_path": str(tmp_path / f"{name}.db"), "project_name": name}
        )
        await made[name].connect()
        made[name].project_id = name
    await made["xray"].create_task({"id": "card", "name": "Card"})
    await made["xray"].update_task(
        "card", {"status": TaskStatus.IN_PROGRESS, "assigned_to": "silent"}
    )
    yield made
    for board in made.values():
        await board.disconnect()


def _manager(boards: Dict[str, Any], **options: Any) -> AssignmentLeaseManager:
    """A manager while project alpha is the one that is open."""

    async def board_of(project_id: str) -> Any:
        return boards.get(project_id)

    manager = AssignmentLeaseManager(
        boards["alpha"],
        Mock(remove_assignment=AsyncMock()),
        project_client_resolver=board_of,
        **options,
    )
    manager.active_leases["card"] = _lease()
    return manager


async def _card(board: SQLiteKanban) -> Tuple[Any, ...]:
    card = await board.get_task_by_id("card")
    assert card is not None
    return card.status, card.assigned_to


async def test_the_card_is_free_again_on_its_own_board(
    boards: Dict[str, SQLiteKanban],
) -> None:
    """Somebody else can take it, and is told what was done."""
    manager = _manager(boards)

    assert await manager.recover_expired_lease(manager.active_leases["card"])

    card = await boards["xray"].get_task_by_id("card")
    assert await _card(boards["xray"]) == (TaskStatus.TODO, None)
    assert isinstance(getattr(card, "recovery_info", None), RecoveryInfo)
    assert manager.active_leases == {}


async def test_what_happened_is_written_on_its_own_board(
    boards: Dict[str, SQLiteKanban], monkeypatch: pytest.MonkeyPatch
) -> None:
    """And nothing on the board of the project that is open."""
    said = {name: AsyncMock(return_value=True) for name in boards}
    for name, board in boards.items():
        monkeypatch.setattr(board, "add_comment", said[name])

    manager = _manager(boards)
    await manager.recover_expired_lease(manager.active_leases["card"])

    assert said["xray"].await_count == 1
    assert said["alpha"].await_count == 0


async def test_the_reason_a_card_was_sent_back_is_read_there_too(
    boards: Dict[str, SQLiteKanban],
) -> None:
    """A card that was sent back keeps its count when it changes hands."""
    before = RecoveryInfo(
        recovered_at=NOW,
        recovered_from_agent="first",
        previous_progress=100,
        time_spent_minutes=1.0,
        recovery_reason="redo_requested",
        instructions="Again.",
        redo_reason="the date is wrong",
        redo_count=2,
    )
    await boards["xray"].update_task("card", {"recovery_info": before})

    manager = _manager(boards)
    await manager.recover_expired_lease(manager.active_leases["card"])

    card = await boards["xray"].get_task_by_id("card")
    assert card is not None and card.recovery_info is not None
    assert card.recovery_info.redo_count == 2


async def test_a_card_that_silences_every_agent_is_blocked_there(
    boards: Dict[str, SQLiteKanban],
) -> None:
    """The third silent agent in a row stops it."""
    manager = _manager(boards, max_silent_recoveries=1)

    assert await manager.recover_expired_lease(manager.active_leases["card"])

    assert await _card(boards["xray"]) == (TaskStatus.BLOCKED, None)


@pytest.mark.parametrize("silent_limit", [1, 3])
async def test_a_board_that_cannot_be_written_keeps_the_claim(
    boards: Dict[str, SQLiteKanban],
    monkeypatch: pytest.MonkeyPatch,
    silent_limit: int,
) -> None:
    """It is tried again. Without the claim nothing would look at the card."""
    manager = _manager(boards, max_silent_recoveries=silent_limit)
    write = boards["xray"].update_task
    monkeypatch.setattr(
        boards["xray"], "update_task", AsyncMock(side_effect=OSError("disk"))
    )
    lease = manager.active_leases["card"]
    first = await manager.recover_expired_lease(lease)
    kept = manager.active_leases.get("card") is lease
    removed = manager.assignment_persistence.remove_assignment.await_count  # type: ignore[attr-defined]  # noqa: E501
    monkeypatch.setattr(boards["xray"], "update_task", write)
    second = await manager.recover_expired_lease(lease)

    assert (first, kept, removed, second) == (False, True, 0, True)
    assert manager.active_leases == {}
    # The failed try is not counted as a second silent agent.
    expected = TaskStatus.BLOCKED if silent_limit == 1 else TaskStatus.TODO
    assert (await _card(boards["xray"]))[0] is expected
    assert manager._silent_recovery_streaks.get("card", 0) == (silent_limit == 3)


async def test_a_project_nobody_can_find_keeps_the_claim(
    boards: Dict[str, SQLiteKanban],
) -> None:
    """Its card is on no board that is at hand."""
    manager = _manager({"alpha": boards["alpha"]})

    assert not await manager.recover_expired_lease(manager.active_leases["card"])
    assert "card" in manager.active_leases


async def test_a_card_that_is_gone_leaves_no_claim_behind(
    boards: Dict[str, SQLiteKanban],
) -> None:
    """Somebody deleted it: there is nothing to give back."""
    manager = _manager(boards)
    manager.active_leases["gone"] = manager.active_leases.pop("card")
    manager.active_leases["gone"].task_id = "gone"

    assert await manager.recover_expired_lease(manager.active_leases["gone"])
    assert manager.active_leases == {}


async def test_a_card_that_was_claimed_again_is_left_alone(
    boards: Dict[str, SQLiteKanban],
) -> None:
    """The list of ended claims is made before the cards are taken back."""
    manager = _manager(boards)
    old, new = manager.active_leases["card"], _lease()
    new.agent_id = "next"
    manager.active_leases["card"] = new
    await boards["xray"].update_task("card", {"assigned_to": "next"})

    assert not await manager.recover_expired_lease(old)
    assert await _card(boards["xray"]) == (TaskStatus.IN_PROGRESS, "next")
    assert manager.active_leases["card"] is new


async def test_a_claim_without_a_project_is_the_open_ones(
    boards: Dict[str, SQLiteKanban],
) -> None:
    """Claims from before projects were noted have none."""
    manager = _manager({"alpha": boards["xray"]})
    manager.active_leases["card"] = _lease(project_id=None)

    assert await manager.recover_expired_lease(manager.active_leases["card"])
    assert await _card(boards["xray"]) == (TaskStatus.TODO, None)
