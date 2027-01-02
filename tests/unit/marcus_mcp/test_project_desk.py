"""
Unit tests for ``src.marcus_mcp.project_desk`` (issues #1216 and #1227).

Every project has its own board, cards and summary on the server, and an
agent's call works with those of its own project, whichever one is open. The
contract suite runs whole projects side by side on a real server
(``TestTwoProjectsAtOnce``); here are the cases it cannot reach: a restart, a
board that cannot be read, a card that is nowhere, and a project that is opened
in the middle of a call.
"""

from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any, Dict, List, Optional
from unittest.mock import AsyncMock, Mock

import pytest

from src.core.assignment_lease import AssignmentLease, AssignmentLeaseManager
from src.core.memory import Memory
from src.core.models import Priority, Task, TaskStatus
from src.marcus_mcp.project_desk import (
    ProjectDesk,
    ProjectView,
    card_in_memory,
    desk_of,
    state_for_agent,
    state_for_card,
)
from src.marcus_mcp.server import MarcusServer
from src.marcus_mcp.tools.context import (
    _collect_foundation_contract,
    invalidate_foundation_contract_cache,
    log_decision,
)
from src.marcus_mcp.tools.task import (
    report_task_progress,
    request_task_decline,
    request_task_park,
)
from src.monitoring.assignment_monitor import AssignmentMonitor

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
    board = Mock(
        spec=[
            "project_id",
            "get_all_tasks",
            "get_task_by_id",
            "update_task",
            "add_comment",
        ]
    )
    board.project_id = project
    board.get_all_tasks = AsyncMock(return_value=cards)
    board.get_task_by_id = AsyncMock(return_value=None)
    board.update_task = AsyncMock()
    board.add_comment = AsyncMock(return_value=True)
    return board


@pytest.fixture
def mine() -> Mock:
    """The board of the project the agent works in."""
    return _board("mine", [_card("m-1", "mine")])


