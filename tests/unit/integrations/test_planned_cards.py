"""
Unit tests: the planner's cards become the list an extension would send (#991).
"""

from datetime import datetime, timezone
from typing import Any, List

import pytest

from src.core.models import Priority, Task, TaskStatus
from src.integrations.planned_cards import DESIGN_RECORD, name_apart, seed_specs_of
from src.integrations.seeded_tasks import build_seeded_tasks

pytestmark = pytest.mark.unit


def _card(card_id: str, name: str = "", **more: Any) -> Task:
    """Build one card as the planner holds it."""
    now = datetime.now(timezone.utc)
    fields = {
        "id": card_id,
        "name": name or f"Card {card_id}",
        "description": f"What {card_id} asks for",
        "status": TaskStatus.TODO,
        "priority": Priority.HIGH,
        "assigned_to": None,
        "created_at": now,
        "updated_at": now,
        "due_date": None,
        "estimated_hours": 0.5,
    }
    return Task(**{**fields, **more})  # type: ignore[arg-type]


def _specs(*cards: Task, option_types: bool = False) -> Any:
    return seed_specs_of(cards, option_types=option_types)


def test_everything_a_card_says_is_in_its_spec() -> None:
    """And the kernel builds the same card from it."""
    card = _card(
        "t1",
        "Build the parser",
        labels=["implementation", "domain:parser"],
        source_type="contract_first",
        source_context={"contract_file": "docs/api.md", "declared_files": ["a.py"]},
        acceptance_criteria=["a blank line is skipped"],
        completion_criteria=["it reads a file"],
        inputs={"case": 1},
    )

    (built,) = build_seeded_tasks(_specs(card), "p")

    for field in (
        "name description status priority labels estimated_hours source_type "
        "acceptance_criteria completion_criteria inputs"
    ).split():
        assert getattr(built, field) == getattr(card, field), field
    assert (card.source_context or {}).items() <= (built.source_context or {}).items()


def test_a_dependency_is_the_other_cards_name() -> None:
    """Or, for a card that is on the board already, its id."""
    specs = _specs(_card("t1", "First"), _card("t2", dependencies=["t1", "on-board"]))

    assert [s.get("depends_on") for s in specs] == [None, ["First", "on-board"]]


def test_two_cards_of_one_name_can_be_told_apart() -> None:
    """The second gets a number, and one that has that name keeps it."""
    specs = _specs(
        _card("a", "Tests"),
        _card("b", "Tests"),
        _card("c", "Tests (2)"),
        _card("d", dependencies=["b"]),
    )

    assert [s["name"] for s in specs[:3]] == ["Tests", "Tests (3)", "Tests (2)"]
    assert specs[3]["depends_on"] == ["Tests (3)"]


@pytest.mark.parametrize("option_types", [True, False])
def test_a_finished_design_starts_done(option_types: bool) -> None:
    """With a type nobody declares, and with the zero hours that it took."""
    design = _card(
        "d",
        "Design it",
        status=TaskStatus.DONE,
        assigned_to="Marcus",
        task_type="design",
        estimated_hours=0.0,
        labels=["design"],
    )

    specs = _specs(design, option_types=option_types)
    (built,) = build_seeded_tasks(specs, "p", declared_types=["design", "implement"])

    assert (built.status, built.task_type, built.estimated_hours) == (
        TaskStatus.DONE,
        DESIGN_RECORD,
        0.0,
    )
    assert built.assigned_to is None


def test_who_waits_for_a_finished_design_waits_for_what_it_waited_for() -> None:
    """Or a build could start before the foundation its design rests on."""
    cards: List[Task] = [
        _card("f", "Foundation"),
        _card("d", "Design it", status=TaskStatus.DONE, dependencies=["f"]),
        _card("b", "Build it", dependencies=["d"]),
    ]

    specs = _specs(*cards)

    assert "depends_on" not in specs[1]
    assert specs[2]["depends_on"] == ["Design it", "Foundation"]
    assert build_seeded_tasks(specs, "p")


@pytest.mark.parametrize(
    ("given", "option_types", "said"),
    [("task", False, "implement"), ("task", True, None), ("chore", True, "chore")],
)
def test_the_planner_types_its_cards_unless_the_option_does(
    given: str, option_types: bool, said: Any
) -> None:
    """The option knows documentation from code by a card's labels."""
    (spec,) = _specs(_card("t", task_type=given), option_types=option_types)

    assert spec.get("task_type") == said


def test_what_json_cannot_carry_is_refused_here() -> None:
    """Not first when the planner runs outside the kernel."""
    with pytest.raises(TypeError):
        _specs(_card("t", source_context={"when": datetime.now(timezone.utc)}))


def test_no_name_of_the_projects_cards_is_used_again() -> None:
    """A design's document has its card's name, and would replace the old one."""
    old, new = build_seeded_tasks([{"name": "Design it"}, {"name": "x"}], "p")
    new.name = "Design It"

    name_apart([new], {old.name})

    # In one case or another: both would be the file ``it.md``.
    assert (old.name, new.name) == ("Design it", "Design It (2)")
