"""
Unit tests: the kernel writes the cards it is given, and thinks of none.

``create_project`` and ``create_tasks`` put the list in ``options.tasks`` on a
board as it is. A description alone is refused: turning it into cards is the
work of marcus-software's planner, a program of its own (issue #992), and the
refusal says how to run it.
"""

import shlex
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.core.project_registry import ProjectConfig
from src.integrations.providers.sqlite_kanban import SQLiteKanban
from src.marcus_mcp.tools import nlp

pytestmark = [pytest.mark.unit, pytest.mark.asyncio]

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
        from src.integrations.board_project import write_project

        given = {"provider": "sqlite", "tasks": list(cards), **options}
        reply = await write_project(
            self.board, description="d", project_name="p", options=given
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


async def test_cards_are_added_as_they_are(server: _Server) -> None:
    """``create_tasks`` with a list."""
    project = await server.with_project({"name": "Floor"})

    reply = await nlp.create_tasks(
        task_description="more",
        project_id=project,
        options={"tasks": SEED},
        state=server,
    )

    cards = await server.cards()
    assert reply["success"] is True, reply
    assert cards["Torches"].dependencies == [cards["Wall"].id]


@pytest.mark.parametrize("options", [None, {}, {"complexity": "standard"}])
async def test_a_description_alone_is_refused_with_the_command_to_run(
    tmp_path: Path, options: Any
) -> None:
    """Whoever sent it, a person or a model, can run it as it stands."""
    folder = str(tmp_path / "my work")
    if options is not None:
        options = {**options, "project_root": folder}

    reply = await nlp.create_project("Build it", "It's mine", options, MagicMock())

    command = shlex.split(reply["command"])
    given = dict(zip(command[3:-1:2], command[4:-1:2]))
    assert (reply["success"], reply["error_code"]) == (False, "cards_required")
    assert command[:3] == ["python", "-m", "marcus_software.planner"]
    assert given["--url"].endswith("/mcp") and given["--name"] == "It's mine"
    assert given["--project-root"] == (folder if options else "FOLDER")
    assert reply["command"] in reply["error"]


async def test_nothing_is_touched_for_a_description(tmp_path: Path) -> None:
    """Neither a board nor the folder, and it can be tried again at once."""
    folder = tmp_path / "work"
    options = {"project_root": str(folder)}

    with patch.object(nlp, "open_board_for_new_project", AsyncMock()) as opened:
        replies = [
            await nlp.create_project("Build it", "p", options, MagicMock())
            for _ in range(2)
        ]

    assert [reply["error_code"] for reply in replies] == ["cards_required"] * 2
    assert (opened.await_count, folder.exists()) == (0, False)


async def test_described_work_is_refused_with_the_projects_id(server: _Server) -> None:
    """The planner's ``--add-to`` takes it."""
    project = await server.with_project({"name": "one card"})

    reply = await nlp.create_tasks(
        task_description="Add a search page", project_id=project, state=server
    )

    assert reply["error_code"] == "cards_required"
    assert f"--add-to {project}" in reply["command"]
    assert len(await server.cards()) == 2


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


async def test_an_empty_list_is_an_error(server: _Server) -> None:
    """Rather than a success with nothing in it."""
    project = await server.with_project({"name": "one card"})

    reply = await nlp.create_tasks(
        task_description="d", project_id=project, options={"tasks": []}, state=server
    )

    assert (reply["success"], reply["error_code"]) == (False, "tasks_invalid")
