"""
Unit tests: ``create_tasks`` writes to the caller's project (issue #1014).

Reproduced live on 2026-11-29 (``~/marcus-experiments/caller-project-live-check``):
with two projects on one server, alpha then beta, a card added for alpha with
no project name, with ``project_id`` or with ``agent_id`` landed on beta, the
active project, and the reply said success. The name ``create_project``
replied with answered "did you mean", and a call by name switched the
server's active project for every caller.
"""

from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any, Dict, Tuple
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.core.project_registry import ProjectConfig

pytestmark = pytest.mark.unit

SEED = {"tasks": [{"id": "rt-1", "name": "Runtime card", "task_type": "find"}]}


def _project(pid: str, plain: str) -> ProjectConfig:
    """A SQLite project as ``create_project`` registers it."""
    return ProjectConfig(
        id=pid,
        name=f"{plain} - Main Board",
        provider="sqlite",
        provider_config={
            "project_name": plain,
            "project_id": pid,
            "board_id": f"{pid}-board",
        },
        created_at=datetime.now(timezone.utc),
        last_used=datetime.now(timezone.utc),
    )


@pytest.fixture
def boards() -> Dict[str, MagicMock]:
    """One kanban client per project, each scoped to its own project."""
    out = {}
    for pid in ("alpha-id", "beta-id"):
        client = MagicMock(name=f"{pid}-client")
        client.get_all_tasks = AsyncMock(return_value=[])
        client.get_task_by_id = AsyncMock(return_value=None)
        out[pid] = client
    return out


@pytest.fixture
def state(boards: Dict[str, MagicMock]) -> Any:
    """Two projects; beta is active; alpha-agent is registered to alpha."""
    projects = {
        "alpha-id": _project("alpha-id", "repro-alpha"),
        "beta-id": _project("beta-id", "repro-beta"),
    }

    async def board(pid: str) -> Tuple[MagicMock, str]:
        return boards[pid], projects[pid].name

    registry = SimpleNamespace(
        get_project=AsyncMock(side_effect=lambda pid: projects.get(pid)),
        list_projects=AsyncMock(return_value=list(projects.values())),
        get_active_project=AsyncMock(return_value=projects["beta-id"]),
        set_active_project=AsyncMock(
            side_effect=AssertionError("create_tasks must not switch projects")
        ),
    )
    manager = SimpleNamespace(
        get_project_board=AsyncMock(side_effect=board),
        get_kanban_client=AsyncMock(return_value=boards["beta-id"]),
        switch_project=AsyncMock(
            side_effect=AssertionError("create_tasks must not switch projects")
        ),
    )
    return SimpleNamespace(
        project_registry=registry,
        project_manager=manager,
        agent_project_map={"alpha-agent": "alpha-id"},
        subtask_manager=None,
        ai_engine=MagicMock(),
        refresh_project_state=AsyncMock(),
    )


def _creator() -> MagicMock:
    """A project creator that records which board it was given."""
    created = MagicMock()
    created.id, created.name = "rt-1", "Runtime card"
    creator = MagicMock()
    creator.create_tasks_on_board = AsyncMock(return_value=[created])
    return creator


async def _call(state: Any, **kwargs: Any) -> Tuple[Dict[str, Any], MagicMock, Any]:
    """Call create_tasks with a seeded card; return reply, creator, its class."""
    from src.marcus_mcp.tools import nlp as nlp_module

    creator = _creator()
    with patch(
        "src.integrations.nlp_tools.NaturalLanguageProjectCreator",
        return_value=creator,
    ) as cls:
        reply = await nlp_module.create_tasks(
            task_description="runtime card", options=SEED, state=state, **kwargs
        )
    return reply, creator, cls


class TestCreateTasksWritesToTheCallersProject:
    """Suite for the caller-project rule on ``create_tasks``."""

    @pytest.mark.asyncio
    async def test_project_id_puts_the_card_on_that_projects_board(
        self, state: Any, boards: Dict[str, MagicMock]
    ) -> None:
        """The card is created through alpha's own client, not the active one's."""
        reply, creator, cls = await _call(state, project_id="alpha-id")
        assert reply["success"] is True, reply
        assert cls.call_args.kwargs["kanban_client"] is boards["alpha-id"]

    @pytest.mark.asyncio
    async def test_project_id_stamps_the_cards_with_that_project(
        self, state: Any
    ) -> None:
        """task_metadata carries the registry id the agents are registered to."""
        _, creator, _ = await _call(state, project_id="alpha-id")
        assert creator.active_project_id == "alpha-id"

    @pytest.mark.asyncio
    async def test_the_reply_names_the_board_the_card_went_to(self, state: Any) -> None:
        """The reply's board is alpha's, so a caller can check where it landed."""
        reply, _, _ = await _call(state, project_id="alpha-id")
        assert reply["board"]["project_id"] == "alpha-id"

    @pytest.mark.asyncio
    async def test_agent_id_puts_the_card_on_the_agents_project(
        self, state: Any, boards: Dict[str, MagicMock]
    ) -> None:
        """A registered agent's project is the one its registration names."""
        reply, _, cls = await _call(state, agent_id="alpha-agent")
        assert reply["success"] is True, reply
        assert cls.call_args.kwargs["kanban_client"] is boards["alpha-id"]

    @pytest.mark.asyncio
    async def test_the_name_create_project_replied_with_finds_the_project(
        self, state: Any, boards: Dict[str, MagicMock]
    ) -> None:
        """``repro-alpha`` is accepted, not answered with "did you mean"."""
        reply, _, cls = await _call(state, project_name="repro-alpha")
        assert reply["success"] is True, reply
        assert cls.call_args.kwargs["kanban_client"] is boards["alpha-id"]

    @pytest.mark.asyncio
    async def test_a_call_naming_no_project_is_refused(self, state: Any) -> None:
        """K6: the card is not sent to the active project; nothing is created."""
        reply, _, cls = await _call(state)
        assert (reply["success"], reply["error_code"]) == (False, "project_required")
        cls.assert_not_called()

    @pytest.mark.asyncio
    async def test_a_call_for_another_project_leaves_the_active_state_alone(
        self, state: Any
    ) -> None:
        """The in-memory state belongs to the active project; it is not refreshed
        from a write to a different one (and nothing switches projects: the
        fixture's switch methods raise)."""
        await _call(state, project_id="alpha-id")
        state.refresh_project_state.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_a_call_for_the_active_project_refreshes_its_state(
        self, state: Any
    ) -> None:
        """A card on the active project shows up in its state at once."""
        await _call(state, project_id="beta-id")
        state.refresh_project_state.assert_awaited_once()
