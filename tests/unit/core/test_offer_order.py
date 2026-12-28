"""
Unit tests for the order cards are offered in (issue #1163).

The most urgent card goes first. A card is as urgent as the most urgent
unfinished card that waits for it. Ties go to the card more cards wait for,
then to the oldest.
"""

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import List, Optional

import pytest

from src.core.models import Priority, Task, TaskStatus
from src.core.offer_order import first_to_offer
from tests.utils.pull_boards import card as pull_card
from tests.utils.pull_boards import hand_out

pytestmark = pytest.mark.unit

START = datetime(2026, 12, 23, tzinfo=timezone.utc)


def _card(
    card_id: str,
    priority: Priority = Priority.MEDIUM,
    waits_for: Optional[List[str]] = None,
    status: TaskStatus = TaskStatus.TODO,
    created: datetime = START,
) -> Task:
    """Build a card."""
    return Task(
        id=card_id,
        name=card_id,
        description="",
        status=status,
        priority=priority,
        assigned_to=None,
        created_at=created,
        updated_at=created,
        due_date=None,
        estimated_hours=1.0,
        dependencies=waits_for or [],
        labels=[],
    )


def _first(board: List[Task], *ready: str) -> str:
    """Return the id offered first among ``ready``."""
    chosen = first_to_offer([c for c in board if c.id in ready], board)
    assert chosen is not None
    return chosen.id


class TestPriority:
    """A card's priority decides."""

    @pytest.mark.parametrize(
        "higher,lower",
        [
            (Priority.URGENT, Priority.HIGH),
            (Priority.HIGH, Priority.MEDIUM),
            (Priority.MEDIUM, Priority.LOW),
        ],
    )
    def test_the_more_urgent_card_goes_first(
        self, higher: Priority, lower: Priority
    ) -> None:
        """Each level goes before the one below, though it is newer."""
        board = [_card("old", lower), _card("new", higher)]

        assert _first(board, "old", "new") == "new"

    def test_cards_waiting_for_it_do_not_lift_a_less_urgent_card(self) -> None:
        """Before #1163 one waiting card outweighed the whole range of priority."""
        board = [
            _card("low", Priority.LOW),
            _card("after-1", Priority.LOW, ["low"]),
            _card("after-2", Priority.LOW, ["low"]),
            _card("urgent", Priority.URGENT),
        ]

        assert _first(board, "low", "urgent") == "urgent"


class TestInheritedPriority:
    """A card is as urgent as what waits for it."""

    def test_a_low_card_an_urgent_one_waits_for_goes_first(self) -> None:
        """Otherwise the urgent card would sit behind every medium card."""
        board = [
            _card("medium"),
            _card("low", Priority.LOW),
            _card("urgent", Priority.URGENT, ["low"]),
        ]

        assert _first(board, "medium", "low") == "low"

    def test_it_reaches_through_a_chain(self) -> None:
        """The urgent card is two steps downstream."""
        board = [
            _card("medium"),
            _card("low-1", Priority.LOW),
            _card("low-2", Priority.LOW, ["low-1"]),
            _card("urgent", Priority.URGENT, ["low-2"]),
        ]

        assert _first(board, "medium", "low-1") == "low-1"

    @pytest.mark.parametrize("status", [TaskStatus.DONE, TaskStatus.DECLINED])
    def test_a_finished_card_no_longer_lifts_what_it_waited_for(
        self, status: TaskStatus
    ) -> None:
        """Nothing urgent is waiting any more."""
        board = [
            _card("medium"),
            _card("low", Priority.LOW),
            _card("urgent", Priority.URGENT, ["low"], status),
        ]

        assert _first(board, "medium", "low") == "medium"

    def test_a_design_card_named_by_its_slug_is_lifted(self) -> None:
        """Codex P2 on #1182: the claim gate reads such a name, so this must."""
        design = _card("42", Priority.LOW)
        design.name = "Design Productivity Tools"
        design.labels = ["design", "architecture", "productivity tools"]
        board = [
            _card("medium"),
            design,
            _card("urgent", Priority.URGENT, ["design_productivity_tools"]),
        ]

        assert _first(board, "medium", "42") == "42"

    def test_a_circle_of_cards_does_not_hang(self) -> None:
        """Declared dependencies are input, and may be wrong."""
        board = [
            _card("a", Priority.LOW, ["b"]),
            _card("b", Priority.URGENT, ["a"]),
            _card("medium"),
        ]

        assert _first(board, "a", "medium") == "a"


class TestTies:
    """Between equally urgent cards."""

    def test_the_card_more_cards_wait_for_goes_first(self) -> None:
        """It opens more work."""
        board = [
            _card("one"),
            _card("two"),
            _card("x", waits_for=["one"]),
            _card("y", waits_for=["two"]),
            _card("z", waits_for=["two"]),
        ]

        assert _first(board, "one", "two") == "two"

    def test_a_finished_card_is_not_counted_as_waiting(self) -> None:
        """``one`` has two cards behind it, but both are done."""
        board = [
            _card("two"),
            _card("one"),
            _card("x", waits_for=["one"], status=TaskStatus.DONE),
            _card("y", waits_for=["one"], status=TaskStatus.DONE),
        ]

        assert _first(board, "one", "two") == "two"

    def test_a_card_named_twice_counts_once(self) -> None:
        """A doubled dependency is still one waiting card."""
        board = [
            _card("two"),
            _card("one"),
            _card("x", waits_for=["one", "one"]),
            _card("y", waits_for=["two"]),
        ]

        assert _first(board, "one", "two") == "two"

    def test_the_oldest_goes_first(self) -> None:
        """Whatever order the board lists them in."""
        board = [_card("new", created=START + timedelta(hours=1)), _card("old")]

        assert _first(board, "new", "old") == "old"

    def test_cards_created_together_go_in_the_boards_order(self) -> None:
        """Cards of one seed share a time; the seed's order is kept."""
        board = [_card("b"), _card("a")]

        assert _first(board, "a", "b") == "b"

    def test_times_with_and_without_a_zone_can_be_compared(self) -> None:
        """Some board providers give no time zone; it is read as UTC."""
        board = [
            _card("new", created=datetime(2026, 12, 23, 5)),
            _card("old", created=START),
        ]

        assert _first(board, "new", "old") == "old"


def test_no_card_gives_none() -> None:
    """Nothing to offer is not an error."""
    assert first_to_offer([], [_card("a")]) is None


def test_the_board_is_not_read_again_for_each_card_offered() -> None:
    """The search holds a lock every agent waits for (issue #1091)."""

    class Counted(list):  # type: ignore[type-arg]
        reads = 0

        def __iter__(self):  # type: ignore[no-untyped-def]
            Counted.reads += 1
            return super().__iter__()

    cards = [_card(f"c{n}") for n in range(50)]

    first_to_offer(cards, Counted(cards))
    reads = Counted.reads
    Counted.reads = 0
    first_to_offer(cards[:2], Counted(cards))

    assert reads == Counted.reads


@pytest.mark.asyncio
async def test_the_search_hands_out_the_card_this_rule_puts_first(
    tmp_path: Path,
) -> None:
    """Through the server's own search, on cards listed in another order."""
    board = [pull_card(name) for name in ("medium", "low", "waiting")]
    board[1].priority = Priority.LOW
    board[2].priority = Priority.URGENT
    board[2].dependencies = ["low"]

    assert await hand_out(board, tmp_path) == "low"
