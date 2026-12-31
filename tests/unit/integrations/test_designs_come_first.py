"""
Unit tests: the planner finishes its own work before it writes its cards (#991).

It wrote the designs and the project's first files after ``create_project`` had
replied, and then edited cards that were on the board. An extension can create
cards and not edit them, so a card is now complete when it appears.
"""

from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.core.error_framework import BusinessLogicError
from src.core.models import Priority, Task, TaskStatus
from src.integrations import nlp_tools
from src.integrations.board_project import Plan, seeded_plan, write_project
from src.integrations.nlp_tools import NaturalLanguageProjectCreator
from src.integrations.providers.sqlite_kanban import SQLiteKanban

pytestmark = pytest.mark.unit

DESIGN: Dict[str, Dict[str, Any]] = {
    "Design the parser": {
        "artifacts": [
            {"filename": "a.md", "content": "x", "artifact_type": "architecture"}
        ],
        "decisions": [],
    }
}


def _card(card_id: str, name: str, **more: Any) -> Task:
    """Build a card as the planner holds it."""
    now = datetime.now(timezone.utc)
    fields = {
        "id": card_id,
        "name": name,
        "description": f"{name}.",
        "status": TaskStatus.TODO,
        "priority": Priority.HIGH,
        "assigned_to": None,
        "created_at": now,
        "updated_at": now,
        "due_date": None,
        "estimated_hours": 0.5,
    }
    return Task(**{**fields, **more})  # type: ignore[arg-type]


def _planned() -> List[Task]:
    """A design, and the build that waits for it."""
    return [
        _card("d", "Design the parser", labels=["design"]),
        _card("b", "Build the parser", labels=["implementation"], dependencies=["d"]),
    ]


def _models(
    design: Any = DESIGN, files: Any = (True, {"Build the parser": "src/parser.py"})
) -> Any:
    """Answer for the two model calls; an exception is raised."""

    def answer(given: Any) -> AsyncMock:
        failed = isinstance(given, Exception)
        return AsyncMock(
            side_effect=given if failed else None,
            return_value=None if failed else given,
        )

    return patch.multiple(
        nlp_tools,
        _generate_design_content=answer(design),
        _generate_project_scaffold=answer(files),
    )


async def _finish(cards: List[Task], made: Optional[Any] = None) -> Any:
    return await nlp_tools._finish_designs(cards, "d", "p", "/work", made)


class TestThePlannersOwnWork:
    """``_finish_designs``."""

    async def test_the_design_is_done_and_the_build_knows_its_file(self) -> None:
        """Both on the cards themselves, before any board has seen them."""
        design, build = _planned()

        with _models():
            content = await _finish([design, build])

        assert (content, design.status) == (DESIGN, TaskStatus.DONE)
        assert build.source_context == {
            "scaffold_path": "src/parser.py",
            "declared_files": ["src/parser.py"],
        }
        assert "<!-- MARCUS_SCAFFOLD_PATH: src/parser.py -->" in build.description

    async def test_a_design_that_fails_stops_the_project(self) -> None:
        """The build would wait for ever for a design that never came."""
        with _models(design=RuntimeError("model is down")):
            with pytest.raises(RuntimeError):
                await _finish(_planned())

    async def test_a_design_that_came_back_empty_is_named(self) -> None:
        """No error from the model, and no design either."""
        with _models(design={}):
            with pytest.raises(BusinessLogicError, match="Design the parser"):
                await _finish(_planned())

    async def test_without_the_first_files_the_project_goes_on(self) -> None:
        """Agents can start in an empty folder."""
        design, build = _planned()

        with _models(files=RuntimeError("model is down")):
            await _finish([design, build])

        assert (design.status, build.source_context) == (TaskStatus.DONE, None)

    async def test_designs_that_are_there_are_not_written_again(self) -> None:
        """Contract-first planning makes them; only another one is written."""
        cards = [*_planned(), _card("e", "Design the output", labels=["design"])]

        with _models(design={"Design the output": {"artifacts": []}}):
            content = await _finish(cards, DESIGN)
            asked = nlp_tools._generate_design_content.call_args.kwargs["tasks"]  # type: ignore[attr-defined]

        assert ([t.name for t in asked], len(content)) == (["Design the output"], 2)

    async def test_no_first_files_for_a_project_that_has_begun(self) -> None:
        """They would be written over the files that are there (#1164)."""
        design, build = _planned()

        with _models():
            await nlp_tools._finish_designs(
                [design, build], "d", "p", "/work", first_files=False
            )
            nlp_tools._generate_project_scaffold.assert_not_called()  # type: ignore[attr-defined]

        assert (design.status, build.source_context) == (TaskStatus.DONE, None)

    async def test_a_plan_without_designs_asks_no_model(self) -> None:
        """Nor does it get any first files, as before."""
        with _models():
            assert await _finish(_planned()[1:]) == {}
            nlp_tools._generate_project_scaffold.assert_not_called()  # type: ignore[attr-defined]


class _Recorder:
    """Notes what the planner asks of the kernel."""

    def __init__(self, registered: int = 1) -> None:
        self.registered, self.designs = registered, []  # type: ignore[var-annotated]

    async def publish(self, *_: Any) -> bool:
        return False

    async def record_design(self, content: Any, root: Any) -> Dict[str, int]:
        self.designs.append((content, root))
        return {"artifacts_registered": self.registered}


