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

import asyncio
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional
from unittest.mock import AsyncMock, Mock, patch

import pytest

from src.config.settings import Settings
from src.core.models import Priority, Task, TaskStatus, WorkerStatus
from src.marcus_mcp.coordinator.drain import compute_board_drain
from src.marcus_mcp.coordinator.subtask_manager import SubtaskManager
from src.marcus_mcp.tools.task import find_optimal_task_for_agent

pytestmark = pytest.mark.unit

NOW = datetime(2026, 12, 11, tzinfo=timezone.utc)
PROJECT = "proj-scale"
AGENT = "agent-1"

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


def _card(
    task_id: str,
    status: TaskStatus = TaskStatus.TODO,
    *,
    name: Optional[str] = None,
    deps: Optional[List[str]] = None,
    is_subtask: bool = False,
    parent_task_id: Optional[str] = None,
    subtask_index: Optional[int] = None,
) -> Task:
    return CountedTask(
        id=task_id,
        name=name or f"Card {task_id}",
        description="",
        status=status,
        priority=Priority.MEDIUM,
        assigned_to=None,
        created_at=NOW,
        updated_at=NOW,
        due_date=None,
        estimated_hours=1.0,
        dependencies=list(deps or []),
        labels=["load"],
        project_id=PROJECT,
        source_type="seeded",
        is_subtask=is_subtask,
        parent_task_id=parent_task_id,
        subtask_index=subtask_index,
    )


# ---------------------------------------------------------------------------
# Board shapes. Each returns a board of about ``size`` cards.
# ---------------------------------------------------------------------------


def flat_board(size: int) -> List[Task]:
    """Every card is free to take: the widest choice."""
    return [_card(f"c{i}") for i in range(size)]


def chain_board(size: int) -> List[Task]:
    """Each card waits on the one before it; the first is done."""
    cards = [_card("c0", TaskStatus.DONE)]
    cards += [_card(f"c{i}", deps=[f"c{i - 1}"]) for i in range(1, size)]
    return cards


def waiting_board(size: int) -> List[Task]:
    """Every card waits on one card somebody is still working on.

    Nothing can be handed out. This is the pull agents repeat while they
    wait, so it is the most common one.
    """
    cards = [_card("gate", TaskStatus.IN_PROGRESS)]
    cards += [_card(f"c{i}", deps=["gate"]) for i in range(1, size)]
    return cards


def release_board(size: int) -> List[Task]:
    """Every card is a release card that depends on a finished card."""
    cards = [_card("base", TaskStatus.DONE)]
    cards += [
        _card(f"c{i}", name=f"Release notes {i}", deps=["base"]) for i in range(1, size)
    ]
    return cards


def _decomposed(size: int, first_subtask: TaskStatus) -> List[Task]:
    """Build parents of four subtasks each, each subtask after its sibling."""
    cards: List[Task] = []
    for p in range(size // 5):
        parent = f"p{p}"
        cards.append(_card(parent))
        for s in range(4):
            cards.append(
                _card(
                    f"{parent}-s{s}",
                    first_subtask if s == 0 else TaskStatus.TODO,
                    deps=[f"{parent}-s{s - 1}"] if s else [],
                    is_subtask=True,
                    parent_task_id=parent,
                    subtask_index=s,
                )
            )
    return cards


def subtask_board(size: int) -> List[Task]:
    """A decomposed board with one subtask free under every parent."""
    return _decomposed(size, TaskStatus.TODO)


def subtask_blocked_board(size: int) -> List[Task]:
    """A decomposed board where the first subtask under every parent is blocked.

    No subtask can be handed out, so the search looks at every one of them
    and then at every card again in the ordinary search.
    """
    return _decomposed(size, TaskStatus.BLOCKED)


@dataclass(frozen=True)
class Shape:
    """One kind of board, and whether the server hands out subtasks on it."""

    build: Callable[[int], List[Task]]
    subtasks_enabled: bool = True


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
}


class _EngineWithoutAModel:
    """Stand-in for the server's AI engine with the model off.

    The ranking code asks it for three optional methods and the kernel's own
    engine has none of them, so neither does this.
    """


def _state(tasks: List[Task], tmp_path: Path) -> Mock:
    """Assemble the server state a pull reads to choose a card."""
    state = Mock()
    state.project_tasks = tasks
    state.tasks_being_assigned = set()
    state.assignment_persistence = Mock()
    state.assignment_persistence.get_all_assigned_task_ids = AsyncMock(
        return_value=set()
    )
    state.lease_manager = Mock()
    state.lease_manager.active_leases = {}
    state.subtask_manager = SubtaskManager(state_file=tmp_path / "subtasks.json")
    worker = WorkerStatus(
        worker_id=AGENT,
        name=AGENT,
        role="developer",
        email=None,
        current_tasks=[],
        completed_tasks_count=0,
        capacity=40,
        skills=[],
        availability={},
        performance_score=1.0,
    )
    state.agent_status = {AGENT: worker}
    state.agent_project_map = {AGENT: PROJECT}
    state.agent_tasks = {}
    state.project_state = Mock()
    state.ai_engine = _EngineWithoutAModel()
    state.assignment_lock = asyncio.Lock()
    state.eligibility_refusals = []
    del state.file_lock_registry
    del state.task_type_registry
    return state


async def _choose(shape: Shape, size: int, tmp_path: Path) -> Optional[str]:
    """Choose a card and count the board, as one pull does."""
    state = _state(shape.build(size), tmp_path)
    with patch.object(
        Settings, "is_subtasks_enabled", return_value=shape.subtasks_enabled
    ):
        chosen = await find_optimal_task_for_agent(AGENT, state)
        await compute_board_drain(state, PROJECT)
    return chosen.id if chosen is not None else None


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
        state = _state(tasks, tmp_path)
        with patch.object(Settings, "is_subtasks_enabled", return_value=False):
            chosen = await find_optimal_task_for_agent(AGENT, state)
        return chosen.id if chosen is not None else None

    @pytest.mark.asyncio
    async def test_a_card_with_subtasks_is_never_handed_out(
        self, tmp_path: Path
    ) -> None:
        """A parent is a container: only its subtasks are work."""
        tasks = [
            _card("p"),
            _card("p-s0", TaskStatus.DONE, is_subtask=True, parent_task_id="p"),
        ]

        assert await self._hand_out(tasks, tmp_path) is None

    @pytest.mark.asyncio
    async def test_a_subtask_waits_for_its_parents_dependencies(
        self, tmp_path: Path
    ) -> None:
        """A subtask is not handed out while its parent waits on another card."""
        tasks = [
            _card("up", TaskStatus.IN_PROGRESS),
            _card("p", deps=["up"]),
            _card("p-s0", is_subtask=True, parent_task_id="p"),
        ]

        assert await self._hand_out(tasks, tmp_path) is None

    @pytest.mark.asyncio
    async def test_a_subtask_is_handed_out_once_its_parents_dependencies_are_done(
        self, tmp_path: Path
    ) -> None:
        """The same board with the upstream card finished hands the subtask out."""
        tasks = [
            _card("up", TaskStatus.DONE),
            _card("p", deps=["up"]),
            _card("p-s0", is_subtask=True, parent_task_id="p"),
        ]

        assert await self._hand_out(tasks, tmp_path) == "p-s0"

    @pytest.mark.asyncio
    async def test_the_board_is_asked_about_subtasks_once_per_search(
        self, tmp_path: Path
    ) -> None:
        """One question for the whole board, however many cards it holds."""
        state = _state(flat_board(12), tmp_path)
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
