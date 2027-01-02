"""
Unit tests: a tool that describes a project says which, and takes its name.

With several projects on one server "the project" was whichever was open, and
no reply said so (issue #1227). What an agent records goes to the project it is
about, never to the open one (issue #1169).
"""

from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any, Awaitable, Callable, Dict, List, Optional
from unittest.mock import AsyncMock, Mock

import pytest

from src.core.assignment_lease import AssignmentLease
from src.core.context import Context
from src.core.models import Priority, Task, TaskStatus
from src.marcus_mcp.project_desk import state_to_describe
from src.marcus_mcp.tools.agent import list_registered_agents
from src.marcus_mcp.tools.attachment import log_artifact
from src.marcus_mcp.tools.board_health import (
    check_board_health,
    check_task_dependencies,
)
from src.marcus_mcp.tools.context import log_decision
from src.marcus_mcp.tools.diagnostics import diagnose_project
from src.marcus_mcp.tools.project_stall_analyzer import capture_project_stall_snapshot
from src.marcus_mcp.tools.scheduling import (
    get_desired_agent_count,
    get_optimal_agent_count,
)
from src.marcus_mcp.tools.system import check_assignment_health
from src.marcus_mcp.tools.task import get_all_board_tasks

pytestmark = [pytest.mark.unit, pytest.mark.asyncio]

NOW = datetime.now(timezone.utc)


def _card(
    card_id: str, project: str, status: TaskStatus = TaskStatus.TODO, **more: Any
) -> Task:
    return Task(
        id=card_id,
        name=card_id,
        description="",
        status=status,
        priority=Priority.MEDIUM,
        assigned_to=more.pop("assigned_to", None),
        created_at=NOW,
        updated_at=NOW,
        due_date=None,
        estimated_hours=1.0,
        project_id=project,
        **more,
    )


def _board(project: str, cards: List[Task]) -> Mock:
    return Mock(
        project_id=project,
        registry_project_id=None,
        get_all_tasks=AsyncMock(return_value=cards),
        add_comment=AsyncMock(return_value=True),
        get_attachments=AsyncMock(return_value={"success": False}),
    )