async def _create(
    tmp_path: Path, recorder: Any, cards: List[Task], **options: Any
) -> Any:
    """Make a project of ``cards`` on a real SQLite board; no model is asked."""
    board = SQLiteKanban({"db_path": str(tmp_path / "kanban.db")})
    given = {"provider": "sqlite", "project_root": str(tmp_path), **options}
    with (
        patch.object(nlp_tools, "AdvancedPRDParser"),
        patch.object(nlp_tools, "BoardAnalyzer"),
        patch.object(nlp_tools, "ContextDetector"),
    ):
        planner = NaturalLanguageProjectCreator(MagicMock(), recorder=recorder)
    facts = {"_actual_decomposer": "feature_based", "_project_domain": "cli"}
    facts |= {"_project_structural_category": "tool"}
    vars(planner).update(facts, _project_detected_tech_stack=[])
    vars(planner).update(
        dict.fromkeys(
            (
                "_project_intent_fidelity_score",
                "_project_coverage_before_fill",
                "_project_coverage_after_fill",
            )
        )
    )
    planner.process_natural_language = AsyncMock(return_value=cards)  # type: ignore[method-assign]
    planner._augment_tasks = AsyncMock(return_value=cards)  # type: ignore[method-assign]
    board.update_task = AsyncMock(side_effect=AssertionError("a card was edited"))  # type: ignore[method-assign]
    plans: List[Plan] = []

    async def make_plan(project_id: Optional[str]) -> Plan:
        plans.append(
            seeded_plan(given)
            if "tasks" in given
            else await planner.plan("d", "p", given, project_id)
        )
        return plans[0]

    reply = await write_project(
        board, description="d", project_name="p", options=given, make_plan=make_plan
    )
    return planner, board, reply, plans


class TestTheCardsAreCompleteWhenTheyAppear:
    """``write_project`` with the planner, on a real board."""

    async def test_no_card_is_edited_after_it_is_written(self, tmp_path: Path) -> None:
        """The design is done and the build has its file, from the first."""
        with _models():
            _, board, reply, _ = await _create(tmp_path, _Recorder(), _planned())
        cards = {card.name: card for card in await board.get_all_tasks()}
        design, build = cards["Design the parser"], cards["Build the parser"]

        assert reply["success"] is True, reply
        assert (design.status, design.assigned_to, design.task_type) == (
            TaskStatus.DONE,
            None,
            "design-record",
        )
        assert (build.source_context or {})["scaffold_path"] == "src/parser.py"
        assert build.dependencies == [design.id]

    async def test_a_failed_design_leaves_no_card_behind(self, tmp_path: Path) -> None:
        """Whoever asked hears it at once, and can try again."""
        with _models(design=RuntimeError("model is down")):
            _, board, reply, _ = await _create(tmp_path, _Recorder(), _planned())

        assert (reply["success"], await board.get_all_tasks()) == (False, [])

    @pytest.mark.parametrize(("registered", "told"), [(1, False), (0, True)])
    async def test_the_design_is_recorded_when_the_project_is_open(
        self, tmp_path: Path, registered: int, told: bool
    ) -> None:
        """Not before; and if it cannot be, whoever asked is told."""
        recorder = _Recorder(registered)
        with _models():
            creator, *_ = await _create(tmp_path, recorder, _planned())
        before = list(recorder.designs)

        warning = await creator.record_design()

        assert (before, recorder.designs) == ([], [(DESIGN, str(tmp_path))])
        assert bool(warning) is told

    async def test_the_list_alone_makes_the_same_board(self, tmp_path: Path) -> None:
        """What the planner hands over is ``options.tasks``, and nothing else."""
        (tmp_path / "again").mkdir()
        with _models():
            _, board, _, plans = await _create(tmp_path, _Recorder(), _planned())
            _, other, reply, _ = await _create(
                tmp_path / "again", _Recorder(), [], tasks=plans[0].specs
            )

        def look(cards: List[Task]) -> Any:
            names = {c.id: c.name for c in cards}
            return sorted(
                (c.name, c.description, c.status.value, c.task_type, c.labels)
                + (c.priority.value, c.estimated_hours, str(c.source_context))
                + ([names[d] for d in c.dependencies],)
                for c in cards
                if not c.name.startswith("About")
            )

        assert reply["success"] is True, reply
        assert look(await board.get_all_tasks()) == look(await other.get_all_tasks())

    async def test_two_designs_of_one_name_both_reach_their_cards(
        self, tmp_path: Path
    ) -> None:
        """A design is recorded on the card of its name, so names differ first."""
        cards = [*_planned(), _card("d2", "Design the parser", labels=["design"])]
        recorder = _Recorder()

        async def write(tasks: List[Task], **_: Any) -> Dict[str, Any]:
            return {
                t.name: {"artifacts": [t.id]} for t in tasks if "design" in t.labels
            }

        with _models(), patch.object(nlp_tools, "_generate_design_content", write):
            creator, board, *_ = await _create(tmp_path, recorder, cards)
            await creator.record_design()
        on_board = {card.name for card in await board.get_all_tasks()}
        recorded = recorder.designs[0][0]

        assert sorted(d["artifacts"] for d in recorded.values()) == [["d"], ["d2"]]
        assert set(recorded) <= on_board
