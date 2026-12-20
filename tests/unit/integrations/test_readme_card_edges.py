"""
Unit tests: the decomposer makes every README card wait for the rest (issue #961).

Until step 28 the kernel held back any card whose name contains "README"
while under 90% of the other cards were done and another card could be
offered. Larry decided on 2026-12-20 to delete that kernel rule and to have
the decomposer write the order onto the board instead: every README card it
creates depends on every other card the rule counted, as its own README card
(``documentation_tasks.py``) already did. These tests pin that wiring.
"""

from datetime import datetime, timezone
from typing import List, Optional
from unittest.mock import patch

import pytest

from src.core.models import Priority, Task, TaskStatus
from src.integrations.documentation_tasks import (
    enhance_project_with_documentation,
    wire_readme_dependencies,
)

pytestmark = pytest.mark.unit

NOW = datetime(2026, 12, 20, tzinfo=timezone.utc)


def _card(
    card_id: str,
    name: str,
    *,
    labels: Optional[List[str]] = None,
    deps: Optional[List[str]] = None,
) -> Task:
    """One card as the decomposer holds it before it reaches the board."""
    return Task(
        id=card_id,
        name=name,
        description="",
        status=TaskStatus.TODO,
        priority=Priority.MEDIUM,
        labels=labels or [],
        dependencies=deps or [],
        estimated_hours=1.0,
        assigned_to=None,
        created_at=NOW,
        updated_at=NOW,
        due_date=None,
    )


class TestWireReadmeDependencies:
    """``wire_readme_dependencies`` gives README cards their edges."""

    def test_a_readme_card_depends_on_every_counted_card(self) -> None:
        """A README card the model wrote as an ordinary card waits for the rest."""
        cards = [
            _card("a", "Build the parser"),
            _card("b", "Build the printer", deps=["a"]),
            _card("r", "Write README with run instructions", deps=["a"]),
        ]

        wire_readme_dependencies(cards)

        assert sorted(cards[2].dependencies) == ["a", "b"]

    def test_cards_the_old_rule_did_not_count_get_no_edge(self) -> None:
        """Documentation, final and verification cards, and other README cards."""
        cards = [
            _card("a", "Build the parser"),
            _card("d", "Write the API guide", labels=["documentation"]),
            _card("f", "Final review", labels=["final"]),
            _card("v", "Verify the build", labels=["verification"]),
            _card("r2", "Update the README badges"),
            _card("r", "Write the README"),
        ]

        wire_readme_dependencies(cards)

        assert cards[-1].dependencies == ["a"]

    def test_no_edge_is_added_that_would_make_a_cycle(self) -> None:
        """A card that already waits on the README card is not made its dependency."""
        cards = [
            _card("a", "Build the parser"),
            _card("r", "Write the README"),
            _card("p", "Publish the package", deps=["x"]),
            _card("x", "Package the docs", deps=["r"]),
        ]

        wire_readme_dependencies(cards)

        assert cards[1].dependencies == ["a"]

    def test_existing_edges_are_kept_and_not_repeated(self) -> None:
        """Running it twice changes nothing the second time."""
        cards = [
            _card("a", "Build the parser"),
            _card("b", "Build the printer"),
            _card("r", "Write the README", deps=["a", "z"]),
        ]

        wire_readme_dependencies(cards)
        wire_readme_dependencies(cards)

        assert cards[2].dependencies == ["a", "z", "b"]

    def test_cards_that_are_not_readme_cards_are_untouched(self) -> None:
        """Only README cards gain edges."""
        cards = [
            _card("a", "Build the parser"),
            _card("b", "Build the printer", deps=["a"]),
            _card("r", "Write the README"),
        ]

        wire_readme_dependencies(cards)

        assert (cards[0].dependencies, cards[1].dependencies) == ([], ["a"])


class TestEveryPathOutWiresTheReadmeCard:
    """``enhance_project_with_documentation`` wires README cards on every return."""

    def test_when_no_documentation_card_is_added(self) -> None:
        """The model's own README card is wired even when Marcus adds none."""
        cards = [_card("a", "Build the parser"), _card("r", "Write the README")]

        with patch(
            "src.integrations.adaptive_documentation.AdaptiveDocumentationGenerator"
            ".should_add_documentation",
            return_value=False,
        ):
            out = enhance_project_with_documentation(cards, "desc", "demo")

        assert next(c for c in out if c.id == "r").dependencies == ["a"]

    def test_when_a_documentation_card_is_added(self) -> None:
        """A README card the model wrote also waits for every other counted card."""
        cards = [
            _card("a", "Implement the parser", labels=["type:implementation"]),
            _card("r", "Write README with run instructions"),
        ]

        out = enhance_project_with_documentation(cards, "desc", "demo")

        assert "a" in next(c for c in out if c.id == "r").dependencies
