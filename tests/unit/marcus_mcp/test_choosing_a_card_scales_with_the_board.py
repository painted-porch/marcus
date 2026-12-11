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

from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional
from unittest.mock import patch

import pytest

from src.config.settings import Settings
from src.core.models import Task, TaskStatus
from src.marcus_mcp.tools.task import find_optimal_task_for_agent
from tests.utils.pull_boards import (
    AGENT,
    CardFactory,
    card,
    chain_board,
    feature_board,
    flat_board,
    hand_out,
    one_feature_board,
    pull,
    release_board,
    search_state,
    subtask_blocked_board,
    subtask_board,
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


@dataclass(frozen=True)
class Shape:
    """One kind of board, and whether the server hands out subtasks on it."""

    build: Callable[[int, CardFactory], List[Task]]
    subtasks_enabled: bool = True
    phase_order: bool = False


SHAPES: Dict[str, Shape] = {
    "flat": Shape(flat_board),
    "chain": Shape(chain_board),
    "waiting": Shape(waiting_board),
    "release": Shape(release_board),
    "subtasks": Shape(subtask_board),
    "subtasks-blocked": Shape(subtask_blocked_board),
    # With the subtask feature off, subtask cards go through the ordinary
    # search, which looks up each one's parent.
    "subtasks-feature-off": Shape(subtask_board, subtasks_enabled=False),
    # A project that declares phase order runs the phase gate, which asks
    # of every card what the rest of its feature has finished (#1094).
    "phases-by-feature": Shape(feature_board, phase_order=True),
    "phases-one-feature": Shape(one_feature_board, phase_order=True),
}


async def _choose(shape: Shape, size: int, tmp_path: Path) -> Optional[str]:
    """Choose a card and count the board, as one pull does."""
    chosen, _ = await pull(
        shape.build(size, counted_card),
        tmp_path,
        subtasks_enabled=shape.subtasks_enabled,
        phase_order=shape.phase_order,
    )
    return chosen


async def _reads(shape: Shape, size: int, tmp_path: Path) -> int:
    """Return how many card fields one pull reads on a board of ``size``."""
    _READS[0] = 0
    await _choose(shape, size, tmp_path)
    return _READS[0]


class TestChoosingACardGrowsWithTheBoard:
    """Eight times the cards costs about eight times the reads, not 64."""

    @pytest.mark.asyncio
    @pytest.mark.parametrize("shape", sorted(SHAPES))
    async def test_reads_grow_with_the_board_not_its_square(
        self, shape: str, tmp_path: Path
    ) -> None:
        """A pull on a board eight times larger reads about eight times more."""
        small = await _reads(SHAPES[shape], SMALL, tmp_path)
        large = await _reads(SHAPES[shape], SMALL * GROWTH, tmp_path)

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
            ("subtasks", "p0-s0"),
            ("subtasks-blocked", None),
            ("subtasks-feature-off", "p0-s0"),
            ("phases-by-feature", "f0-i"),
            ("phases-one-feature", "i0"),
        ],
    )
    async def test_the_board_hands_out_the_card_it_always_did(
        self, shape: str, expected: Optional[str], tmp_path: Path
    ) -> None:
        """Each board shape hands out one known card, or none."""
        chosen = await _choose(SHAPES[shape], SMALL, tmp_path)

        assert chosen == expected


class TestTheOrdinarySearchKeepsItsSubtaskRules:
    """The two answers now looked up are the ones the scans gave.

    With the subtask feature off, subtask cards go through the ordinary
    search, which is where both lookups are.
    """

    async def _hand_out(self, tasks: List[Task], tmp_path: Path) -> Optional[str]:
        return await hand_out(tasks, tmp_path, subtasks_enabled=False)

    @pytest.mark.asyncio
    async def test_a_card_with_subtasks_is_never_handed_out(
        self, tmp_path: Path
    ) -> None:
        """A parent is a container: only its subtasks are work."""
        tasks = [
            card("p"),
            card("p-s0", TaskStatus.DONE, is_subtask=True, parent_task_id="p"),
        ]

        assert await self._hand_out(tasks, tmp_path) is None

    @pytest.mark.asyncio
    async def test_a_subtask_waits_for_its_parents_dependencies(
        self, tmp_path: Path
    ) -> None:
        """A subtask is not handed out while its parent waits on another card."""
        tasks = [
            card("up", TaskStatus.IN_PROGRESS),
            card("p", deps=["up"]),
            card("p-s0", is_subtask=True, parent_task_id="p"),
        ]

        assert await self._hand_out(tasks, tmp_path) is None

    @pytest.mark.asyncio
    async def test_a_subtask_is_handed_out_once_its_parents_dependencies_are_done(
        self, tmp_path: Path
    ) -> None:
        """The same board with the upstream card finished hands the subtask out."""
        tasks = [
            card("up", TaskStatus.DONE),
            card("p", deps=["up"]),
            card("p-s0", is_subtask=True, parent_task_id="p"),
        ]

        assert await self._hand_out(tasks, tmp_path) == "p-s0"

    @pytest.mark.asyncio
    async def test_the_board_is_asked_about_subtasks_once_per_search(
        self, tmp_path: Path
    ) -> None:
        """One question for the whole board, however many cards it holds."""
        state = search_state(flat_board(12), tmp_path)
        manager = state.subtask_manager

        with (
            patch.object(Settings, "is_subtasks_enabled", return_value=False),
            patch.object(
                manager, "parents_with_subtasks", wraps=manager.parents_with_subtasks
            ) as asked,
            patch.object(manager, "has_subtasks", wraps=manager.has_subtasks) as each,
        ):
            await find_optimal_task_for_agent(AGENT, state)

        assert asked.call_count == 1
        assert each.call_count == 0
