"""
Unit tests: ``get_project_status`` describes the caller's project (issue #1014).

Reproduced live on 2026-11-29: with alpha and beta on one server and beta
active, ``get_project_status`` reported beta whether it was called with no
argument, with alpha's ``project_id`` or with alpha's agent. Now a caller can
name its project; with no name the active project is still described, and the
reply's ``project.id`` says which one it is.
"""

from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any, Dict, List, Tuple
from unittest.mock import AsyncMock, MagicMock

import pytest

from src.core.models import Priority, Task, TaskStatus
from src.core.project_registry import ProjectConfig

pytestmark = pytest.mark.unit


def _task(tid: str, status: TaskStatus) -> Task:
    """A minimal card."""
    now = datetime.now(timezone.utc)
    return Task(
        id=tid,
        name=tid,
        description="",
        status=status,
        priority=Priority.MEDIUM,
        assigned_to=None,
        created_at=now,
        updated_at=now,
        due_date=None,
        estimated_hours=1.0,
    )


def _project(pid: str, plain: str) -> ProjectConfig:
    """A SQLite project as ``create_project`` registers it."""
    now = datetime.now(timezone.utc)
    return ProjectConfig(
        id=pid,
        name=f"{plain} - Main Board",
        provider="sqlite",
        provider_config={"project_name": plain},
        created_at=now,
        last_used=now,
    )


ALPHA_TASKS = [
    _task("alpha-seed", TaskStatus.TODO),
    _task("alpha-done", TaskStatus.DONE),
    _task("alpha-busy", TaskStatus.IN_PROGRESS),
]


@pytest.fixture
def alpha_client() -> MagicMock:
    """Alpha's own board: three cards, one done, one in progress."""
    client = MagicMock(name="alpha-client")
    client.get_all_tasks = AsyncMock(return_value=list(ALPHA_TASKS))
    client.get_project_metrics = AsyncMock(
        return_value={
            "total_tasks": 3,
            "completed_tasks": 1,
            "in_progress_tasks": 1,
            "blocked_tasks": 0,
        }
    )
    return client


@pytest.fixture
def state(alpha_client: MagicMock) -> Any:
    """Beta is active; alpha has one registered agent working, beta two."""
    projects = {
        "alpha-id": _project("alpha-id", "repro-alpha"),
        "beta-id": _project("beta-id", "repro-beta"),
    }

    async def board(pid: str) -> Tuple[MagicMock, str]:
        assert pid == "alpha-id", "only alpha's board is opened in these tests"
        return alpha_client, projects[pid].name

    registry = SimpleNamespace(
        get_project=AsyncMock(side_effect=lambda pid: projects.get(pid)),
        list_projects=AsyncMock(return_value=list(projects.values())),
        get_active_project=AsyncMock(return_value=projects["beta-id"]),
    )
    busy: List[str] = ["alpha-busy"]
    return SimpleNamespace(
        project_registry=registry,
        project_manager=SimpleNamespace(
            get_project_board=AsyncMock(side_effect=board),
            get_kanban_client=AsyncMock(
                side_effect=AssertionError("alpha is read from its own board")
            ),
        ),
        refresh_project_state=AsyncMock(
            side_effect=AssertionError("the active state is not refreshed")
        ),
        agent_project_map={"a1": "alpha-id", "b1": "beta-id", "b2": "beta-id"},
        agent_status={
            "a1": SimpleNamespace(current_tasks=busy),
            "b1": SimpleNamespace(current_tasks=[]),
            "b2": SimpleNamespace(current_tasks=["beta-x"]),
        },
        persistence=None,
        project_tasks=[],
    )


async def _status(state: Any, **kwargs: Any) -> Dict[str, Any]:
    from src.marcus_mcp.tools.project import get_project_status

    return dict(await get_project_status(state=state, **kwargs))


class TestProjectStatusOfTheCallersProject:
    """Suite for ``get_project_status`` with a named project."""

    @pytest.mark.asyncio
    async def test_project_id_reports_that_project_not_the_active_one(
        self, state: Any
    ) -> None:
        """The reply's project is alpha."""
        reply = await _status(state, project_id="alpha-id")
        assert (reply["success"], reply["project"]["id"]) == (True, "alpha-id")

    @pytest.mark.asyncio
    async def test_agent_id_reports_the_agents_project(self, state: Any) -> None:
        """An agent's registration names its project."""
        reply = await _status(state, agent_id="a1")
        assert reply["project"]["id"] == "alpha-id"

    @pytest.mark.asyncio
    async def test_the_counts_are_read_from_that_projects_own_board(
        self, state: Any
    ) -> None:
        """Totals come from alpha's board, not the active project's state."""
        project = (await _status(state, project_id="alpha-id"))["project"]
        assert (
            project["total_tasks"],
            project["completed"],
            project["in_progress"],
            project["blocked"],
        ) == (3, 1, 1, 0)

    @pytest.mark.asyncio
    async def test_unfinished_tasks_are_that_projects(self, state: Any) -> None:
        """The two cards alpha has not finished are listed."""
        project = (await _status(state, project_id="alpha-id"))["project"]
        assert sorted(t["id"] for t in project["unfinished_tasks"]) == [
            "alpha-busy",
            "alpha-seed",
        ]

    @pytest.mark.asyncio
    async def test_workers_count_only_that_projects_agents(self, state: Any) -> None:
        """One agent is registered to alpha, and it is working."""
        reply = await _status(state, project_id="alpha-id")
        assert reply["workers"] == {"total": 1, "active": 1, "available": 0}

    @pytest.mark.asyncio
    async def test_the_reply_names_the_project_by_its_registered_name(
        self, state: Any
    ) -> None:
        """Same name list_projects shows, as the active-project reply does."""
        project = (await _status(state, project_id="alpha-id"))["project"]
        assert project["name"] == "repro-alpha - Main Board"

    @pytest.mark.asyncio
    async def test_an_unknown_project_id_is_refused(self, state: Any) -> None:
        """A project the registry does not know is not replaced by the active one."""
        reply = await _status(state, project_id="nope")
        assert (reply["success"], reply["error_code"]) == (False, "project_not_found")

    @pytest.mark.asyncio
    async def test_naming_the_active_project_still_reads_its_own_board(
        self, state: Any, alpha_client: MagicMock
    ) -> None:
        """Codex P2 on PR #1015: a named read never goes through the server's
        shared active-project state, even when the named project is the active
        one, because a concurrent switch_project could swap that state mid-read
        and the reply would pair one project's id with another's counts. (The
        fixture's get_kanban_client and refresh_project_state raise.)"""
        state.project_registry.get_active_project = AsyncMock(
            return_value=await state.project_registry.get_project("alpha-id")
        )
        reply = await _status(state, project_id="alpha-id")
        assert (reply["success"], reply["project"]["id"]) == (True, "alpha-id")
        state.project_manager.get_project_board.assert_awaited_once_with("alpha-id")
