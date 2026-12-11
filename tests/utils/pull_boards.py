"""
Boards and server state for tests of how a pull chooses a card.

A pull (``request_next_task``) searches the board for a card the asking agent
can take and counts what is still claimable. Several test files drive that
search on boards of a chosen shape and size (issues #1091, #1093); the boards
and the server state they need are built here, once.

Every card is seeded (``source_type="seeded"``), so the ranking reads the
dependencies the cards declare and never infers any.
"""

import asyncio
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, List, Optional, Type
from unittest.mock import AsyncMock, Mock, patch

from src.config.settings import Settings
from src.core.models import Priority, Task, TaskStatus, WorkerStatus
from src.core.project_registry import ProjectConfig, ProjectRegistry
from src.marcus_mcp.coordinator.drain import DrainVerdict, compute_board_drain
from src.marcus_mcp.coordinator.subtask_manager import SubtaskManager
from src.marcus_mcp.tools.task import find_optimal_task_for_agent

NOW = datetime(2026, 12, 11, tzinfo=timezone.utc)
PROJECT = "proj-pull"
AGENT = "agent-1"

#: Builds one card; ``card`` below, or a wrapper that fixes its ``cls``.
CardFactory = Callable[..., Task]


def card(
    task_id: str,
    status: TaskStatus = TaskStatus.TODO,
    *,
    name: Optional[str] = None,
    deps: Optional[List[str]] = None,
    labels: Optional[List[str]] = None,
    is_subtask: bool = False,
    parent_task_id: Optional[str] = None,
    subtask_index: Optional[int] = None,
    cls: Type[Task] = Task,
) -> Task:
    """Build one seeded card in ``PROJECT``.

    Parameters
    ----------
    task_id : str
        The card's id.
    status : TaskStatus
        Its status; TODO unless given.
    name : Optional[str]
        Its name; ``Card <id>`` unless given.
    deps : Optional[List[str]]
        Ids of the cards it waits on.
    labels : Optional[List[str]]
        Its labels; ``["load"]`` unless given.
    is_subtask, parent_task_id, subtask_index
        Set together to make the card a subtask of another card.
    cls : Type[Task]
        The class to build, for a test that wraps ``Task`` to observe it.

    Returns
    -------
    Task
        The card.
    """
    return cls(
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
        labels=list(labels) if labels is not None else ["load"],
        project_id=PROJECT,
        source_type="seeded",
        is_subtask=is_subtask,
        parent_task_id=parent_task_id,
        subtask_index=subtask_index,
    )


# ---------------------------------------------------------------------------
# Board shapes. Each returns a board of about ``size`` cards.
# ---------------------------------------------------------------------------


def flat_board(size: int, make: CardFactory = card) -> List[Task]:
    """Every card is free to take: the widest choice."""
    return [make(f"c{i}") for i in range(size)]


def chain_board(size: int, make: CardFactory = card) -> List[Task]:
    """Each card waits on the one before it; the first is done."""
    cards = [make("c0", TaskStatus.DONE)]
    cards += [make(f"c{i}", deps=[f"c{i - 1}"]) for i in range(1, size)]
    return cards


def waiting_board(size: int, make: CardFactory = card) -> List[Task]:
    """Every card waits on one card somebody is still working on.

    Nothing can be handed out. This is the pull agents repeat while they
    wait, so it is the most common one.
    """
    cards = [make("gate", TaskStatus.IN_PROGRESS)]
    cards += [make(f"c{i}", deps=["gate"]) for i in range(1, size)]
    return cards


def release_board(size: int, make: CardFactory = card) -> List[Task]:
    """Every card is a release card that depends on a finished card."""
    cards = [make("base", TaskStatus.DONE)]
    cards += [
        make(f"c{i}", name=f"Release notes {i}", deps=["base"]) for i in range(1, size)
    ]
    return cards


