"""
Unit tests for how many thread hand-offs the SQLite board makes (issue #1086).

SQLite calls block, so the board hands them to a worker thread. It did that
once to fetch the rows of a read and then once more for every card, to fetch
that card's labels and dependencies on a connection opened for the purpose:
a pull on a 241-card board made 263 hand-offs. One read is one piece of
blocking work, and is now handed over once.
"""

import sqlite3
from pathlib import Path
from typing import Any, Callable, Dict, List

import pytest

from src.core.models import TaskStatus
from src.integrations.providers.sqlite_kanban import SQLiteKanban

pytestmark = pytest.mark.unit


@pytest.fixture
async def board(tmp_path: Path) -> SQLiteKanban:
    """Create a connected board in a temporary database."""
    kanban = SQLiteKanban(
        {
            "db_path": str(tmp_path / "kanban.db"),
            "project_name": "Hand-offs",
            "attachments_dir": str(tmp_path / "attachments"),
        }
    )
    await kanban.connect()
    yield kanban  # type: ignore[misc]
    await kanban.disconnect()


async def _seed(board: SQLiteKanban, cards: int, **fields: Any) -> List[str]:
    """Put ``cards`` cards on the board and return their ids."""
    ids = []
    for n in range(cards):
        data: Dict[str, Any] = {"id": f"card-{n:04d}", "name": f"Card {n}"}
        data.update(fields)
        ids.append((await board.create_task(data)).id)
    return ids


def _count_handoffs(board: SQLiteKanban) -> List[int]:
    """Count the board's hand-offs from now on; the count is ``[0]``."""
    count = [0]
    original = board._run_in_executor

    async def counting(fn: Callable[[], Any]) -> Any:
        count[0] += 1
        return await original(fn)

    board._run_in_executor = counting  # type: ignore[method-assign]
    return count


class TestOneHandOffPerRead:
    """A read is handed to a worker thread once, however many cards it returns."""

    @pytest.mark.asyncio
    async def test_reading_the_whole_board_is_one_hand_off(
        self, board: SQLiteKanban
    ) -> None:
        """Thirty cards used to cost thirty-one."""
        await _seed(board, 30, labels=["a"])
        handoffs = _count_handoffs(board)

        await board.get_all_tasks()

        assert handoffs[0] == 1

    @pytest.mark.asyncio
    async def test_reading_the_available_cards_is_one_hand_off(
        self, board: SQLiteKanban
    ) -> None:
        """The pull's other read is handed over once too."""
        await _seed(board, 30)
        handoffs = _count_handoffs(board)

        await board.get_available_tasks()

        assert handoffs[0] == 1

    @pytest.mark.asyncio
    async def test_reading_one_card_is_one_hand_off(self, board: SQLiteKanban) -> None:
        """It used to be two: the row, then its labels and dependencies."""
        await _seed(board, 3, labels=["a"])
        handoffs = _count_handoffs(board)

        await board.get_task_by_id("card-0001")

        assert handoffs[0] == 1


class TestTheCardsAreTheSame:
    """What a read returns does not change with how it is fetched."""

    @pytest.mark.asyncio
    async def test_each_card_gets_its_own_labels(self, board: SQLiteKanban) -> None:
        """Labels are not mixed up between cards read together."""
        await board.create_task({"id": "x", "name": "X", "labels": ["red", "blue"]})
        await board.create_task({"id": "y", "name": "Y", "labels": ["green"]})

        cards = {card.id: card for card in await board.get_all_tasks()}

        assert (sorted(cards["x"].labels), cards["y"].labels) == (
            ["blue", "red"],
            ["green"],
        )

    @pytest.mark.asyncio
    async def test_each_card_gets_its_own_dependencies(
        self, board: SQLiteKanban
    ) -> None:
        """Dependencies are not mixed up either."""
        await board.create_task({"id": "a", "name": "A"})
        await board.create_task({"id": "b", "name": "B", "dependencies": ["a"]})

        cards = {card.id: card for card in await board.get_all_tasks()}

        assert (cards["a"].dependencies, cards["b"].dependencies) == ([], ["a"])

    @pytest.mark.asyncio
    async def test_labels_come_back_in_the_order_a_per_card_query_gives(
        self, board: SQLiteKanban
    ) -> None:
        """The order of a card's labels is what it was before the change.

        Before, each card's labels came from its own query; the test runs
        that query and compares.
        """
        await board.create_task(
            {"id": "x", "name": "X", "labels": ["zeta", "alpha", "mid"]}
        )
        with sqlite3.connect(board.db_path) as conn:
            per_card = [
                row[0]
                for row in conn.execute(
                    "SELECT label FROM task_labels WHERE task_id = ?", ("x",)
                )
            ]

        card = await board.get_task_by_id("x")

        assert card is not None and card.labels == per_card

    @pytest.mark.asyncio
    async def test_a_board_larger_than_one_query_batch_is_read_whole(
        self, board: SQLiteKanban
    ) -> None:
        """Labels are fetched in batches of ids; every card still gets its own."""
        ids = await _seed(board, 620, labels=["load"])

        cards = await board.get_all_tasks()

        assert (
            len(cards),
            all(card.labels == ["load"] for card in cards),
        ) == (len(ids), True)

    @pytest.mark.asyncio
    async def test_a_card_with_no_labels_or_dependencies_gets_empty_lists(
        self, board: SQLiteKanban
    ) -> None:
        """Nothing in the relation tables means empty lists, not missing fields."""
        await board.create_task({"id": "bare", "name": "Bare"})

        card = await board.get_task_by_id("bare")

        assert card is not None and (card.labels, card.dependencies) == ([], [])

    @pytest.mark.asyncio
    async def test_a_missing_card_is_none(self, board: SQLiteKanban) -> None:
        """Asking for a card that is not there still answers None."""
        assert await board.get_task_by_id("nowhere") is None

    @pytest.mark.asyncio
    async def test_available_cards_are_the_unassigned_todo_ones(
        self, board: SQLiteKanban
    ) -> None:
        """The filter of the read is untouched."""
        await board.create_task({"id": "free", "name": "Free"})
        await board.create_task({"id": "taken", "name": "Taken", "assigned_to": "a"})
        await board.create_task({"id": "done", "name": "Done", "status": "done"})

        cards = await board.get_available_tasks()

        assert [(c.id, c.status) for c in cards] == [("free", TaskStatus.TODO)]
