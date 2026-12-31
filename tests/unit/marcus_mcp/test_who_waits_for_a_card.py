"""
Unit tests for the cards an agent is told depend on its own (issue #992).

The kernel used to guess them from names and labels as well. A project's check
cards kept the guessing on, so an agent on a project with checks was told of
cards that had nothing to do with its own, in a run of 2026-12-31 of five where
one waited for it.
"""

from types import SimpleNamespace
from typing import Any, Dict, List, Optional

import pytest

from src.core.context import Context, DependentTask
from src.core.models import Task
from src.integrations.seeded_tasks import build_seeded_tasks
from src.integrations.verification_cards import apply_option
from src.marcus_mcp.tools.task import _who_waits_for

pytestmark = pytest.mark.unit


def _told(
    cards: List[Task], asked: int = 0, projects: Optional[Dict[str, str]] = None
) -> List[str]:
    """Return the names an agent is told of when it gets card ``asked``."""
    state: Any = SimpleNamespace(project_tasks=cards, agent_project_map=projects)
    return [card.name for card in _who_waits_for(state, "ann", cards[asked])]


def test_only_a_card_that_says_so_waits() -> None:
    """Names and labels that would have been guessed at, and checks among them."""
    listed = [
        {"name": "Implement the login API", "labels": ["backend", "api"]},
        {"name": "Build the login page frontend", "labels": ["frontend"]},
        {"name": "Test the login API", "labels": ["testing"]},
    ]
    cards = apply_option(
        build_seeded_tasks([{**c, "source_type": "mine"} for c in listed], "p"),
        {"verification_cards": {"commands": ["true"]}},
    )

    assert _told(cards) == ["Verify: Implement the login API"]


@pytest.mark.parametrize(
    ("projects", "told"),
    [({"ann": "p-1"}, ["mine", "nobody's"]), ({}, ["mine", "nobody's", "other"])],
)
def test_the_cards_of_another_project_are_left_out(
    projects: Dict[str, str], told: List[str]
) -> None:
    """Cards are never told of across projects; one of no project is anybody's."""
    names = ["asked", "mine", "nobody's", "other"]
    cards = build_seeded_tasks([{"name": n} for n in names], "p")
    for card, project in zip(cards, ["p-1", "p-1", None, "p-2"]):
        card.project_id = project
        card.dependencies = [] if card.name == "asked" else [cards[0].id]

    assert _told(cards, projects=projects) == told


def test_a_card_handed_out_again_has_no_more_dependents() -> None:
    """The agent would be told of the same card twice."""
    context = Context()
    for wants in ("one thing", "another"):
        context.add_dependency("a", DependentTask("b", "Card b", wants))

    assert [d.expected_interface for d in context.dependencies["a"]] == ["another"]