def _decomposed(size: int, first_subtask: TaskStatus, make: CardFactory) -> List[Task]:
    """Build parents of four subtasks each, each subtask after its sibling."""
    cards: List[Task] = []
    for p in range(size // 5):
        parent = f"p{p}"
        cards.append(make(parent))
        for s in range(4):
            cards.append(
                make(
                    f"{parent}-s{s}",
                    first_subtask if s == 0 else TaskStatus.TODO,
                    deps=[f"{parent}-s{s - 1}"] if s else [],
                    is_subtask=True,
                    parent_task_id=parent,
                    subtask_index=s,
                )
            )
    return cards


def subtask_board(size: int, make: CardFactory = card) -> List[Task]:
    """A decomposed board with one subtask free under every parent."""
    return _decomposed(size, TaskStatus.TODO, make)


def subtask_blocked_board(size: int, make: CardFactory = card) -> List[Task]:
    """A decomposed board where the first subtask under every parent is blocked.

    No subtask can be handed out, so the search looks at every one of them
    and then at every card again in the ordinary search.
    """
    return _decomposed(size, TaskStatus.BLOCKED, make)


def feature_board(size: int, make: CardFactory = card) -> List[Task]:
    """Features of three cards: design done, then implementation, then tests.

    Each feature has its own label, so on a project that declares phase
    order the implementation card can be handed out and the test card is
    held until it is finished.
    """
    cards: List[Task] = []
    for f in range(size // 3):
        labels = [f"feature-{f}"]
        cards += [
            make(f"f{f}-d", TaskStatus.DONE, name=f"Design feature {f}", labels=labels),
            make(f"f{f}-i", name=f"Implement feature {f}", labels=labels),
            make(f"f{f}-t", name=f"Test feature {f}", labels=labels),
        ]
    return cards


def one_feature_board(size: int, make: CardFactory = card) -> List[Task]:
    """One feature holding every card: a tenth designed, the rest to build.

    Every card shares one label, the worst case for a check that compares
    each card with every card of its feature. Two implementation cards are
    in progress, so on a project that declares phase order the test cards
    are held behind them.
    """
    labels = ["feature-all"]
    designed = max(1, size // 10)
    cards = [
        make(f"d{i}", TaskStatus.DONE, name=f"Design part {i}", labels=labels)
        for i in range(designed)
    ]
    cards += [
        make(f"w{i}", TaskStatus.IN_PROGRESS, name=f"Implement part {i}", labels=labels)
        for i in range(2)
    ]
    rest = size - designed - 2
    cards += [
        make(f"i{i}", name=f"Implement piece {i}", labels=labels)
        for i in range(rest // 2)
    ]
    cards += [
        make(f"t{i}", name=f"Test piece {i}", labels=labels)
        for i in range(rest - rest // 2)
    ]
    return cards


# ---------------------------------------------------------------------------
# The server state a pull reads, and one pull's search.
# ---------------------------------------------------------------------------


class EngineWithoutAModel:
    """Stand-in for the server's AI engine with the model off.

    The ranking code asks it for three optional methods and the kernel's own
    engine has none of them, so neither does this.
    """


def search_state(
    tasks: List[Task], tmp_path: Path, *, phase_order: bool = False
) -> Mock:
    """Assemble the server state a pull reads to choose a card.

    Parameters
    ----------
    tasks : List[Task]
        The board.
    tmp_path : Path
        A directory for the real subtask manager's state file.
    phase_order : bool
        Whether ``PROJECT`` declares phase order (design before
        implementation before tests), which switches the phase gate on.

    Returns
    -------
    Mock
        A state with one registered agent, ``AGENT``, in ``PROJECT``; a real
        subtask manager; no leases, no file locks and no task-type registry.
    """
    state = Mock()
    registry = Mock(spec=ProjectRegistry)
    project = ProjectConfig(
        id=PROJECT,
        name="Pull boards",
        provider="sqlite",
        provider_config={},
        enforce_phase_order=phase_order,
    )
    registry.get_project_sync = Mock(return_value=project)
    registry.get_active_project_sync = Mock(return_value=project)
    state.project_registry = registry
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
    state.ai_engine = EngineWithoutAModel()
    state.assignment_lock = asyncio.Lock()
    state.eligibility_refusals = []
    del state.file_lock_registry
    del state.task_type_registry
    return state


async def hand_out(
    tasks: List[Task],
    tmp_path: Path,
    *,
    subtasks_enabled: bool = True,
    phase_order: bool = False,
) -> Optional[str]:
    """Run one pull's search for a card and return the id it hands out.

    Parameters
    ----------
    tasks : List[Task]
        The board.
    tmp_path : Path
        A directory for the subtask manager's state file.
    subtasks_enabled : bool
        Whether the server's subtask feature is on. Off, subtask cards go
        through the ordinary search.
    phase_order : bool
        Whether the project declares phase order.

    Returns
    -------
    Optional[str]
        The chosen card's id, or None when nothing can be handed out.
    """
    state = search_state(tasks, tmp_path, phase_order=phase_order)
    with patch.object(Settings, "is_subtasks_enabled", return_value=subtasks_enabled):
        chosen = await find_optimal_task_for_agent(AGENT, state)
    return chosen.id if chosen is not None else None


async def pull(
    tasks: List[Task],
    tmp_path: Path,
    *,
    subtasks_enabled: bool = True,
    phase_order: bool = False,
) -> "tuple[Optional[str], DrainVerdict]":
    """Choose a card and count the board, as one pull does.

    Parameters
    ----------
    tasks : List[Task]
        The board.
    tmp_path : Path
        A directory for the subtask manager's state file.
    subtasks_enabled : bool
        Whether the server's subtask feature is on.
    phase_order : bool
        Whether the project declares phase order.

    Returns
    -------
    tuple[Optional[str], DrainVerdict]
        The chosen card's id (or None) and the board's drain verdict.
    """
    state = search_state(tasks, tmp_path, phase_order=phase_order)
    with patch.object(Settings, "is_subtasks_enabled", return_value=subtasks_enabled):
        chosen = await find_optimal_task_for_agent(AGENT, state)
        verdict = await compute_board_drain(state, PROJECT)
    return (chosen.id if chosen is not None else None), verdict
