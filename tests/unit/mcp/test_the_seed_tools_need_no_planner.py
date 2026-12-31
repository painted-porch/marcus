"""
Unit tests: the kernel's ways to write a card work without the planner.

``create_project`` with ``options.tasks`` and ``create_tasks`` put cards on a
board as they are given. The planner, which turns a description into cards,
moves to a repository of its own, so nothing of it may be loaded for them
(issue #1058). Work added by describing it is planned, and then takes the same
way to the same project's board (issue #1164).
"""

import sys
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.core.project_registry import ProjectConfig
from src.integrations.board_project import Plan
from src.integrations.providers.sqlite_kanban import SQLiteKanban
from src.marcus_mcp.tools import nlp

pytestmark = [pytest.mark.unit, pytest.mark.asyncio]

PLANNER = "src.integrations.nlp_tools"
SEED = [{"name": "Wall"}, {"name": "Torches", "depends_on": ["Wall"]}]


class _Server:
    """As much of the server as the two tools use, on a real SQLite board."""

    def __init__(self, folder: Path) -> None:
        self.board = SQLiteKanban({"db_path": str(folder / "kanban.db")})
        self.projects: Dict[str, ProjectConfig] = {}
        self.ai_engine = MagicMock()
        self.agent_project_map: Dict[str, str] = {}
        self.refresh_project_state = AsyncMock()
        self.project_registry = SimpleNamespace(
            get_project=AsyncMock(side_effect=self.projects.get),
            get_active_project=AsyncMock(return_value=None),
        )
        self.project_manager = SimpleNamespace(
            get_project_board=AsyncMock(side_effect=self._board_of)
        )

    async def _board_of(self, project_id: str) -> Any:
        return self.board, self.projects[project_id].name

    async def with_project(self, *cards: Dict[str, Any], **options: Any) -> str:
        """Write a project of these cards, and register it."""
        from src.integrations.board_project import seeded_plan, write_project

        given = {"provider": "sqlite", "tasks": list(cards), **options}

        async def plan(_: Any) -> Plan:
            return seeded_plan(given)

        reply = await write_project(
            self.board, description="d", project_name="p", options=given, make_plan=plan
        )
        assert reply["success"], reply
        project_id = str(self.board.project_id)
        now = datetime.now(timezone.utc)
        self.projects[project_id] = ProjectConfig(
            id=project_id,
            name="p",
            provider="sqlite",
            provider_config={"project_id": project_id, "board_id": "b"},
            created_at=now,
            last_used=now,
        )
        return project_id

    async def cards(self) -> Dict[str, Any]:
        """Every card on the board, by name."""
        return {card.name: card for card in await self.board.get_all_tasks()}


