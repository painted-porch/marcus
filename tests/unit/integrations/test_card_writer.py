"""
Unit tests for how a list of cards gets on a board (issue #1058).

``test_seeded_typed_cards_reach_the_board.py`` holds what a card of a declared
type keeps, and ``test_build_task_data_*.py`` the fields a board is given.
"""

import json
import sqlite3
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, Iterator, List, Optional
from unittest.mock import patch

import pytest

from src.core.error_framework import KanbanIntegrationError
from src.core.models import Task
from src.integrations.card_writer import write_cards
from src.integrations.providers.sqlite_kanban import SQLiteKanban
from src.integrations.seeded_tasks import build_seeded_tasks
from src.integrations.verification_cards import apply_option

pytestmark = [pytest.mark.unit, pytest.mark.asyncio]

RECORDER = "src.cost_tracking.cost_recorder.get_recorder"
CHECKED = {"verification_cards": {"commands": ["true"]}}


class _Names:
    """The cost store, as far as names go."""

    def __init__(self) -> None:
        self.kept: Dict[str, str] = {}

    def record_task_name(self, card_id: str, name: str) -> None:
        self.kept[card_id] = name


@pytest.fixture(autouse=True)
def names(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[_Names]:
    """Keep every record in the test's own folder."""
    monkeypatch.setenv("MARCUS_DATA_DIR", str(tmp_path))
    names = _Names()
    with patch(RECORDER, return_value=SimpleNamespace(store=names)):
        yield names


@pytest.fixture
def board(tmp_path: Path) -> SQLiteKanban:
    """A real board."""
    return SQLiteKanban({"db_path": str(tmp_path / "kanban.db"), "project_id": "p"})


def _cards(*specs: Dict[str, Any], on: Optional[List[Task]] = None) -> List[Task]:
    return build_seeded_tasks(list(specs), "p", existing_tasks=on)


def _refusing(board: SQLiteKanban, name: str) -> Any:
    """Make the board refuse the card of this name."""
    create = board.create_task

    async def refuse(data: Dict[str, Any]) -> Task:
        if data["name"] == name:
            raise ValueError("the disk is full")
        return await create(data)

    return patch.object(board, "create_task", refuse)


async def test_a_dependency_becomes_the_id_the_board_gave(board: SQLiteKanban) -> None:
    """In the reply and on the board alike, and the order stays."""
    made = await write_cards(
        board, _cards({"name": "Wall"}, {"name": "Torch", "depends_on": ["Wall"]}), "p"
    )
    kept = {card.name: card for card in await board.get_all_tasks()}

    assert [card.name for card in made] == ["Wall", "Torch"]
    assert made[1].dependencies == kept["Torch"].dependencies == [made[0].id]


async def test_a_card_can_wait_for_one_that_is_there_already(
    board: SQLiteKanban,
) -> None:
    """Issue #841: such an id is not one of the list's, and is kept."""
    (wall,) = await write_cards(board, _cards({"name": "Wall"}), "p")
    more = _cards({"name": "Torch", "depends_on": ["Wall"]}, on=[wall])

    (torch,) = await write_cards(board, more, "p")

    assert torch.dependencies == [wall.id]


async def test_a_card_that_fails_refuses_the_list(board: SQLiteKanban) -> None:
    """A card that waited for it would be free to take, so whoever asked is told."""
    cards = _cards({"name": "Wall"}, {"name": "Torch", "depends_on": ["Wall"]})

    with _refusing(board, "Wall"), pytest.raises(KanbanIntegrationError) as told:
        await write_cards(board, cards, "p")

    said = told.value.context.custom_context
    assert (said["failed_tasks"], said["created_tasks"]) == (["Wall"], ["Torch"])
    assert "all or nothing" in said["details"]


async def test_a_check_that_fails_refuses_the_list(board: SQLiteKanban) -> None:
    """Without it, the cards after it could start on work nobody checked."""
    cards = apply_option(_cards({"name": "Wall", "labels": ["backend"]}), CHECKED)

    with _refusing(board, "Verify: Wall"):
        with pytest.raises(KanbanIntegrationError):
            await write_cards(board, cards, "p", has_checks=True)


async def test_the_first_error_is_in_the_log(
    board: SQLiteKanban, caplog: pytest.LogCaptureFixture
) -> None:
    """With its traceback: the error that is raised does not carry it (#480)."""
    with _refusing(board, "Wall"), pytest.raises(KanbanIntegrationError):
        await write_cards(board, _cards({"name": "Wall"}), "p")

    told = [line for line in caplog.records if "the disk is full" in line.getMessage()]
    assert told and told[0].exc_info


async def test_a_check_names_its_card_by_the_id_the_board_gave(
    board: SQLiteKanban,
) -> None:
    """Its verifier looks the card up by that id."""
    cards = apply_option(_cards({"name": "Wall", "task_type": "implement"}), CHECKED)

    wall, check = await write_cards(board, cards, "p", has_checks=True)

    kept = await board.get_task_by_id(check.id)
    assert kept is not None and kept.inputs["implement_card"] == wall.id


async def test_the_history_has_the_cards_as_the_board_knows_them(
    board: SQLiteKanban, tmp_path: Path
) -> None:
    """Cato draws the lines between cards from these rows."""
    cards = _cards({"name": "Wall"}, {"name": "Torch", "depends_on": ["Wall"]})
    wall, torch = await write_cards(board, cards, "reg-1")

    rows = {
        key: json.loads(data)
        for key, data in sqlite3.connect(tmp_path / "marcus.db").execute(
            "SELECT key, data FROM persistence WHERE collection = 'task_metadata'"
        )
    }
    assert set(rows) == {wall.id, torch.id}
    assert rows[torch.id]["dependencies"] == [wall.id]
    assert (rows[torch.id]["project_id"], rows[torch.id]["task_type"]) == (
        "reg-1",
        "task",
    )


async def test_each_cards_name_is_kept_beside_its_costs(
    board: SQLiteKanban, names: _Names
) -> None:
    """Or the dashboard would show ids (issue #530)."""
    made = await write_cards(board, _cards({"name": "Wall"}, {"name": "Torch"}), "p")

    assert names.kept == {card.id: card.name for card in made}


@pytest.mark.parametrize("broken", [RECORDER, "src.core.persistence.SQLitePersistence"])
async def test_a_record_that_fails_does_not_stop_the_cards(
    board: SQLiteKanban, broken: str
) -> None:
    """They are on the board by then."""
    with patch(broken, side_effect=RuntimeError("unavailable")):
        made = await write_cards(board, _cards({"name": "Wall"}), "p")

    assert [card.name for card in await board.get_all_tasks()] == [made[0].name]
