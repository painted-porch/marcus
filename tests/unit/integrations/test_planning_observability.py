"""
Unit tests for planning phase observability (GH-357).

Verifies that ``create_project_from_description`` on
``NaturalLanguageProjectCreator`` logs ``planning_start`` and
``planning_end`` agent events so Cato's swim lanes can show how long
the Marcus coordination / setup phase takes relative to agent work.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, cast
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.core.models import Priority, Task, TaskStatus

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_task(task_id: str, name: str) -> Task:
    """Build a minimal Task for use in mocked return values."""
    now = datetime.now(timezone.utc)
    return Task(
        id=task_id,
        name=name,
        description="Do the thing",
        status=TaskStatus.TODO,
        priority=Priority.MEDIUM,
        assigned_to=None,
        created_at=now,
        updated_at=now,
        due_date=None,
        estimated_hours=2.0,
        dependencies=[],
    )


def _make_creator() -> Any:
    """Build a ``NaturalLanguageProjectCreator`` with all I/O mocked."""
    from src.integrations.nlp_tools import NaturalLanguageProjectCreator

    mock_kanban = MagicMock()
    mock_kanban.auto_setup_project = AsyncMock()
    mock_kanban.project_id = "proj-test-1"
    mock_ai_engine = MagicMock()

    with (
        patch("src.integrations.nlp_tools.AdvancedPRDParser"),
        patch("src.integrations.nlp_tools.BoardAnalyzer"),
        patch("src.integrations.nlp_tools.ContextDetector"),
    ):
        creator = NaturalLanguageProjectCreator(
            kanban_client=mock_kanban,
            ai_engine=mock_ai_engine,
        )
    creator.active_project_id = "proj-test-1"
    return creator


def _make_about_task() -> Task:
    """Minimal About task returned by ``_create_about_task`` mock."""
    now = datetime.now(timezone.utc)
    return Task(
        id="about-1",
        name="About: TestProject",
        description="Project overview",
        status=TaskStatus.DONE,
        priority=Priority.LOW,
        assigned_to=None,
        created_at=now,
        updated_at=now,
        due_date=None,
        estimated_hours=0.0,
        dependencies=[],
        labels=[],
    )


def _mock_kanban_task(task_id: str = "kanban-1") -> MagicMock:
    """Minimal kanban API response for create_task calls."""
    m = MagicMock()
    m.id = task_id
    return m


# ---------------------------------------------------------------------------
# Shared patch context manager
# ---------------------------------------------------------------------------


def _patch_heavy_deps(creator: Any, domain_tasks: list[Task]) -> Any:
    """
    Return a context manager that stubs out all heavy I/O in
    ``create_project_from_description`` so only planning events are emitted.

    The function uses local imports for several helpers, so we patch them at
    their source modules (which is where Python caches the name after the
    first import).
    """
    from contextlib import ExitStack

    stack = ExitStack()

    # Internal methods
    stack.enter_context(
        patch.object(
            creator,
            "process_natural_language",
            new=AsyncMock(return_value=domain_tasks),
        )
    )
    stack.enter_context(
        patch.object(
            creator,
            "apply_safety_checks",
            new=AsyncMock(return_value=domain_tasks),
        )
    )
    stack.enter_context(
        patch.object(
            creator,
            "create_tasks_on_board",
            new=AsyncMock(return_value=domain_tasks),
        )
    )
    stack.enter_context(
        patch.object(
            creator,
            "_create_about_task",
            return_value=_make_about_task(),
        )
    )
    stack.enter_context(
        patch.object(
            creator,
            "_cleanup_background",
            new=AsyncMock(),
        )
    )

    # About task kanban write
    creator.kanban_client.create_task = AsyncMock(
        return_value=_mock_kanban_task("about-kanban-1")
    )

    # Local imports inside the function — patch at source
    stack.enter_context(
        patch(
            "src.integrations.integration_verification"
            ".enhance_project_with_integration",
            return_value=domain_tasks,
        )
    )
    stack.enter_context(
        patch(
            "src.integrations.documentation_tasks"
            ".enhance_project_with_documentation",
            return_value=domain_tasks,
        )
    )
    # Prevent SQLite writes
    stack.enter_context(
        patch("src.core.persistence.SQLitePersistence", new=MagicMock())
    )
    # Prevent background design phase
    stack.enter_context(patch("asyncio.ensure_future", new=MagicMock()))

    # Skip contract_first project_root fail-fast — these tests exercise
    # planning observability, not decomposer strategy.
    stack.enter_context(
        patch(
            "src.integrations.nlp_tools._build_decomposer_warning",
            return_value=None,
        )
    )

    return stack


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
@pytest.mark.asyncio
class TestPlanningObservability:
    """``create_project_from_description`` logs planning start/end events."""

    async def test_logs_planning_start_event(self) -> None:
        """A ``planning_start`` event is logged when project creation begins.

        This lets Cato's swim lanes show the coordination / setup phase
        duration that currently appears as dead time before any task bar
        appears on the timeline.
        """
        creator = _make_creator()
        tasks = [_make_task("task-1", "Build Widget")]

        with _patch_heavy_deps(creator, tasks):
            with patch("src.integrations.nlp_tools.log_agent_event") as mock_log:
                await creator.create_project_from_description(
                    "Build a widget", "TestProject"
                )

        event_types = [c.args[0] for c in mock_log.call_args_list]
        assert (
            "planning_start" in event_types
        ), f"expected planning_start in logged events, got: {event_types}"

    async def test_logs_planning_end_event(self) -> None:
        """A ``planning_end`` event is logged when task creation completes.

        The span from ``planning_start`` to ``planning_end`` is the
        coordination overhead visible in Cato swim lanes.
        """
        creator = _make_creator()
        tasks = [_make_task("task-1", "Build Widget")]

        with _patch_heavy_deps(creator, tasks):
            with patch("src.integrations.nlp_tools.log_agent_event") as mock_log:
                await creator.create_project_from_description(
                    "Build a widget", "TestProject"
                )

        event_types = [c.args[0] for c in mock_log.call_args_list]
        assert (
            "planning_end" in event_types
        ), f"expected planning_end in logged events, got: {event_types}"

    async def test_planning_start_logged_before_planning_end(self) -> None:
        """``planning_start`` must be logged before ``planning_end``.

        Order matters: Cato computes duration as end − start.
        """
        creator = _make_creator()
        tasks = [_make_task("task-1", "Build Widget")]
        log_order: list[str] = []

        def _capture(event_type: str, _data: Any) -> None:
            if event_type in ("planning_start", "planning_end"):
                log_order.append(event_type)

        with _patch_heavy_deps(creator, tasks):
            with patch(
                "src.integrations.nlp_tools.log_agent_event",
                side_effect=_capture,
            ):
                await creator.create_project_from_description(
                    "Build a widget", "TestProject"
                )

        assert "planning_start" in log_order, "planning_start not logged"
        assert "planning_end" in log_order, "planning_end not logged"
        assert log_order.index("planning_start") < log_order.index(
            "planning_end"
        ), f"planning_start must precede planning_end, got order: {log_order}"

    async def test_planning_start_event_includes_project_name(self) -> None:
        """``planning_start`` payload contains the project name for Cato filtering."""
        creator = _make_creator()
        tasks = [_make_task("task-1", "Build Widget")]
        captured: list[dict[str, Any]] = []

        def _capture(event_type: str, data: Any) -> None:
            if event_type == "planning_start":
                captured.append(data)

        with _patch_heavy_deps(creator, tasks):
            with patch(
                "src.integrations.nlp_tools.log_agent_event",
                side_effect=_capture,
            ):
                await creator.create_project_from_description(
                    "Build a widget", "TestProject"
                )

        assert len(captured) == 1, "exactly one planning_start event expected"
        assert (
            captured[0].get("project_name") == "TestProject"
        ), f"planning_start payload must include project_name, got: {captured[0]}"

    async def test_planning_end_event_includes_task_count(self) -> None:
        """``planning_end`` payload contains the number of tasks created.

        Cato can use this to display a summary annotation on the planning bar.
        """
        creator = _make_creator()
        tasks = [_make_task(f"task-{i}", f"Task {i}") for i in range(3)]
        # Capture expected count before the call: the list is mutated
        # when the About task is appended to created_tasks.
        expected_min_count = len(tasks)
        captured: list[dict[str, Any]] = []

        def _capture(event_type: str, data: Any) -> None:
            if event_type == "planning_end":
                captured.append(data)

        with _patch_heavy_deps(creator, tasks):
            with patch(
                "src.integrations.nlp_tools.log_agent_event",
                side_effect=_capture,
            ):
                await creator.create_project_from_description(
                    "Build a multi-widget dashboard", "TestProject"
                )

        assert len(captured) == 1, "exactly one planning_end event expected"
        assert (
            "task_count" in captured[0]
        ), f"planning_end payload must include task_count, got: {captured[0]}"
        # planning_end fires right after create_tasks_on_board; task_count
        # reflects work tasks only (About task is added after).
        assert captured[0]["task_count"] >= expected_min_count, (
            f"task_count {captured[0]['task_count']} must be "
            f">= {expected_min_count}"
        )

    async def test_planning_outcome_written_with_success_true_on_success(
        self,
    ) -> None:
        """``task_outcomes`` is persisted with ``success=True`` only after the
        full ``create_project_from_description`` call completes successfully.

        Writing early (before About-card creation, etc.) would record
        success even when downstream steps fail, skewing Cato analytics.
        """
        from src.integrations.nlp_task_utils import TaskType

        creator = _make_creator()
        tasks = [_make_task("task-1", "Build Widget")]

        mock_store = AsyncMock()
        mock_persistence_instance = MagicMock()
        mock_persistence_instance.store = mock_store
        mock_persistence_class = MagicMock(return_value=mock_persistence_instance)

        with _patch_heavy_deps(creator, tasks):
            # classify_tasks / _extract_phases / _estimate_duration are
            # called after planning ends.  They involve AI-based regex
            # that breaks with MagicMock task_classifier — stub them so
            # the function reaches its success return.
            with (
                patch.object(
                    creator,
                    "classify_tasks",
                    return_value={TaskType.IMPLEMENTATION: tasks},
                ),
                patch.object(creator, "_extract_phases", return_value=[]),
                patch.object(creator, "_estimate_duration", return_value=1.0),
                patch.object(creator, "_count_dependencies", return_value=0),
                patch.object(creator, "_assess_risk_by_count", return_value="low"),
                patch(
                    "src.core.persistence.SQLitePersistence",
                    mock_persistence_class,
                ),
            ):
                result = await creator.create_project_from_description(
                    "Build a widget", "TestProject"
                )

        assert (
            result.get("success") is True
        ), f"create_project_from_description should succeed: {result}"
        outcomes_calls = [
            c
            for c in mock_store.call_args_list
            if c.args[0] == "task_outcomes" and c.args[1].startswith("planning_")
        ]
        assert len(outcomes_calls) == 1, (
            f"expected exactly one planning task_outcomes write, "
            f"got: {[c.args[1] for c in outcomes_calls]}"
        )
        assert outcomes_calls[0].args[2]["success"] is True, (
            "task_outcomes for planning must record success=True on a "
            f"successful run, got: {outcomes_calls[0].args[2]}"
        )

    async def test_planning_outcome_written_with_success_false_on_failure(
        self,
    ) -> None:
        """``task_outcomes`` is persisted with ``success=False`` when project
        creation fails after the planning phase ends (e.g. About-card write
        failure).

        Without this, a failed run would show a phantom 'success' bar in
        Cato's Marcus swim lane, skewing the planning-overhead metric.
        """
        creator = _make_creator()
        tasks = [_make_task("task-1", "Build Widget")]

        mock_store = AsyncMock()
        mock_persistence_instance = MagicMock()
        mock_persistence_instance.store = mock_store
        mock_persistence_class = MagicMock(return_value=mock_persistence_instance)

        with _patch_heavy_deps(creator, tasks):
            # Simulate failure when the About card is written to the board
            creator.kanban_client.create_task = AsyncMock(
                side_effect=RuntimeError("board write failed")
            )
            with patch(
                "src.core.persistence.SQLitePersistence", mock_persistence_class
            ):
                result = await creator.create_project_from_description(
                    "Build a widget", "TestProject"
                )

        # create_project_from_description returns an error dict, not raises
        assert result.get("success") is False, f"expected error result, got: {result}"

        outcomes_calls = [
            c
            for c in mock_store.call_args_list
            if c.args[0] == "task_outcomes" and c.args[1].startswith("planning_")
        ]
        assert len(outcomes_calls) == 1, (
            f"expected exactly one planning task_outcomes write on failure, "
            f"got: {[c.args[1] for c in outcomes_calls]}"
        )
        assert outcomes_calls[0].args[2]["success"] is False, (
            "task_outcomes for planning must record success=False when "
            f"creation fails, got: {outcomes_calls[0].args[2]}"
        )
        assert (
            outcomes_calls[0].args[2].get("blockers")
        ), "blockers must be non-empty on failure"


@pytest.mark.unit
@pytest.mark.asyncio
class TestTheStartingFilesAreAnnounced:
    """The launcher tries the project's test command once they exist (#1194)."""

    async def _create(self, options: dict[str, Any]) -> tuple[Any, Any]:
        """Create a project with one design card; return the reply and the job."""
        creator = _make_creator()
        design = _make_task("task-1", "Design Widget")
        design.labels = ["design"]
        with _patch_heavy_deps(creator, [design]):
            creator.kanban_client.create_task.return_value = _make_about_task()
            reply = await creator.create_project_from_description(
                "Build a widget", "TestProject", options
            )
            jobs = cast(MagicMock, asyncio.ensure_future).call_args_list
        assert reply["success"] is True, reply
        return reply, jobs[0].args[0]

    @pytest.mark.parametrize("fails", [False, True])
    async def test_the_marker_is_written_when_the_work_is_over(
        self, tmp_path: Path, fails: bool
    ) -> None:
        """Also when it failed: the launcher must not wait for nothing."""
        marker = tmp_path / "starting_files.json"
        reply, job = await self._create(
            {
                "project_root": str(tmp_path / "implementation"),
                "project_info_path": str(tmp_path / "project_info.json"),
            }
        )
        before = marker.exists()

        with patch(
            "src.integrations.nlp_tools._run_design_phase",
            new=AsyncMock(side_effect=RuntimeError("no model") if fails else None),
        ):
            pending = dict(reply).get("starting_files_pending")
            await job

        # The reply is what a repeated create_project gets for ten minutes; it
        # must not send a restarted launcher waiting for work that is over.
        assert (
            (pending, before),
            ("starting_files_pending" in reply, marker.exists()),
        ) == ((True, False), (False, True))

    async def test_nobody_is_told_who_did_not_ask(self, tmp_path: Path) -> None:
        """Without a place for project_info.json no file is left lying about."""
        reply, job = await self._create(
            {"project_root": str(tmp_path / "implementation")}
        )
        with patch("src.integrations.nlp_tools._run_design_phase", new=AsyncMock()):
            await job

        assert ("starting_files_pending" in reply, list(tmp_path.iterdir())) == (
            False,
            [],
        )
