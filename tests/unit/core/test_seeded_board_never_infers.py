"""
Unit tests for dependency inference on the pull path (issue #1027).

The kernel guesses dependencies between cards from their names, which is
software-building machinery: a card named "Build the API" probably comes
before "Test the API". It ran on every ``request_next_task``, twice, by
comparing every pair of cards, so a pull on a board of 100 cards took
seconds.

A seeded board, one whose cards were put on it exactly as written through
``create_project(options.tasks)``, already says what depends on what. Nothing
is guessed for it. A board that was not seeded still infers, with the
configured limits, once per board and not once per pull.
"""

from datetime import datetime, timezone
from typing import List, Optional
from unittest.mock import AsyncMock, Mock, patch

import pytest

from src.config.hybrid_inference_config import HybridInferenceConfig
from src.core import ai_powered_task_assignment as assignment
from src.core.ai_powered_task_assignment import (
    AITaskAssignmentEngine,
    find_optimal_task_for_agent_ai_powered,
)
from src.core.context import Context
from src.core.models import Priority, Task, TaskStatus, board_is_seeded
from src.intelligence.dependency_inferer import DependencyGraph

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


def _empty_graph() -> Mock:
    graph = Mock(spec=DependencyGraph)
    graph.get_critical_path = Mock(return_value=[])
    return graph


@pytest.fixture(autouse=True)
def _fresh_inference_cache() -> None:
    """Each test starts with no inferred graph remembered."""
    assignment._inferred_graphs.clear()


class TestBoardIsSeeded:
    """Telling a seeded board from one that was not."""

    def test_every_card_seeded_is_a_seeded_board(self) -> None:
        """All cards came from a seed spec."""
        assert board_is_seeded([_task("a", True), _task("b", True)]) is True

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


class TestRankingOnASeededBoard:
    """The pull's ranking of cards (``_analyze_dependencies``)."""

    @pytest.mark.asyncio
    async def test_seeded_board_with_no_dependencies_does_not_infer(self) -> None:
        """No dependency declared means none, not "guess some"."""
        tasks = [_task("a", True), _task("b", True)]
        engine = AITaskAssignmentEngine(Mock(), tasks)
        engine.dependency_inferer.infer_dependencies = AsyncMock()

        await engine._analyze_dependencies(tasks)

        engine.dependency_inferer.infer_dependencies.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_seeded_board_ranks_by_its_declared_dependencies(self) -> None:
        """A card that unblocks another still scores for it."""
        tasks = [_task("a", True), _task("b", True, dependencies=["a"])]
        engine = AITaskAssignmentEngine(Mock(), tasks)

        scores = await engine._analyze_dependencies(tasks)

        assert scores["a"] > scores["b"]

    @pytest.mark.asyncio
    async def test_board_that_was_not_seeded_still_infers(self) -> None:
        """A decomposed project keeps the guess it has always had."""
        tasks = [_task("a", False), _task("b", False)]
        engine = AITaskAssignmentEngine(Mock(), tasks)
        engine.dependency_inferer.infer_dependencies = AsyncMock(
            return_value=_empty_graph()
        )

        await engine._analyze_dependencies(tasks)

        engine.dependency_inferer.infer_dependencies.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_board_with_one_card_that_was_not_seeded_still_infers(self) -> None:
        """A mixed board is not a seeded board."""
        tasks = [_task("a", True), _task("b", False)]
        engine = AITaskAssignmentEngine(Mock(), tasks)
        engine.dependency_inferer.infer_dependencies = AsyncMock(
            return_value=_empty_graph()
        )

        await engine._analyze_dependencies(tasks)

        engine.dependency_inferer.infer_dependencies.assert_awaited_once()