@pytest.fixture
def state(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """A server with ``open`` open, and ``mine``, where ``worker`` holds ``m-1``."""
    held = {"status": TaskStatus.IN_PROGRESS, "assigned_to": "worker"}
    boards = {
        "open": _board("open", [_card("o-1", "open")]),
        "mine": _board(
            "mine",
            [_card("m-1", "mine", **held), _card("m-2", "mine", dependencies=["m-1"])],
        ),
    }
    projects = {
        name: SimpleNamespace(id=name, name=f"{name.title()} - Main Board")
        for name in boards
    }
    lease = AssignmentLease("m-1", "worker", NOW, NOW, NOW, project_id="mine")
    history = SimpleNamespace(
        append_artifact=AsyncMock(), append_decision=AsyncMock(), rows=[]
    )
    monkeypatch.setattr(
        "src.marcus_mcp.tools.attachment.ProjectHistoryPersistence", lambda: history
    )
    return SimpleNamespace(
        boards=boards,
        config=SimpleNamespace(),
        project_tasks=[],
        kanban_client=boards["open"],
        desks={},
        log_event=Mock(),
        agent_project_map={"worker": "mine"},
        agent_status={
            "worker": SimpleNamespace(
                worker_id="worker",
                name="worker",
                role="w",
                skills=[],
                current_tasks=[],
                completed_tasks_count=0,
                capacity=40,
            )
        },
        agent_tasks={"worker": SimpleNamespace(task_id="m-1", assigned_to="worker")},
        tasks_being_assigned=set(),
        lease_manager=Mock(
            active_leases={"m-1": lease},
            get_lease_statistics=Mock(return_value={"total_active": 1}),
        ),
        assignment_monitor=Mock(
            _running=True,
            get_monitoring_stats=Mock(
                return_value={"monitoring": True, "reversion_counts": {}}
            ),
        ),
        assignment_persistence=Mock(
            load_assignments=AsyncMock(
                return_value={
                    "worker": {"task_id": "m-1", "task_data": {"project_id": "mine"}}
                }
            )
        ),
        project_registry=Mock(
            get_project=AsyncMock(side_effect=projects.get),
            get_active_project=AsyncMock(return_value=projects["open"]),
        ),
        project_manager=SimpleNamespace(
            get_project_board=AsyncMock(
                side_effect=lambda p: (
                    (boards[p], projects[p].name) if p in boards else None
                )
            )
        ),
        project_history_persistence=history,
        current_project_id="open",
        current_project_name="Open - Main Board",
        context=Context(),
    )


OPEN = {"id": "open", "name": "Open - Main Board"}
MINE = {"id": "mine", "name": "Mine - Main Board"}

#: The tools that describe a project, and how to ask each for one.
TOOLS: Dict[str, Callable[[Any, Optional[str]], Awaitable[Dict[str, Any]]]] = {
    "diagnose_project": lambda s, p: diagnose_project(s, project_id=p),
    "capture_stall_snapshot": lambda s, p: capture_project_stall_snapshot(
        s, project_id=p
    ),
    "check_board_health": lambda s, p: check_board_health(s, project_id=p),
    "check_assignment_health": lambda s, p: check_assignment_health(s, project_id=p),
    "get_optimal_agent_count": lambda s, p: get_optimal_agent_count(
        state=s, project_id=p
    ),
    "get_desired_agent_count": lambda s, p: get_desired_agent_count(
        state=s, project_id=p
    ),
    "get_all_board_tasks": lambda s, p: get_all_board_tasks("", p or "", s),
}


@pytest.fixture(autouse=True)
def _files(monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> None:
    """A snapshot is a file; it goes where nobody minds."""
    monkeypatch.chdir(tmp_path)


@pytest.mark.parametrize("tool", TOOLS)
@pytest.mark.parametrize(
    "asked, described", [(None, OPEN), ("mine", MINE)], ids=["open", "named"]
)
async def test_the_reply_names_the_project_it_describes(
    state: Any, tool: str, asked: Optional[str], described: Dict[str, str]
) -> None:
    """The open one when none is named, and the named one without opening it."""
    reply = await TOOLS[tool](state, asked)

    assert reply["success"] is True, reply
    assert reply["project"] == described
    assert state.kanban_client is state.boards["open"]


@pytest.mark.parametrize("tool", TOOLS)
async def test_an_unknown_project_is_refused(state: Any, tool: str) -> None:
    """Another project's answer would be worse than none."""
    reply = await TOOLS[tool](state, "no such project")

    assert (reply["success"], reply["error_code"]) == (False, "project_not_found")


async def test_a_project_whose_board_cannot_be_opened_is_refused(state: Any) -> None:
    """It is known, and there is nothing to read."""
    state.project_manager.get_project_board = AsyncMock(side_effect=OSError("disk"))

    _, _, refusal = await state_to_describe(state, "a_tool", "mine")

    assert refusal is not None and refusal["error_code"] == "board_unavailable"


async def test_the_cards_are_those_of_the_project(state: Any) -> None:
    """A project with a board file of its own had no cards here."""
    reply = await get_all_board_tasks("", "mine", state)

    assert [card["id"] for card in reply["tasks"]] == ["m-1", "m-2"]


async def test_the_dependencies_of_a_card_are_found_in_its_project(state: Any) -> None:
    """The card names the project."""
    reply = await check_task_dependencies("m-2", state)

    assert reply["project"] == MINE
    assert [card["id"] for card in reply["depends_on"]] == ["m-1"]


async def test_another_projects_claims_are_no_fault_of_this_one(state: Any) -> None:
    """They were "in persistence but not assigned in kanban"."""
    both = [
        await check_assignment_health(state, project_id=p) for p in ("open", "mine")
    ]

    assert [(reply["healthy"], reply["issues"]) for reply in both] == [(True, [])] * 2


async def test_a_held_card_is_no_zombie(state: Any) -> None:
    """The snapshot advised to take it from its agent (#1178)."""
    reply = await capture_project_stall_snapshot(state, project_id="mine")

    assert "ombie" not in str(reply["snapshot"]["diagnostic_report"])


async def test_an_agent_is_listed_with_its_project(state: Any) -> None:
    """Several projects' agents are on one list."""
    (agent,) = (await list_registered_agents(state))["agents"]

    assert agent["project_id"] == "mine"


class TestRecords:
    """What an agent records is filed where the work is (#1169)."""

    async def _log(self, state: Any, tmp_path: Any, card: str) -> Any:
        reply = await log_artifact(
            card, "a.md", "text", "documentation", str(tmp_path), state=state
        )
        assert reply["success"] is True, reply
        return state.project_history_persistence.append_artifact.await_args.args

    async def test_a_document_without_an_author_goes_to_its_cards_project(
        self, state: Any, tmp_path: Any
    ) -> None:
        """It went to the open project, and its author was unknown."""
        project_id, name, filed = await self._log(state, tmp_path, "m-1")

        assert (project_id, name) == ("mine", "Mine - Main Board")
        assert (filed.agent_id, filed.project_id) == ("worker", "mine")

    async def test_a_card_nobody_had_has_an_unknown_author(
        self, state: Any, tmp_path: Any
    ) -> None:
        """Nobody is named who did not hold it."""
        project_id, _, filed = await self._log(state, tmp_path, "m-2")

        assert (project_id, filed.agent_id) == ("mine", "unknown")

    async def test_a_document_for_no_card_is_filed_as_before(
        self, state: Any, tmp_path: Any
    ) -> None:
        """There is no card that could say where it belongs."""
        project_id, _, filed = await self._log(state, tmp_path, "nowhere")

        assert (project_id, filed.agent_id) == ("open", "unknown")

    async def test_a_decision_has_its_agents_project(self, state: Any) -> None:
        """In the context too, which the cards behind it read."""
        await log_decision("worker", "m-1", "a list because it is short", state)

        assert [d.project_id for d in state.context.decisions] == ["mine"]

    async def test_a_stranger_decides_nothing(self, state: Any) -> None:
        """The reply said it was kept, and the log that it was not."""
        reply = await log_decision("stranger", "m-1", "a list because", state)

        assert (reply["success"], reply["error_code"]) == (
            False,
            "agent_not_registered",
        )
        assert state.context.decisions == []

    async def test_a_decision_without_a_project_gets_none(self) -> None:
        """It got the one that was open."""
        context = Context()

        decision = await context.log_decision("a", "t", "what", "why", "impact")

        assert decision.project_id is None
