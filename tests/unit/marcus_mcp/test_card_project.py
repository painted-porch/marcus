"""
Unit tests for ``src.marcus_mcp.card_project`` (issue #1216).

An agent holds a card of a project that is not the one in the server's memory.
The contract suite runs the same on a real server (``TestAnotherProjectOpens``);
here are the cases it cannot reach: a restart, a board that cannot be read, and
a card that is nowhere.
"""

from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any, Dict, List, Optional
from unittest.mock import AsyncMock, Mock

import pytest

from src.core.models import Priority, Task, TaskStatus
from src.marcus_mcp.card_project import (
    ProjectView,
    load_open_project,
    state_for_card,
)
from src.marcus_mcp.tools.context import (
    _collect_foundation_contract,
    invalidate_foundation_contract_cache,
)
from src.marcus_mcp.tools.task import (
    report_task_progress,
    request_task_decline,
    request_task_park,
)

pytestmark = [pytest.mark.unit, pytest.mark.asyncio]


def _card(card_id: str, project: str) -> Task:
    """A card in progress with ``worker``."""
    now = datetime.now(timezone.utc)
    return Task(
        id=card_id,
        name=card_id,
        description="",
        status=TaskStatus.IN_PROGRESS,
        priority=Priority.MEDIUM,
        assigned_to="worker",
        created_at=now,
        updated_at=now,
        due_date=None,
        estimated_hours=0.1,
        project_id=project,
    )


def _board(project: str, cards: List[Task]) -> Mock:
    """A board that is bound to one project."""
    board = Mock(spec=["project_id", "get_all_tasks", "update_task", "add_comment"])
    board.project_id = project
    board.get_all_tasks = AsyncMock(return_value=cards)
    board.update_task = AsyncMock()
    board.add_comment = AsyncMock(return_value=True)
    return board


@pytest.fixture
def mine() -> Mock:
    """The board of the project the agent works in."""
    return _board("mine", [_card("m-1", "mine")])


@pytest.fixture
def state(mine: Mock) -> SimpleNamespace:
    """A server whose active project is ``open``; ``worker`` holds ``m-1``."""
    boards = {"mine": (mine, "Mine - Main Board")}
    server = SimpleNamespace(
        project_tasks=[_card("o-1", "open")],
        kanban_client=_board("open", []),
        agent_project_map={"worker": "mine"},
        lease_manager=None,
        project_manager=SimpleNamespace(
            get_project_board=AsyncMock(side_effect=boards.get)
        ),
        current_project_id="open",
        current_project_name="Open - Main Board",
        refresh_project_state=AsyncMock(),
        agent_tasks={},
        agent_status={},
    )
    return server


async def test_a_card_in_memory_costs_nothing_more(state: Any) -> None:
    """The usual case reads no board."""
    assert (
        await state_for_card(state, "worker", "o-1") is state,
        state.project_manager.get_project_board.await_count,
        state.refresh_project_state.await_count,
    ) == (True, 0, 0)


async def test_another_projects_card_comes_with_its_own_board(
    state: Any, mine: Mock
) -> None:
    """The active project and its cards stay as they are."""
    view = await state_for_card(state, "worker", "m-1")

    assert (
        [t.id for t in view.project_tasks],
        view.kanban_client.project_id,
        [t.id for t in state.project_tasks],
        state.kanban_client.project_id,
    ) == (["m-1"], "mine", ["o-1"], "open")


@pytest.mark.parametrize("caller", ["worker", ""], ids=["its agent", "nobody"])
async def test_a_card_left_in_memory_is_not_taken_for_the_open_projects(
    state: Any, caller: str
) -> None:
    """Codex P2 on #1236: ``switch_project`` opens a board and reads no card."""
    state.project_tasks = [_card("m-1", "mine")]

    view = await state_for_card(state, caller, "m-1")

    assert (view.current_project_id, view.kanban_client.project_id) == ("mine", "mine")


async def test_a_view_shares_the_rest_of_the_server(state: Any) -> None:
    """What a tool releases or counts is the server's, not a copy's."""
    view = await state_for_card(state, "worker", "m-1")

    view.agent_tasks["worker"] = "claim"
    view.epoch_collision_count = 3

    assert (state.agent_tasks, state.epoch_collision_count) == ({"worker": "claim"}, 3)


async def test_a_view_says_which_project_it_is(state: Any) -> None:
    """What is kept for each project is looked up by these two."""
    view = await state_for_card(state, "worker", "m-1")

    assert (view.current_project_id, view.current_project_name) == (
        "mine",
        "Mine - Main Board",
    )


