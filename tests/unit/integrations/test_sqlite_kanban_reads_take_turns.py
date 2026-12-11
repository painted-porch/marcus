"""
Unit tests for how many whole-board reads the SQLite board runs at once (#1098).

Every pull reads the whole board in a worker thread. The statement that
fetches the rows gives up Python's interpreter lock for each row and has to
win it back. One read alone wins it back at once; ten at once fight for it 337
times each, and a read that takes a millisecond alone took a third of a second.
With ten agents the server spent six times the processor time of one agent on
the same work.

Whole-board reads now take turns. These tests start several at once and check
that no two are in a worker thread together, that a read of one card does not
wait behind them, and that a caller still gets what it always got.
"""

import asyncio
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List

import pytest

from src.core.models import TaskStatus
from src.integrations.providers.sqlite_kanban import SQLiteKanban

pytestmark = pytest.mark.unit


def _board_at(tmp_path: Path) -> SQLiteKanban:
    """Build a board on a temporary database, not yet connected."""
    return SQLiteKanban(
        {
            "db_path": str(tmp_path / "kanban.db"),
            "project_name": "Turns",
            "attachments_dir": str(tmp_path / "attachments"),
        }
    )


@pytest.fixture
async def board(tmp_path: Path) -> SQLiteKanban:
    """Create a connected board holding four cards."""
    kanban = _board_at(tmp_path)
    await kanban.connect()
    for n in range(4):
        await kanban.create_task({"id": f"card-{n}", "name": f"Card {n}"})
    yield kanban  # type: ignore[misc]
    await kanban.disconnect()


def _watch(board: SQLiteKanban, hold: float = 0.005) -> Dict[str, int]:
    """Record how many pieces of database work are in worker threads at once.

    Each piece is held for ``hold`` seconds so that work started together
    overlaps unless something makes it take turns.

    Returns
    -------
    Dict[str, int]
        ``most`` is the largest number seen in worker threads together.
    """
    seen = {"now": 0, "most": 0}
    guard = threading.Lock()
    original = board._with_connection

    def watched(fn: Callable[[Any], Any]) -> Any:
        with guard:
            seen["now"] += 1
            seen["most"] = max(seen["most"], seen["now"])
        try:
            time.sleep(hold)
            return original(fn)
        finally:
            with guard:
                seen["now"] -= 1

    board._with_connection = watched  # type: ignore[method-assign]
    return seen


class TestWholeBoardReadsTakeTurns:
    """Reads of many cards are never in worker threads together."""

    @pytest.mark.asyncio
    async def test_whole_board_reads_asked_for_at_once_run_one_at_a_time(
        self, board: SQLiteKanban
    ) -> None:
        """Six reads started together never overlap."""
        seen = _watch(board)

        await asyncio.gather(*(board.get_all_tasks() for _ in range(6)))

        assert seen["most"] == 1

    @pytest.mark.asyncio
    async def test_reads_of_the_available_cards_take_the_same_turns(
        self, board: SQLiteKanban
    ) -> None:
        """The other read of many cards queues with the whole-board read."""
        seen = _watch(board)

        await asyncio.gather(
            board.get_all_tasks(),
            board.get_available_tasks(),
            board.get_all_tasks(),
            board.get_available_tasks(),
        )

        assert seen["most"] == 1

    @pytest.mark.asyncio
    async def test_a_read_that_fails_gives_up_its_turn(
        self, board: SQLiteKanban
    ) -> None:
        """An error in one read does not leave the next one waiting for ever."""
        original = board._with_connection
        calls = [0]

        def fail_once(fn: Callable[[Any], Any]) -> Any:
            calls[0] += 1
            if calls[0] == 1:
                raise RuntimeError("database is locked")
            return original(fn)

        board._with_connection = fail_once  # type: ignore[method-assign]

        with pytest.raises(RuntimeError, match="database is locked"):
            await board.get_all_tasks()
        cards = await asyncio.wait_for(board.get_all_tasks(), timeout=5)

        assert len(cards) == 4


class TestAOneCardReadDoesNotWait:
    """Short reads are not queued behind long ones."""

    @pytest.mark.asyncio
    async def test_a_card_is_read_by_id_while_a_whole_board_read_is_running(
        self, board: SQLiteKanban
    ) -> None:
        """The one-card read finishes before the whole-board read is let go."""
        release = threading.Event()
        original = board._with_connection
        first = [True]

        def hold_the_first(fn: Callable[[Any], Any]) -> Any:
            if first[0]:
                first[0] = False
                release.wait(timeout=5)
            return original(fn)

        board._with_connection = hold_the_first  # type: ignore[method-assign]
        whole = asyncio.ensure_future(board.get_all_tasks())
        await asyncio.sleep(0.01)  # the whole-board read is now in its thread

        try:
            one = await asyncio.wait_for(board.get_task_by_id("card-1"), timeout=2)
            still_running = not whole.done()
        finally:
            release.set()
        await whole

        assert one is not None and one.id == "card-1"
        assert still_running


class TestWhatACallerGetsIsUnchanged:
    """Taking turns changes when a read runs, not what it returns."""

    @pytest.mark.asyncio
    async def test_every_caller_gets_its_own_cards(self, board: SQLiteKanban) -> None:
        """Two reads started together return equal cards that are not shared."""
        first, second = await asyncio.gather(
            board.get_all_tasks(), board.get_all_tasks()
        )

        assert [c.id for c in first] == [c.id for c in second]
        assert first is not second
        assert all(a is not b for a, b in zip(first, second))

    @pytest.mark.asyncio
    async def test_a_read_asked_for_after_a_write_sees_the_write(
        self, board: SQLiteKanban
    ) -> None:
        """A read that queues behind others still begins after it was asked."""
        _watch(board)
        earlier: List[Any] = [
            asyncio.ensure_future(board.get_all_tasks()) for _ in range(3)
        ]

        await board.update_task("card-2", {"status": TaskStatus.DONE})
        after = await board.get_all_tasks()
        await asyncio.gather(*earlier)

        assert {c.id: c.status for c in after}["card-2"] == TaskStatus.DONE


class TestMoreThanOneEventLoop:
    """A board object outlives an event loop in tests and in tools."""

    def test_the_board_takes_turns_in_a_second_event_loop_too(
        self, tmp_path: Path
    ) -> None:
        """Reads that queue in one loop do not break reads that queue in the next."""
        kanban = _board_at(tmp_path)

        async def read_three_at_once() -> int:
            await kanban.connect()
            seen = _watch(kanban)
            await asyncio.gather(*(kanban.get_all_tasks() for _ in range(3)))
            return seen["most"]

        assert asyncio.run(read_three_at_once()) == 1
        assert asyncio.run(read_three_at_once()) == 1
