"""
Unit tests: an agent's id stays with its project while it is used (issue #1227).

An id is one agent's on the whole server. Two launchers that both called their
first agent ``agent_unicorn_1`` had the second take the first one's place
without a word, and the first got the second project's cards from then on.
"""

import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, Mock

import pytest

from src.core.models import Priority, Task, TaskStatus
from src.marcus_mcp.heartbeat import HeartbeatFastMCP
from src.marcus_mcp.tools.agent import register_agent

pytestmark = [pytest.mark.unit, pytest.mark.asyncio]

NOW = datetime.now(timezone.utc)


def _card(status: TaskStatus) -> Task:
    return Task(
        id="one-1",
        name="one-1",
        description="",
        status=status,
        priority=Priority.MEDIUM,
        assigned_to=None,
        created_at=NOW,
        updated_at=NOW,
        due_date=None,
        estimated_hours=1.0,
        project_id="one",
    )


@pytest.fixture
def state() -> SimpleNamespace:
    """A server where ``agent_1`` works in project ``one``, which has a card left."""
    board = Mock(
        project_id="one",
        registry_project_id=None,
        get_all_tasks=AsyncMock(return_value=[_card(TaskStatus.TODO)]),
    )
    boards = {"one": (board, "Project One")}
    return SimpleNamespace(
        board=board,
        kanban_client=None,
        project_tasks=[],
        desks={},
        log_event=Mock(),
        agent_status={"agent_1": SimpleNamespace(vendor="", principal="agent")},
        agent_project_map={"agent_1": "one"},
        agent_tasks={},
        tasks_being_assigned=set(),
        lease_manager=Mock(
            active_leases={},
            silence_window=timedelta(minutes=45),
            touch_lease=AsyncMock(),
        ),
        assignment_persistence=Mock(
            get_all_assigned_task_ids=AsyncMock(return_value=set()),
            load_assignments=AsyncMock(return_value={}),
        ),
        registration_persistence=Mock(
            last_seen=Mock(return_value=NOW - timedelta(minutes=1)),
            touch=AsyncMock(),
            save=AsyncMock(),
            records=Mock(return_value={}),
        ),
        project_manager=SimpleNamespace(
            get_project_board=AsyncMock(side_effect=boards.get)
        ),
        project_registry=SimpleNamespace(
            get_project=AsyncMock(
                side_effect={"one": SimpleNamespace(name="Project One")}.get
            )
        ),
    )


async def _register(state: Any, project: str = "two", agent: str = "agent_1") -> Any:
    return await register_agent(agent, "A", "worker", [], state, project_id=project)


async def test_an_id_in_use_is_refused_to_another_project(state: Any) -> None:
    """The reply says who has it, and what to do."""
    reply = await _register(state)

    assert (reply["success"], reply["error_code"]) == (False, "agent_id_in_use")
    assert "Project One" in reply["error"] and "another agent_id" in reply["error"]
    assert state.agent_project_map == {"agent_1": "one"}


async def test_an_agent_registers_again_in_its_own_project(state: Any) -> None:
    """The launcher does so before every card."""
    assert (await _register(state, "one"))["success"] is True


async def test_another_id_is_free(state: Any) -> None:
    """Which is what the refusal asks for."""
    assert (await _register(state, agent="agent_2"))["success"] is True


async def test_the_id_of_a_project_that_is_over_is_free(state: Any) -> None:
    """One run after another with the same names is common."""
    state.board.get_all_tasks.return_value = [_card(TaskStatus.DONE)]

    assert (await _register(state))["success"] is True
    assert state.agent_project_map == {"agent_1": "two"}


async def test_the_id_of_a_project_that_was_removed_is_free(state: Any) -> None:
    """Nobody can work in it any more."""
    state.project_registry.get_project = AsyncMock(return_value=None)

    assert (await _register(state))["success"] is True


async def test_a_board_that_cannot_be_opened_frees_no_id(state: Any) -> None:
    """The project is there, and its agent goes on when the board is back."""
    state.project_manager.get_project_board = AsyncMock(side_effect=OSError("disk"))

    reply = await _register(state)

    assert (reply["success"], reply["error_code"]) == (False, "agent_id_in_use")
    assert "Project One" in reply["error"]


async def test_of_two_that_ask_at_once_one_gets_the_id(state: Any) -> None:
    """Both saw that the project before them was over."""
    state.board.get_all_tasks.return_value = [_card(TaskStatus.DONE)]
    seen = {"agent_1": NOW}
    store = state.registration_persistence

    async def save(record: Any) -> None:
        await asyncio.sleep(0)
        seen[record["agent_id"]] = datetime.now(timezone.utc)

    async def read() -> Any:
        await asyncio.sleep(0.01)
        return [_card(TaskStatus.DONE)]

    store.save = save
    store.last_seen = Mock(side_effect=lambda agent: seen[agent])
    state.board.get_all_tasks = read
    others = {
        name: SimpleNamespace(name=f"Project {name}")
        for name in ("one", "two", "three")
    }
    state.project_registry.get_project = AsyncMock(side_effect=others.get)
    boards = {
        name: (
            Mock(
                project_id=name,
                registry_project_id=None,
                get_all_tasks=AsyncMock(return_value=[_card(TaskStatus.TODO)]),
            ),
            f"Project {name}",
        )
        for name in ("two", "three")
    }
    state.project_manager.get_project_board = AsyncMock(
        side_effect=lambda p: boards.get(p, (state.board, "Project One"))
    )

    replies = await asyncio.gather(_register(state, "two"), _register(state, "three"))

    assert sorted(reply["success"] for reply in replies) == [False, True]


@pytest.mark.parametrize("last", [NOW - timedelta(hours=2), None])
async def test_the_id_of_an_agent_that_fell_silent_is_free(
    state: Any, last: Any
) -> None:
    """After the time in which it would lose its card, had it one."""
    state.registration_persistence.last_seen.return_value = last

    assert (await _register(state))["success"] is True


async def test_an_id_that_holds_a_card_is_in_use_however_silent(state: Any) -> None:
    """Its claim is not over, and the card would change projects with it."""
    state.registration_persistence.last_seen.return_value = NOW - timedelta(hours=2)
    state.lease_manager.active_leases = {"one-1": SimpleNamespace(agent_id="agent_1")}

    assert (await _register(state))["success"] is False


class TestAStrangersCallIsNoSignOfLife:
    """Every call with an id counts as its agent's, but not one that takes the id."""

    async def _call(self, state: Any, monkeypatch: Any, project: str) -> None:
        monkeypatch.setattr(
            "mcp.server.fastmcp.FastMCP.call_tool", AsyncMock(return_value={})
        )
        app = HeartbeatFastMCP("t", state=state)
        await app.call_tool(
            "register_agent", {"agent_id": "agent_1", "project_id": project}
        )

    async def test_it_does_not_move_the_clock(
        self, state: Any, monkeypatch: Any
    ) -> None:
        """Or the id would look used at the very moment it is asked for."""
        await self._call(state, monkeypatch, "two")

        state.registration_persistence.touch.assert_not_awaited()
        state.lease_manager.touch_lease.assert_not_awaited()

    async def test_the_agents_own_registration_does(
        self, state: Any, monkeypatch: Any
    ) -> None:
        """It is alive, and keeps its card."""
        await self._call(state, monkeypatch, "one")

        state.registration_persistence.touch.assert_awaited_once_with("agent_1")
        state.lease_manager.touch_lease.assert_awaited_once_with("agent_1")
