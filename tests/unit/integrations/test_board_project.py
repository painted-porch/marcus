"""Unit tests for how a list of cards becomes a project (issue #1058)."""

import json
import sqlite3
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Optional
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.core.models import Priority, TaskStatus
from src.integrations import board_project
from src.integrations.board_project import Plan, about_card, seeded_plan, write_project
from src.integrations.providers.sqlite_kanban import SQLiteKanban
from src.integrations.seeded_tasks import build_seeded_tasks
from src.integrations.verification_cards import KEPT_OPTION_KEY

pytestmark = pytest.mark.unit

SEED = [
    {"name": "Wall", "labels": ["backend"], "estimated_hours": 20},
    {"name": "Torch", "depends_on": ["Wall"], "estimated_hours": 14},
]


@pytest.fixture
def board(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SQLiteKanban:
    """A real board; every record stays in the test's own folder."""
    monkeypatch.setenv("MARCUS_DATA_DIR", str(tmp_path))
    return SQLiteKanban({"db_path": str(tmp_path / "kanban.db")})


@pytest.fixture
def events() -> Any:
    """The agent events written while a test runs."""
    told: List[Any] = []
    with patch.object(
        board_project, "log_agent_event", lambda kind, data: told.append((kind, data))
    ):
        yield told


async def _make(board: Any, plan: Any = None, **options: Any) -> Dict[str, Any]:
    given = {"provider": "sqlite", "tasks": SEED, **options}

    async def make_plan(project_id: Optional[str]) -> Plan:
        if isinstance(plan, Exception):
            raise plan
        return plan or seeded_plan(given)

    return await write_project(
        board,
        description="Build a wall",
        project_name="Fort",
        options=given,
        make_plan=make_plan,
    )


def _history(folder: Path, collection: str) -> List[Dict[str, Any]]:
    try:
        found = sqlite3.connect(folder / "marcus.db").execute(
            "SELECT data FROM persistence WHERE collection = ?", (collection,)
        )
        return [json.loads(row[0]) for row in found]
    except sqlite3.OperationalError:
        return []


class TestTheAboutCard:
    """``about_card``."""

    def test_it_says_what_was_asked_and_lists_every_card(self) -> None:
        """With each card's hours and labels."""
        text = about_card(
            "Build a wall", "Fort", build_seeded_tasks(SEED, "Fort"), {}
        ).description

        assert "## Original Description\n\nBuild a wall\n" in text
        assert (
            "### 1. Wall\n**Description:** Wall\n**Estimated Hours:** 20.0\n"
            "**Labels:** backend\n\n### 2. Torch\n"
        ) in text

    def test_no_agent_can_take_it(self) -> None:
        """It is done from the start, and marked for what it is."""
        card = about_card("d", "Fort", [], {})

        assert (card.name, card.status, card.priority, card.estimated_hours) == (
            "About: Fort",
            TaskStatus.DONE,
            Priority.LOW,
            0,
        )
        assert (card.source_type, card.labels) == ("project_about", ["documentation"])

    @pytest.mark.parametrize("option", [None, {"commands": ["true"]}])
    def test_it_keeps_how_the_cards_are_checked(self, option: Any) -> None:
        """A card that is added later learns it here (issue #1202)."""
        card = about_card("d", "Fort", [], {"verification_cards": option})

        assert (card.source_context or {}).get(KEPT_OPTION_KEY) == option


@pytest.mark.asyncio
class TestTheProject:
    """``write_project``."""

    async def test_the_board_has_the_cards_as_listed_and_the_about_card(
        self, board: SQLiteKanban
    ) -> None:
        """No card more: nothing is planned, split or added."""
        await _make(board)

        names = sorted(card.name for card in await board.get_all_tasks())
        assert names == ["About: Fort", "Torch", "Wall"]

    async def test_the_reply_describes_what_was_written(
        self, board: SQLiteKanban
    ) -> None:
        """The About card counts as a card, and not as work."""
        reply = await _make(board)
        cards = {card.id for card in await board.get_all_tasks()}

        assert set(reply.pop("task_ids")) == cards
        del reply["created_at"], reply["task_breakdown"]
        assert reply == {
            "success": True,
            "project_name": "Fort",
            "tasks_created": 3,
            "phases": ["backend"],
            "estimated_days": 2,
            "dependencies_mapped": 1,
            "risk_level": "low",
            "recommended_agents": 1,
            "confidence": 0.85,
            "actual_decomposer": "explicit",
            "domain": "unknown",
            "structural_category": "unknown",
            "detected_tech_stack": [],
            "intent_fidelity_score": None,
            "coverage_before_fill": None,
            "coverage_after_fill": None,
        }

    async def test_what_the_planner_knows_is_in_the_reply(
        self, board: SQLiteKanban
    ) -> None:
        """The server keeps it with the project's costs."""
        plan = Plan(SEED, "contract_first", "take care", "game", "tool", ["python"], 1)

        reply = await _make(board, plan)

        assert (reply["actual_decomposer"], reply["warnings"], reply["domain"]) == (
            "contract_first",
            ["take care"],
            "game",
        )
        assert (reply["detected_tech_stack"], reply["intent_fidelity_score"]) == (
            ["python"],
            1,
        )

    @pytest.mark.parametrize(("checked", "told"), [(False, True), (True, False)])
    async def test_whoever_lists_code_that_nobody_checks_is_told(
        self, board: SQLiteKanban, checked: bool, told: bool
    ) -> None:
        """The kernel reviews no code (#976)."""
        more = {"verification_cards": {"commands": ["true"]}} if checked else {}
        code = [{"name": "Wall", "labels": ["implementation"]}]

        reply = await _make(board, tasks=code, **more)

        assert ("warnings" in reply) is told

    async def test_the_planning_has_a_beginning_and_an_end(
        self, board: SQLiteKanban, events: List[Any]
    ) -> None:
        """Cato draws the time between them; the About card is not work."""
        await _make(board)

        assert events == [
            ("planning_start", {"project_name": "Fort", "description_length": 12}),
            ("planning_end", {"project_name": "Fort", "task_count": 2}),
        ]

    async def test_cards_that_start_done_are_done_in_the_history(
        self, board: SQLiteKanban, tmp_path: Path
    ) -> None:
        """Or Cato would show them as never worked on."""
        await _make(board, tasks=[{"name": "Fact", "status": "done"}, {"name": "Wall"}])

        done = {
            row["task_name"]: (row["agent_id"], row["success"])
            for row in _history(tmp_path, "task_outcomes")
        }
        assert done == {
            "About: Fort": ("system", True),
            "Fact": ("Marcus", True),
            "Marcus Planning: Fort": ("Marcus", True),
        }

    async def test_a_plan_that_fails_leaves_no_card_and_no_record(
        self, board: SQLiteKanban, tmp_path: Path
    ) -> None:
        """Whoever asked is told why."""
        reply = await _make(board, RuntimeError("the model is down"))

        assert (reply["success"], await board.get_all_tasks()) == (False, [])
        assert "the model is down" in json.dumps(reply)
        assert _history(tmp_path, "task_outcomes") == []

    async def test_a_failure_after_the_planning_is_recorded_as_one(
        self, board: SQLiteKanban, tmp_path: Path
    ) -> None:
        """Written once, when it is known how it ended."""
        create = board.create_task

        async def refuse(data: Dict[str, Any]) -> Any:
            if data["name"].startswith("About"):
                raise OSError("the disk is full")
            return await create(data)

        with patch.object(board, "create_task", refuse):
            reply = await _make(board)

        (planning,) = _history(tmp_path, "task_outcomes")
        assert (reply["success"], planning["success"]) == (False, False)
        assert "the disk is full" in planning["blockers"][0]

    async def test_a_history_that_fails_does_not_stop_the_project(
        self, board: SQLiteKanban
    ) -> None:
        """The cards are on the board by then."""
        broken = patch(
            "src.core.persistence.SQLitePersistence", side_effect=OSError("read only")
        )
        with broken:
            reply = await _make(board)

        assert reply["success"] is True, reply

    async def test_another_board_is_set_up_by_its_own_provider(self) -> None:
        """Planka's client forgets the project it had, or it would write there."""
        client = SimpleNamespace(project_id="old", board_id="old")
        planka = SimpleNamespace(client=client)
        setup = MagicMock()
        setup.return_value.setup_new_project = AsyncMock()

        with patch("src.integrations.project_auto_setup.ProjectAutoSetup", setup):
            found = await board_project._make_room(
                planka, "Fort", {"provider": "planka"}
            )

        asked = setup.return_value.setup_new_project.await_args.kwargs
        assert (asked["kanban_client"], asked["provider"]) == (client, "planka")
        assert (found, client.project_id, client.board_id) == (None, None, None)