@pytest.fixture
def state(mine: Mock) -> SimpleNamespace:
    """A server whose open project is ``open``; ``worker`` holds ``m-1``."""
    opened = _board("open", [_card("o-1", "open")])
    boards = {"mine": (mine, "Mine - Main Board"), "open": (opened, "Open")}
    server = SimpleNamespace(
        project_tasks=[_card("o-1", "open")],
        kanban_client=opened,
        desks={},
        log_event=Mock(),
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


async def test_a_card_that_was_read_costs_no_reading(state: Any, mine: Mock) -> None:
    """The usual case: the agent asked for work, and its project was read."""
    await state_for_card(state, "worker", "m-1")
    await state_for_card(state, "worker", "m-1")

    assert mine.get_all_tasks.await_count == 1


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


async def test_a_card_nobody_holds_is_found_in_the_project_of_any_agent(
    state: Any,
) -> None:
    """``get_task_context`` names no agent, and a finished card has no claim."""
    view = await state_for_card(state, "", "m-1")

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


async def test_an_agent_reaches_no_card_of_another_project(
    state: Any, mine: Mock
) -> None:
    """It could send finished work of a project back that it does not work in."""
    await (await state_for_agent(state, "worker")).refresh_project_state()

    view = await state_for_card(state, "worker", "o-1")

    assert view.current_project_id == "mine"
    assert all(card.id != "o-1" for card in view.project_tasks)


async def test_opening_a_project_changes_nothing_for_a_call_that_runs(
    state: Any,
) -> None:
    """Another client makes a project while an agent's call waits for its board."""
    view = await state_for_agent(state, "worker")
    await view.refresh_project_state()

    state.kanban_client = _board("third", [])
    state.project_tasks = []

    assert (
        view.kanban_client.project_id,
        [card.id for card in view.project_tasks],
        view.project_state.total_tasks,
    ) == ("mine", ["m-1"], 1)


async def test_an_agent_of_no_known_project_works_on_the_open_board(
    state: Any,
) -> None:
    """A server with one plain board has agents, and no project it could find."""
    state.agent_project_map = {"worker": "nobody knows it"}

    assert await state_for_agent(state, "worker") is state
    assert await state_for_agent(state, "not registered") is state


async def test_each_project_has_its_own_gridlock_alarm(state: Any) -> None:
    """One project's idle agents said nothing about the other's cards."""
    state.agent_project_map["other"] = "open"
    mine, other = [await state_for_agent(state, a) for a in ("worker", "other")]

    mine.gridlock_detector.record_no_task_response("worker")

    assert len(mine.gridlock_detector.recent_no_task_requests) == 1
    assert len(other.gridlock_detector.recent_no_task_requests) == 0


async def test_a_decision_is_written_on_the_agents_own_board(
    state: Any, mine: Mock
) -> None:
    """It went to the open board, where the card does not exist."""
    state.context = Mock(log_decision=AsyncMock(return_value=Mock(to_dict=dict)))

    await log_decision("worker", "m-1", "use a list because it is short", state)

    assert mine.add_comment.await_count == 1
    assert state.kanban_client.add_comment.await_count == 0


class TestTheServer:
    """What ``MarcusServer`` shows as its own is the open project's."""

    @pytest.fixture
    def server(self) -> MarcusServer:
        """A server with no configuration: only its desks are used."""
        return MarcusServer.__new__(MarcusServer)

    async def test_a_project_that_is_opened_again_has_its_cards(
        self, server: MarcusServer
    ) -> None:
        """The cards of the one before stayed in memory as if they were its own."""
        server.kanban_client = _board("one", [])
        server.project_tasks = [_card("1", "one")]
        server.kanban_client = _board("two", [])
        between = list(server.project_tasks)
        server.kanban_client = _board("one", [])

        assert between == []
        assert [card.id for card in server.project_tasks] == ["1"]

    async def test_a_board_for_a_new_project_takes_no_cards_over(
        self, server: MarcusServer
    ) -> None:
        """``create_project`` opens it before the project has an id."""
        server.kanban_client = _board("one", [])
        server.project_tasks = [_card("1", "one")]
        unborn = _board("", [])
        unborn.project_id = None

        server.kanban_client = unborn
        server.project_tasks = [_card("2", "two")]

        assert [card.id for card in server.desks["one"].cards] == ["1"]

    async def test_a_claimed_card_is_found_in_its_own_project(
        self, server: MarcusServer
    ) -> None:
        """Two boards in files of their own may use the same id."""
        server.kanban_client = _board("one", [])
        server.project_tasks = [_card("same", "one")]
        server.kanban_client = _board("two", [])
        server.project_tasks = [_card("same", "two")]

        found = [card_in_memory(server, "same", p) for p in ("one", "two", None)]

        assert [card and card.project_id for card in found] == ["one", "two", "two"]


async def test_the_lease_manager_finds_a_card_in_its_own_project() -> None:
    """It had the cards of the project that was read last."""
    manager = AssignmentLeaseManager(_board("two", []), Mock())
    manager.update_task_list([_card("same", "one")], "one")
    manager.update_task_list([_card("same", "two"), _card("b", "two")], "two")

    found = [
        manager._find_task(*wanted)
        for wanted in (("same", "one"), ("same", "two"), ("b", "one"), ("b", None))
    ]

    assert [card and card.project_id for card in found] == ["one", "two", None, "two"]


async def test_with_no_project_open_a_claim_still_has_its_board(mine: Mock) -> None:
    """The open project was removed; the agents of the others go on."""
    manager = AssignmentLeaseManager(
        None,  # type: ignore[arg-type]
        Mock(),
        project_client_resolver=AsyncMock(return_value=mine),
    )
    now = datetime.now(timezone.utc)
    lease = AssignmentLease("m-1", "worker", now, now, now, project_id="mine")

    assert await manager._board_of(lease) is mine


async def test_an_assignment_is_checked_on_its_own_projects_board(mine: Mock) -> None:
    """Somebody took the card back by hand, on a board that is not open."""
    mine.get_all_tasks.return_value[0].status = TaskStatus.TODO
    store = Mock(
        load_assignments=AsyncMock(
            return_value={
                "worker": {"task_id": "m-1", "task_data": {"project_id": "mine"}},
                "other": {"task_id": "o-1", "task_data": {"project_id": "open"}},
                "third": {"task_id": "x", "task_data": {"project_id": "unknown"}},
            }
        ),
        remove_assignment=AsyncMock(),
    )
    opened = _board("open", [_card("o-1", "open")])
    opened.get_all_tasks.return_value[0].assigned_to = "other"
    monitor = AssignmentMonitor(
        store, opened, project_client_resolver=AsyncMock(side_effect={"mine": mine}.get)
    )

    await monitor._check_for_reversions()

    store.remove_assignment.assert_awaited_once_with("worker")


async def test_a_board_that_cannot_be_read_stops_no_other_check(mine: Mock) -> None:
    """The first project's fault hid what was wrong in all that came after."""
    mine.get_all_tasks.return_value[0].status = TaskStatus.TODO
    broken = _board("broken", [])
    broken.get_all_tasks.side_effect = OSError("disk")
    store = Mock(
        load_assignments=AsyncMock(
            return_value={
                "first": {"task_id": "b-1", "task_data": {"project_id": "broken"}},
                "worker": {"task_id": "m-1", "task_data": {"project_id": "mine"}},
            }
        ),
        remove_assignment=AsyncMock(),
    )
    monitor = AssignmentMonitor(
        store,
        _board("open", []),
        project_client_resolver=AsyncMock(
            side_effect={"mine": mine, "broken": broken}.get
        ),
    )

    await monitor._check_for_reversions()

    store.remove_assignment.assert_awaited_once_with("worker")


async def test_the_memory_keeps_the_cards_of_both_projects() -> None:
    """What waits for a card was looked up among the cards that were read last."""
    memory = Memory()
    memory.update_project_tasks([_card("1", "one")], "one")
    memory.update_project_tasks([_card("2", "two")], "two")
    memory.update_project_tasks([_card("3", "one")], "one")

    assert sorted(card.id for card in memory.working["all_tasks"]) == ["2", "3"]


async def test_a_server_that_opened_nothing_gets_its_leases_from_the_first_agent(
    state: Any, mine: Mock
) -> None:
    """Without them a silent agent's card would never come back (#1022)."""
    state.ensure_lease_monitor_running = AsyncMock()

    desk = await desk_of(state, "mine")

    assert desk is not None
    state.ensure_lease_monitor_running.assert_awaited_once_with(desk.client)


async def test_a_board_that_was_registered_again_replaces_the_old_one() -> None:
    """Its cards stay until they are read."""
    desk = ProjectDesk("mine")
    desk.serve(_board("mine", []), "Mine")
    first = desk.client
    desk.cards = [_card("m-1", "mine")]
    desk.serve(first._inner)
    same = desk.client is first
    desk.serve(_board("mine", []))

    assert (same, desk.client is first, len(desk.cards), desk.name) == (
        True,
        False,
        1,
        "Mine",
    )


@pytest.mark.parametrize("fault", ["unreadable", "no such project", "no such card"])
async def test_a_card_that_cannot_be_found_is_said_to_be_missing(
    state: Any, mine: Mock, fault: str
) -> None:
    """Nothing is raised, and no other project's card is taken for it."""
    card: str = "m-1"
    if fault == "unreadable":
        mine.get_all_tasks.side_effect = OSError("disk")
    elif fault == "no such project":
        state.agent_project_map = {"worker": "gone"}
    else:
        card = "m-9"

    found = await state_for_card(state, "worker", card)

    assert all(known.id != card for known in found.project_tasks)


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
