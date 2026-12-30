"""
Unit tests for dependency inference on the pull path (issue #1027).

The kernel guesses dependencies between cards from their names, which is
software-building machinery: a card named "Build the API" probably comes
before "Test the API". It ran on every ``request_next_task``, twice, by
comparing every pair of cards, so a pull on a board of 100 cards took
seconds.

A seeded board, one whose cards were put on it exactly as written through
``create_project(options.tasks)``, already says what depends on what. Nothing
is guessed for it. A board that was not seeded still infers the dependents a
pull reports. Which card is offered no longer rests on a guess on any board
(issue #1163; see ``test_offer_order.py``).
"""

from datetime import datetime, timezone
from typing import List, Optional
from unittest.mock import AsyncMock, Mock

import pytest

from src.config.hybrid_inference_config import HybridInferenceConfig
from src.core.context import Context
from src.core.models import Priority, Task, TaskStatus, board_is_seeded

pytestmark = pytest.mark.unit


def _task(
    task_id: str,
    seeded: bool,
    dependencies: Optional[List[str]] = None,
    name: Optional[str] = None,
) -> Task:
    """Build a card; a seeded one carries the seed's ``source_type``."""
    now = datetime.now(timezone.utc)
    return Task(
        id=task_id,
        name=name or f"Load {task_id}",
        description="",
        status=TaskStatus.TODO,
        priority=Priority.MEDIUM,
        assigned_to=None,
        created_at=now,
        updated_at=now,
        due_date=None,
        estimated_hours=1.0,
        dependencies=dependencies or [],
        labels=["load"],
        source_type="seeded" if seeded else None,
    )


class TestBoardIsSeeded:
    """Telling a seeded board from one that was not."""

    def test_every_card_seeded_is_a_seeded_board(self) -> None:
        """All cards came from a seed spec."""
        assert board_is_seeded([_task("a", True), _task("b", True)]) is True

    def test_a_seeded_card_with_a_source_of_its_own_is_seeded(self) -> None:
        """The mark says so, whatever word the caller gave (issue #989)."""
        card = _task("a", False)
        card.source_type, card.source_context = "planner", {"seeded": True}

        assert board_is_seeded([card, _task("b", True)]) is True

    def test_a_seeded_card_may_use_the_about_cards_word(self) -> None:
        """Only the kernel's own About card, which carries no mark, is left out."""
        card = _task("a", False)
        card.source_type, card.source_context = "project_about", {"seeded": True}

        assert board_is_seeded([card]) is True

    def test_one_card_not_seeded_is_not_a_seeded_board(self) -> None:
        """A card from anywhere else may have unwritten dependencies."""
        assert board_is_seeded([_task("a", True), _task("b", False)]) is False

    def test_empty_board_is_not_a_seeded_board(self) -> None:
        """Nothing was seeded, so nothing is claimed about it."""
        assert board_is_seeded([]) is False

    def test_the_projects_about_card_does_not_stop_a_board_being_seeded(self) -> None:
        """Every created project carries the kernel's own About card.

        It is finished when it is made and no agent ever works it, so it says
        nothing about how the board's work was written. Counting it against
        the board made every real seeded board look unseeded.
        """
        about = _task("about_project", False)
        about.source_type = "project_about"

        assert board_is_seeded([about, _task("a", True), _task("b", True)]) is True

    def test_a_board_holding_only_the_about_card_is_not_a_seeded_board(self) -> None:
        """No seeded card, so nothing is claimed about it."""
        about = _task("about_project", False)
        about.source_type = "project_about"

        assert board_is_seeded([about]) is False


class TestDependentsOnASeededBoard:
    """The dependents the pull reports (``Context._compute_dependencies``)."""

    @pytest.mark.asyncio
    async def test_seeded_board_does_not_infer_its_dependents(self) -> None:
        """What the seed declared is all there is."""
        context = Context(use_hybrid_inference=False)
        context.hybrid_inferer = Mock()
        context.hybrid_inferer.infer_dependencies = AsyncMock()
        tasks = [_task("a", True), _task("b", True, dependencies=["a"])]

        await context._compute_dependencies(tasks, infer_implicit=True)

        context.hybrid_inferer.infer_dependencies.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_seeded_board_reports_its_declared_dependents(self) -> None:
        """What the seed declared is still reported."""
        context = Context(use_hybrid_inference=False)
        tasks = [_task("a", True), _task("b", True, dependencies=["a"])]

        dependents = await context._compute_dependencies(tasks, infer_implicit=True)

        assert dependents == {"a": ["b"]}

    @pytest.mark.asyncio
    async def test_board_that_was_not_seeded_still_infers_its_dependents(self) -> None:
        """A decomposed project keeps its inferred dependents."""
        context = Context(use_hybrid_inference=False)
        context.hybrid_inferer = Mock()
        graph = Mock()
        graph.adjacency_list = {}
        context.hybrid_inferer.infer_dependencies = AsyncMock(return_value=graph)
        tasks = [_task("a", False), _task("b", False)]

        await context._compute_dependencies(tasks, infer_implicit=True)

        context.hybrid_inferer.infer_dependencies.assert_awaited_once()


class TestNoModelIsAskedForDependencies:
    """The kernel's inference goes by its patterns alone (#1198)."""

    def test_the_inferer_gets_no_leave_to_ask(self) -> None:
        """Its answers never arrived whole in eight months; #1059 moves it out."""
        config = HybridInferenceConfig(enable_ai_inference=True)

        context = Context(
            use_hybrid_inference=True, ai_engine=Mock(), hybrid_inference_config=config
        )

        assert context.hybrid_inferer is not None
        assert context.hybrid_inferer.ai_enabled is False