async def test_two_projects_design_documents_are_never_mixed(
    state: Any, mine: Mock
) -> None:
    """Codex P2 on #1217: they are kept in a cache under the project's id."""
    invalidate_foundation_contract_cache()
    shared = {"o-0": "open.md", "m-0": "mine.md"}
    for card_id, cards in (
        ("o-0", state.project_tasks),
        ("m-0", mine.get_all_tasks.return_value),
    ):
        foundation = _card(card_id, "")
        foundation.source_type = "pre_fork_synthesis"
        cards.append(foundation)
    state.task_artifacts = {
        card_id: [{"filename": name, "artifact_type": "architecture"}]
        for card_id, name in shared.items()
    }
    view = await state_for_card(state, "worker", "m-1")

    found = [
        [artifact["filename"] for artifact in contract["artifacts"]]
        for contract in [
            await _collect_foundation_contract(place) for place in (state, view, state)
        ]
    ]
    invalidate_foundation_contract_cache()

    assert found == [["open.md"], ["mine.md"], ["open.md"]]


async def test_a_write_through_a_view_shows_in_its_cards(state: Any) -> None:
    """The board and the cards in memory agree, as on the active project."""
    view = await state_for_card(state, "worker", "m-1")

    await view.kanban_client.update_task("m-1", {"status": TaskStatus.DONE})

    assert view.project_tasks[0].status is TaskStatus.DONE


async def test_the_project_of_the_claim_comes_before_the_registration(
    state: Any,
) -> None:
    """An agent registered elsewhere since still works on the card's board."""
    state.agent_project_map = {"worker": "open"}
    state.lease_manager = SimpleNamespace(
        active_leases={"m-1": SimpleNamespace(project_id="mine")}
    )

    assert isinstance(await state_for_card(state, "worker", "m-1"), ProjectView)


async def test_after_a_restart_the_open_projects_cards_are_read(state: Any) -> None:
    """The list is empty until somebody asks for work; this is somebody."""
    state.project_tasks = []
    state.agent_project_map = {"worker": "open"}

    found = await load_open_project(state, "worker", "o-1")

    assert (found, state.refresh_project_state.await_count) == (True, 1)


async def test_a_server_that_has_read_nothing_reads_for_a_card_nobody_holds(
    state: Any,
) -> None:
    """After a restart an agent reads the context of a card that is not its own."""
    state.project_tasks = []

    found = await load_open_project(state, "", "o-1")

    assert (found, state.refresh_project_state.await_count) == (True, 1)


async def test_a_card_nobody_holds_is_not_searched_for_again_and_again(
    state: Any,
) -> None:
    """With cards in memory, an unknown id costs no read of the board."""
    found = await load_open_project(state, "", "x-1")

    assert (found, state.refresh_project_state.await_count) == (False, 0)


@pytest.mark.parametrize("fault", ["unreadable", "no such project", "no such card"])
async def test_a_card_that_cannot_be_found_leaves_the_state_as_it_is(
    state: Any, mine: Mock, fault: str
) -> None:
    """The tool then says that it has no card; nothing is raised."""
    card: str = "m-1"
    if fault == "unreadable":
        mine.get_all_tasks.side_effect = OSError("disk")
    elif fault == "no such project":
        state.agent_project_map = {"worker": "gone"}
    else:
        card = "m-9"

    assert await state_for_card(state, "worker", card) is state


async def test_parking_and_declining_reach_the_cards_own_board(
    state: Any, mine: Mock
) -> None:
    """The comments a person reads are on the card, not on the open board."""
    parked = await request_task_park("worker", "m-1", "no node", "install node", state)
    declined = await request_task_decline("worker", "m-1", "cannot be checked", state)

    assert (
        parked.get("status"),
        declined.get("status"),
        mine.add_comment.await_count,
        state.kanban_client.add_comment.await_count,
    ) == ("parked", "declined", 2, 0)


async def _complete(state: Any) -> Optional[Dict[str, Any]]:
    """Report ``m-1`` completed without evidence."""
    state.initialize_kanban = AsyncMock()
    # The agent was given the card, so its late report is not refused for that.
    state.assignment_persistence = SimpleNamespace(
        completion_refused_after_void=AsyncMock(return_value=False)
    )
    state.agent_tasks = {"worker": SimpleNamespace(task_id="m-1")}
    state.kanban_client.get_task_by_id = AsyncMock(return_value=None)
    return await report_task_progress("worker", "m-1", "completed", 100, "done", state)


async def test_a_completion_is_refused_when_its_card_cannot_be_read(
    state: Any, mine: Mock
) -> None:
    """It closed unchecked: with no card, no check was made."""
    mine.get_all_tasks.side_effect = OSError("disk")

    reply = await _complete(state)

    assert (
        reply and (reply["success"], reply.get("error")),
        state.kanban_client.update_task.await_count,
    ) == ((False, "task_not_found"), 0)