class TestInferenceIsDoneOncePerBoard:
    """A board that infers pays for it once, not on every pull."""

    @pytest.mark.asyncio
    async def test_two_pulls_on_the_same_board_infer_once(self) -> None:
        """Each pull builds a new engine; the inferred graph is remembered."""
        tasks = [_task("a", False), _task("b", False)]
        infer = AsyncMock(return_value=_empty_graph())
        with patch.object(
            assignment.HybridDependencyInferer, "infer_dependencies", infer
        ):
            await AITaskAssignmentEngine(Mock(), tasks)._analyze_dependencies(tasks)
            await AITaskAssignmentEngine(Mock(), tasks)._analyze_dependencies(tasks)

        assert infer.await_count == 1

    @pytest.mark.asyncio
    async def test_a_changed_card_name_infers_again(self) -> None:
        """The guess is made from the cards' words, so new words mean a new guess."""
        infer = AsyncMock(return_value=_empty_graph())
        before = [_task("a", False), _task("b", False)]
        after = [_task("a", False), _task("b", False, name="Test the API")]
        with patch.object(
            assignment.HybridDependencyInferer, "infer_dependencies", infer
        ):
            await AITaskAssignmentEngine(Mock(), before)._analyze_dependencies(before)
            await AITaskAssignmentEngine(Mock(), after)._analyze_dependencies(after)

        assert infer.await_count == 2

    @pytest.mark.asyncio
    async def test_a_changed_status_does_not_infer_again(self) -> None:
        """Closing a card changes no word the guess is made from."""
        infer = AsyncMock(return_value=_empty_graph())
        tasks = [_task("a", False), _task("b", False)]
        with patch.object(
            assignment.HybridDependencyInferer, "infer_dependencies", infer
        ):
            await AITaskAssignmentEngine(Mock(), tasks)._analyze_dependencies(tasks)
            tasks[0].status = TaskStatus.DONE
            await AITaskAssignmentEngine(Mock(), tasks)._analyze_dependencies(tasks)

        assert infer.await_count == 1

    @pytest.mark.asyncio
    async def test_a_remembered_graph_expires(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A guess that fell back during a model failure is made again later."""
        infer = AsyncMock(return_value=_empty_graph())
        tasks = [_task("a", False), _task("b", False)]
        clock = {"now": 1000.0}
        monkeypatch.setattr(assignment.time, "monotonic", lambda: clock["now"])
        with patch.object(
            assignment.HybridDependencyInferer, "infer_dependencies", infer
        ):
            await AITaskAssignmentEngine(Mock(), tasks)._analyze_dependencies(tasks)
            clock["now"] += assignment._INFERRED_GRAPH_TTL_SECONDS + 1
            await AITaskAssignmentEngine(Mock(), tasks)._analyze_dependencies(tasks)

        assert infer.await_count == 2


class TestTheConfiguredLimitsReachTheRanking:
    """``hybrid_inference`` settings used to stop short of this inferer."""

    def test_engine_builds_its_inferer_with_the_given_config(self) -> None:
        """The cap on board size is the configured one, not the default."""
        config = HybridInferenceConfig(max_tasks_for_inference=7)

        engine = AITaskAssignmentEngine(Mock(), [], hybrid_inference_config=config)

        assert engine.dependency_inferer.config.max_tasks_for_inference == 7

    @pytest.mark.asyncio
    async def test_the_pull_passes_its_config_to_the_engine(self) -> None:
        """The function the pull calls hands the config on."""
        config = HybridInferenceConfig(max_tasks_for_inference=7)
        built = Mock()
        built.find_optimal_task_for_agent = AsyncMock(return_value=None)
        with patch.object(
            assignment, "AITaskAssignmentEngine", return_value=built
        ) as engine_class:
            await find_optimal_task_for_agent_ai_powered(
                agent_id="a",
                agent_status={},
                project_tasks=[],
                available_tasks=[],
                assigned_task_ids=set(),
                ai_engine=Mock(),
                hybrid_inference_config=config,
            )

        assert engine_class.call_args.kwargs["hybrid_inference_config"] is config


class TestDependentsOnASeededBoard:
    """The dependents the pull reports (``Context._compute_dependencies``)."""

    @pytest.mark.asyncio
    async def test_seeded_board_does_not_infer_its_dependents(self) -> None:
        """The second inference of a pull is skipped as the first is."""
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
