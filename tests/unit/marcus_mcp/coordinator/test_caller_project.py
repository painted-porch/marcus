"""
Unit tests for ``resolve_caller_project``: which project a tool call is about.

Issue #1014: ``create_tasks`` and ``get_project_status`` used the server's
active project (whichever project was created or switched to last), so on a
server holding several projects a card meant for one landed on another.
ADR-0013 K6 says the active project is never a fallback for a write. The
resolver answers "which project does this caller mean" from what the caller
said: a ``project_id``, an ``agent_id`` (its registration), or a
``project_name``.
"""

from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any, Dict, List, Optional
from unittest.mock import AsyncMock

import pytest

from src.core.project_registry import ProjectConfig
from src.marcus_mcp.coordinator.caller_project import resolve_caller_project

pytestmark = pytest.mark.unit


def _project(pid: str, name: str, plain: Optional[str] = None) -> ProjectConfig:
    """A SQLite project as ``create_project`` registers it."""
    return ProjectConfig(
        id=pid,
        name=f"{plain} - Main Board" if plain else name,
        provider="sqlite",
        provider_config={"project_name": plain or name},
        created_at=datetime.now(timezone.utc),
        last_used=datetime.now(timezone.utc),
    )


@pytest.fixture
def projects() -> List[ProjectConfig]:
    """Two projects; beta was created last, so it is the active one."""
    return [
        _project("alpha-id", "", plain="repro-alpha"),
        _project("beta-id", "", plain="repro-beta"),
    ]


@pytest.fixture
def state(projects: List[ProjectConfig]) -> Any:
    """Server state with a registry, an active project and two agents."""
    by_id: Dict[str, ProjectConfig] = {p.id: p for p in projects}
    registry = SimpleNamespace(
        get_project=AsyncMock(side_effect=lambda pid: by_id.get(pid)),
        list_projects=AsyncMock(return_value=list(projects)),
        get_active_project=AsyncMock(return_value=by_id["beta-id"]),
    )
    return SimpleNamespace(
        project_registry=registry,
        agent_project_map={"alpha-agent": "alpha-id", "beta-agent": "beta-id"},
    )


class TestResolveCallerProject:
    """Suite for the caller-project rule."""

    @pytest.mark.asyncio
    async def test_project_id_resolves_to_that_project_not_the_active_one(
        self, state: Any
    ) -> None:
        """A project_id names the project, whatever is active."""
        found = await resolve_caller_project(
            state, tool="create_tasks", project_id="alpha-id", require=True
        )
        assert (found.error, found.project and found.project.id) == (None, "alpha-id")

    @pytest.mark.asyncio
    async def test_agent_id_resolves_to_the_agents_registered_project(
        self, state: Any
    ) -> None:
        """An agent's registration is the source of its project (K6)."""
        found = await resolve_caller_project(
            state, tool="create_tasks", agent_id="alpha-agent", require=True
        )
        assert found.project is not None and found.project.id == "alpha-id"

    @pytest.mark.asyncio
    async def test_the_name_create_project_replied_with_finds_the_project(
        self, state: Any
    ) -> None:
        """``repro-alpha`` finds the project registered as
        ``repro-alpha - Main Board``."""
        found = await resolve_caller_project(
            state, tool="create_tasks", project_name="repro-alpha", require=True
        )
        assert found.project is not None and found.project.id == "alpha-id"

    @pytest.mark.asyncio
    async def test_the_registered_name_also_finds_the_project(self, state: Any) -> None:
        """The name list_projects shows keeps working."""
        found = await resolve_caller_project(
            state,
            tool="create_tasks",
            project_name="repro-alpha - Main Board",
            require=True,
        )
        assert found.project is not None and found.project.id == "alpha-id"

    @pytest.mark.asyncio
    async def test_a_name_two_projects_share_is_refused_naming_both(
        self, state: Any, projects: List[ProjectConfig]
    ) -> None:
        """Names are not unique (a rerun reuses one); the id is the key."""
        projects.append(_project("alpha-2-id", "", plain="repro-alpha"))
        state.project_registry.list_projects = AsyncMock(return_value=projects)
        found = await resolve_caller_project(
            state, tool="create_tasks", project_name="repro-alpha", require=True
        )
        assert found.error is not None
        assert found.error["error_code"] == "project_ambiguous"
        assert sorted(m["id"] for m in found.error["matches"]) == [
            "alpha-2-id",
            "alpha-id",
        ]

    @pytest.mark.asyncio
    async def test_an_unknown_name_is_refused(self, state: Any) -> None:
        """No similarity guess is ever used as the target."""
        found = await resolve_caller_project(
            state, tool="create_tasks", project_name="repro-alph", require=True
        )
        assert (found.project, found.error and found.error["error_code"]) == (
            None,
            "project_not_found",
        )

    @pytest.mark.asyncio
    async def test_an_unknown_project_id_is_refused(self, state: Any) -> None:
        """A project_id the registry does not know is not silently replaced."""
        found = await resolve_caller_project(
            state, tool="create_tasks", project_id="nope", require=True
        )
        assert found.error is not None and found.error["error_code"] == (
            "project_not_found"
        )

    @pytest.mark.asyncio
    async def test_an_unregistered_agent_is_refused(self, state: Any) -> None:
        """An agent with no registration has no project to write to."""
        found = await resolve_caller_project(
            state, tool="create_tasks", agent_id="ghost", require=True
        )
        assert found.error is not None and found.error["error_code"] == (
            "agent_not_registered"
        )

    @pytest.mark.asyncio
    async def test_selectors_that_disagree_are_refused(self, state: Any) -> None:
        """An agent of alpha naming beta's id is a mistake, not a choice."""
        found = await resolve_caller_project(
            state,
            tool="create_tasks",
            project_id="beta-id",
            agent_id="alpha-agent",
            require=True,
        )
        assert found.error is not None and found.error["error_code"] == (
            "project_conflict"
        )

    @pytest.mark.asyncio
    async def test_selectors_that_agree_resolve(self, state: Any) -> None:
        """Saying the same project two ways is fine."""
        found = await resolve_caller_project(
            state,
            tool="create_tasks",
            project_id="alpha-id",
            agent_id="alpha-agent",
            project_name="repro-alpha",
            require=True,
        )
        assert found.project is not None and found.project.id == "alpha-id"

    @pytest.mark.asyncio
    async def test_a_write_naming_no_project_is_refused_not_sent_to_the_active_one(
        self, state: Any
    ) -> None:
        """K6: the active project is never a fallback for a write."""
        found = await resolve_caller_project(state, tool="create_tasks", require=True)
        assert (found.project, found.error and found.error["error_code"]) == (
            None,
            "project_required",
        )

    @pytest.mark.asyncio
    async def test_a_read_naming_no_project_describes_the_active_one(
        self, state: Any
    ) -> None:
        """A read with no project in scope reports the active project, and its
        reply carries that project's id, so the caller can see which it is."""
        found = await resolve_caller_project(
            state, tool="get_project_status", require=False
        )
        assert found.project is not None and found.project.id == "beta-id"
        assert found.from_active_project is True
