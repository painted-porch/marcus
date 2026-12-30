"""
Unit tests for the note a card carries for its next agent (issue #1216).

A card that was sent back says why, and how often. That was kept in the
server's memory alone, and written over when the card changed hands: a restart
or a builder that gave up lost the reason, and the limit of three redos started
over. The contract suite runs the rest on a real server
(``TestSentBackWorkChangesHands``).
"""

import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import AsyncIterator, Optional
from unittest.mock import AsyncMock, Mock

import pytest

from src.core.assignment_lease import AssignmentLease, AssignmentLeaseManager
from src.core.models import Priority, RecoveryInfo, Task, TaskStatus
from src.integrations.providers.sqlite_kanban import SQLiteKanban
from src.marcus_mcp.server import MarcusServer

pytestmark = pytest.mark.unit

NOW = datetime(2026, 12, 29, tzinfo=timezone.utc)


def _note(redo_count: int = 0, at: datetime = NOW) -> RecoveryInfo:
    """A note, of a redo when a count is given."""
    return RecoveryInfo(
        recovered_at=at,
        recovered_from_agent="builder",
        previous_progress=100,
        time_spent_minutes=0.0,
        recovery_reason="redo_requested" if redo_count else "blocker_repair",
        instructions="What to do next.",
        previous_evidence={"commit": "abc"} if redo_count else None,
        redo_reason="the date is wrong" if redo_count else None,
        requested_by="checker" if redo_count else None,
        redo_count=redo_count,
    )


def _card(note: Optional[RecoveryInfo]) -> Task:
    """A card in progress that carries a note."""
    return Task(
        id="card",
        name="Card",
        description="",
        status=TaskStatus.IN_PROGRESS,
        priority=Priority.MEDIUM,
        assigned_to="builder",
        created_at=NOW,
        updated_at=NOW,
        due_date=None,
        estimated_hours=1.0,
        recovery_info=note,
    )


def test_a_new_note_keeps_the_redo_of_the_one_it_replaces() -> None:
    """The next builder is told both, and the count goes on."""
    note = _note()

    note.keep_the_redo_of(_note(redo_count=2))

    assert (
        note.redo_count,
        note.redo_reason,
        note.requested_by,
        note.previous_evidence,
        note.instructions.startswith("What to do next."),
        "the date is wrong" in note.instructions,
    ) == (2, "the date is wrong", "checker", {"commit": "abc"}, True, True)


@pytest.mark.parametrize("earlier", [None, _note()])
def test_without_a_redo_a_note_stays_as_it_is(earlier: Optional[RecoveryInfo]) -> None:
    """Most cards were never sent back."""
    note = _note()

    note.keep_the_redo_of(earlier)

    assert note == _note()


class TestTheBoardKeepsTheNote:
    """What the board has is still there after a restart."""

    @pytest.fixture
    async def board(self, tmp_path: Path) -> AsyncIterator[SQLiteKanban]:
        """A board with one card."""
        kanban = SQLiteKanban(
            {"db_path": str(tmp_path / "kanban.db"), "project_name": "Notes"}
        )
        await kanban.connect()
        await kanban.create_task({"id": "card", "name": "Card"})
        yield kanban
        await kanban.disconnect()

    async def test_a_note_comes_back_as_it_was_written(
        self, board: SQLiteKanban
    ) -> None:
        """Every field, the times included."""
        await board.update_task("card", {"recovery_info": _note(redo_count=2)})

        card = await board.get_task_by_id("card")

        assert card is not None and card.recovery_info == _note(redo_count=2)

    async def test_a_note_can_be_taken_off(self, board: SQLiteKanban) -> None:
        """A redo the board refused halfway puts back what was there."""
        await board.update_task("card", {"recovery_info": _note(redo_count=1)})
        await board.update_task("card", {"recovery_info": None})

        card = await board.get_task_by_id("card")

        assert card is not None and card.recovery_info is None

    @pytest.mark.parametrize("damaged", ["{", "[]", '{"redo_count": 1}'])
    async def test_a_damaged_note_does_not_hide_the_card(
        self, board: SQLiteKanban, damaged: str
    ) -> None:
        """The card is read without it."""
        with sqlite3.connect(board.db_path) as conn:
            conn.execute("UPDATE tasks SET recovery_info = ?", (damaged,))

        card = await board.get_task_by_id("card")

        assert card is not None and card.recovery_info is None


@pytest.mark.parametrize("in_memory", [True, False])
async def test_a_builder_that_falls_silent_leaves_the_redo_on_the_card(
    in_memory: bool,
) -> None:
    """Also when only the board has the card, as after a restart."""
    card = _card(_note(redo_count=2))
    board = Mock(
        update_task=AsyncMock(),
        add_comment=AsyncMock(),
        get_task_by_id=AsyncMock(return_value=card),
    )
    manager = AssignmentLeaseManager(
        board,
        Mock(remove_assignment=AsyncMock()),
        task_list=[card] if in_memory else [],
    )
    lapsed = AssignmentLease(
        task_id="card",
        agent_id="builder",
        assigned_at=NOW - timedelta(hours=5),
        lease_expires=NOW - timedelta(hours=1),
        last_renewed=NOW - timedelta(hours=5),
    )
    manager.active_leases["card"] = lapsed

    await manager.recover_expired_lease(lapsed)

    note = board.update_task.await_args.args[1]["recovery_info"]
    assert (note.recovery_reason, note.redo_count, "the date" in note.instructions) == (
        "lease_expired",
        2,
        True,
    )


@pytest.mark.parametrize(
    "on_board, kept",
    [
        (None, 1),
        (_note(redo_count=2, at=NOW + timedelta(minutes=1)), 2),
        (_note(redo_count=3, at=NOW - timedelta(minutes=1)), 1),
    ],
    ids=["the board keeps none", "the board's is newer", "a write had failed"],
)
async def test_a_refresh_keeps_the_newer_note(
    on_board: Optional[RecoveryInfo], kept: int
) -> None:
    """The board has it from another project's call, or memory is ahead of it."""
    server = Mock(
        project_tasks=[_card(_note(redo_count=1))],
        subtask_manager=None,
        lease_manager=None,
        project_state=None,
        _subtasks_migrated=True,
    )
    server.kanban_client = Mock(get_all_tasks=AsyncMock(return_value=[_card(on_board)]))

    await MarcusServer.refresh_project_state(server)

    assert server.project_tasks[0].recovery_info.redo_count == kept