@pytest.fixture
def server(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> _Server:
    """A server whose records stay in the test's own folder."""
    monkeypatch.setenv("MARCUS_DATA_DIR", str(tmp_path))
    return _Server(tmp_path)


async def test_cards_are_added_without_the_planner(server: _Server) -> None:
    """``create_tasks`` with a list, when the planner cannot be imported."""
    project = await server.with_project({"name": "Floor"})

    with patch.dict(sys.modules, {PLANNER: None}):
        reply = await nlp.create_tasks(
            task_description="more",
            project_id=project,
            options={"tasks": SEED},
            state=server,
        )

    cards = await server.cards()
    assert reply["success"] is True, reply
    assert cards["Torches"].dependencies == [cards["Wall"].id]


async def test_a_listed_project_never_reaches_for_the_planner(
    server: _Server, tmp_path: Path
) -> None:
    """``create_project`` with a list, when the planner cannot be imported."""
    with (
        patch.dict(sys.modules, {PLANNER: None}),
        patch.object(nlp, "open_board_for_new_project", AsyncMock()) as opened,
        patch.object(nlp, "register_new_project", AsyncMock(return_value="reg-1")),
        patch.object(nlp, "open_new_project", AsyncMock()),
        patch.object(nlp, "_store_config_snapshot", AsyncMock()),
    ):
        opened.return_value = server.board
        reply = await nlp._create_project_inner(
            "d",
            "listed without a planner",
            {"provider": "sqlite", "project_root": str(tmp_path), "tasks": SEED},
            MagicMock(),
        )

    assert (reply["success"], reply["actual_decomposer"]) == (True, "explicit"), reply


def _planner(*specs: Dict[str, Any], warning: str = "") -> Any:
    """Stand in for the planner's class; it answers with these cards."""
    planner = MagicMock()
    planner.return_value.plan = AsyncMock(
        return_value=Plan(specs=list(specs), made_by="feature_based", warning=warning)
    )
    planner.return_value.record_design = AsyncMock(return_value=None)
    return patch(f"{PLANNER}.NaturalLanguageProjectCreator", planner)


async def _describe(server: _Server, project: str) -> Dict[str, Any]:
    return await nlp.create_tasks(
        task_description="Add a search page", project_id=project, state=server
    )


async def test_described_work_joins_the_project_it_is_for(server: _Server) -> None:
    """Issue #1164: it went into a project of its own, and hid the first one."""
    project = await server.with_project({"name": "one card"})

    with _planner({"name": "Search page"}):
        reply = await _describe(server, project)

    cards = await server.cards()
    assert reply["tasks"] == [{"id": cards["Search page"].id, "name": "Search page"}]
    assert {card.project_id for card in cards.values()} == {project}
    assert len([name for name in cards if name.startswith("About")]) == 1


async def test_described_work_is_checked_when_the_project_is(server: _Server) -> None:
    """As a card added by a list is, or its work would never be merged."""
    checks = {"verification_cards": {"commands": ["true"]}}
    project = await server.with_project({"name": "one card"}, **checks)

    with _planner({"name": "Search page", "task_type": "implement"}):
        await _describe(server, project)

    cards = await server.cards()
    check = cards["Verify: Search page"]
    assert check.inputs["implement_card"] == cards["Search page"].id


async def test_what_the_planner_warns_of_is_in_the_reply(server: _Server) -> None:
    """Nobody reads the server's log."""
    project = await server.with_project({"name": "one card"})

    with _planner({"name": "Search page"}, warning="nobody checks this"):
        reply = await _describe(server, project)

    assert reply["warnings"] == ["nobody checks this"]


@pytest.mark.parametrize(
    ("options", "given"),
    [({}, "standard"), ({"complexity": "prototype"}, "prototype")],
)
async def test_the_planner_hears_how_large_a_project_to_plan(
    server: _Server, options: Dict[str, Any], given: str
) -> None:
    """``options.complexity``, or standard."""
    project = await server.with_project({"name": "one card"})

    with _planner({"name": "Search page"}) as planner:
        await nlp.create_tasks(
            task_description="d", project_id=project, options=options, state=server
        )

    assert planner.call_args.kwargs["complexity"] == given


async def test_the_planner_hears_of_the_project_it_adds_to(server: _Server) -> None:
    """Its folder for the designs, and its cards, so that no name is used twice."""
    project = await server.with_project({"name": "one card"})
    server.projects[project].provider_config["project_root"] = "/work/fort"

    with _planner({"name": "Search page"}) as planner:
        await _describe(server, project)

    asked = planner.return_value.plan.call_args
    assert asked.args[2]["project_root"] == "/work/fort"
    assert {card.name for card in asked.kwargs["board"]} >= {"one card"}


async def test_only_the_project_says_whether_its_cards_are_checked(
    server: _Server,
) -> None:
    """A caller who asks for checks here gets none, and must hear so."""
    project = await server.with_project({"name": "one card"})
    options = {
        "verification_cards": {"commands": ["true"]},
        "tasks": [{"name": "Search page", "labels": ["implementation"]}],
    }

    reply = await nlp.create_tasks(
        task_description="d", project_id=project, options=options, state=server
    )

    assert "NO VERIFIER" in reply["warnings"][0]


async def test_a_plan_that_names_no_card_is_an_error(server: _Server) -> None:
    """Rather than a success with nothing in it."""
    project = await server.with_project({"name": "one card"})
    specs: List[Dict[str, Any]] = []

    with _planner(*specs):
        reply = await _describe(server, project)

    assert reply["success"] is False
