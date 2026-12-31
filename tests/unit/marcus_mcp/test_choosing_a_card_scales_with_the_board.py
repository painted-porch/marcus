"""
Unit tests for how the work of choosing a card grows with the board (#1091).

A pull (``request_next_task``) looks at the cards an agent could take and
chooses one, and reports how much of the board is still claimable. Both did
work that grew with the square of the board: several checks re-scanned every
card once for every candidate card. These tests count how many times a card's
fields are read while a card is chosen, on a small board and on one eight
times its size, and require the count to grow with the board.

The count is of reads, not of time, so the result does not depend on the
machine.
"""

from functools import partial
from typing import Any, Callable, Dict, List, Optional

import pytest

from src.core.models import Task
from tests.utils.pull_boards import (
    CardFactory,
    card,
    chain_board,
    flat_board,
    pull,
    release_board,
    waiting_board,
)

pytestmark = pytest.mark.unit

#: The two board sizes compared: the larger is ``GROWTH`` times the smaller.
SMALL = 40
GROWTH = 8

#: Reads may grow this much faster than the board before a test fails. Work
#: that grows with the board's square would multiply the reads by about 64.
ALLOWED = GROWTH * 1.25

_READS = [0]


class CountedTask(Task):
    """A card that counts every read of one of its fields."""

    def __getattribute__(self, name: str) -> Any:
        if not name.startswith("__"):
            _READS[0] += 1
        return object.__getattribute__(self, name)


#: Builds cards whose field reads are counted.
counted_card: CardFactory = partial(card, cls=CountedTask)


SHAPES: Dict[str, Callable[[int, CardFactory], List[Task]]] = {
    "flat": flat_board,
    "chain": chain_board,
    "waiting": waiting_board,
    "release": release_board,
}


async def _choose(shape: str, size: int) -> Optional[str]:
    """Choose a card and count the board, as one pull does."""
    chosen, _ = await pull(SHAPES[shape](size, counted_card))
    return chosen


async def _reads(shape: str, size: int) -> int:
    """Return how many card fields one pull reads on a board of ``size``."""
    _READS[0] = 0
    await _choose(shape, size)
    return _READS[0]


class TestChoosingACardGrowsWithTheBoard:
    """Eight times the cards costs about eight times the reads, not 64."""

    @pytest.mark.asyncio
    @pytest.mark.parametrize("shape", sorted(SHAPES))
    async def test_reads_grow_with_the_board_not_its_square(self, shape: str) -> None:
        """A pull on a board eight times larger reads about eight times more."""
        small = await _reads(shape, SMALL)
        large = await _reads(shape, SMALL * GROWTH)

        assert large <= small * ALLOWED, (
            f"{shape}: {small} reads at {SMALL} cards, {large} at "
            f"{SMALL * GROWTH} ({large / small:.1f} times, allowed {ALLOWED})"
        )


class TestTheSameCardIsChosen:
    """The answer each board gives is pinned, so a faster search cannot move it."""

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "shape, expected",
        [
            ("flat", "c0"),
            ("chain", "c1"),
            ("waiting", None),
            ("release", "c1"),
        ],
    )
    async def test_the_board_hands_out_the_card_it_always_did(
        self, shape: str, expected: Optional[str]
    ) -> None:
        """Each board shape hands out one known card, or none."""
        chosen = await _choose(shape, SMALL)

        assert chosen == expected
