"""
Unit tests for how many agents a board could use (``calculate_optimal_agents``).
"""

from datetime import datetime, timezone

import pytest

from src.core.models import Priority, Task, TaskStatus
from src.marcus_mcp.coordinator.scheduler import calculate_optimal_agents

pytestmark = pytest.mark.unit


def create_task(**kwargs):
    """
    Helper to create Task with required fields.

    Provides defaults for required fields that tests don't care about.
    """
    now = datetime.now(timezone.utc)
    defaults = {
        "assigned_to": None,
        "created_at": now,
        "updated_at": now,
        "due_date": None,
    }
    return Task(**{**defaults, **kwargs})


class TestSchedulerPrototypeMode:
    """Every card is work."""

    @pytest.fixture
    def prototype_tasks(self):
        """Create a small board."""
        return [
            create_task(
                id="task_1",
                name="Design Calculator",
                description="Design the calculator",
                status=TaskStatus.TODO,
                priority=Priority.HIGH,
                estimated_hours=0.1,
                dependencies=[],
                labels=["type:design"],
            ),
            create_task(
                id="task_2",
                name="Implement Addition",
                description="Implement addition feature",
                status=TaskStatus.TODO,
                priority=Priority.MEDIUM,
                estimated_hours=0.1,
                dependencies=["task_1"],
                labels=["type:implementation"],
            ),
            create_task(
                id="task_3",
                name="Implement Division",
                description="Implement division with error handling",
                status=TaskStatus.TODO,
                priority=Priority.MEDIUM,
                estimated_hours=0.1,
                dependencies=["task_1"],
                labels=["type:implementation"],
            ),
        ]

    def test_prototype_mode_schedules_parent_tasks(self, prototype_tasks):
        """Test that every card is scheduled."""
        # Act
        schedule = calculate_optimal_agents(prototype_tasks)

        # Assert - should schedule parent tasks, not return 0
        assert (
            schedule.optimal_agents > 0
        ), "Prototype mode should schedule parent tasks, not return 0 agents"
        assert (
            schedule.max_parallelism > 0
        ), "Should detect parallel opportunities in independent parent tasks"

    def test_prototype_mode_detects_parallelism(self, prototype_tasks):
        """Test that independent parent tasks can run in parallel."""
        # Act
        schedule = calculate_optimal_agents(prototype_tasks)

        # Assert - task_2 and task_3 both depend on task_1, so can run in parallel
        assert schedule.max_parallelism == 2, (
            f"Expected 2 parallel tasks (implement tasks after design), "
            f"got {schedule.max_parallelism}"
        )

    def test_prototype_mode_calculates_critical_path(self, prototype_tasks):
        """Test that critical path is calculated for parent tasks."""
        # Act
        schedule = calculate_optimal_agents(prototype_tasks)

        # Assert - critical path should be design (0.1h) + implement (0.1h) = 0.2h
        assert schedule.critical_path_hours == pytest.approx(
            0.2, abs=0.01
        ), f"Expected critical path of 0.2 hours, got {schedule.critical_path_hours}"

    def test_empty_task_list_returns_zero(self):
        """Test that empty task list returns zero agents."""
        # Act
        schedule = calculate_optimal_agents([])

        # Assert
        assert schedule.optimal_agents == 0
        assert schedule.max_parallelism == 0
        assert schedule.critical_path_hours == 0.0


class TestSchedulerMixedMode:
    """Test scheduler handles edge cases with mixed task types."""

    def test_completed_tasks_excluded(self):
        """Test that completed tasks are not scheduled."""
        # Arrange
        tasks = [
            create_task(
                id="task_1",
                name="Done Task",
                description="Already done",
                status=TaskStatus.DONE,
                priority=Priority.MEDIUM,
                estimated_hours=1.0,
                dependencies=[],
                labels=[],
            ),
            create_task(
                id="task_2",
                name="Todo Task",
                description="Still to do",
                status=TaskStatus.TODO,
                priority=Priority.MEDIUM,
                estimated_hours=1.0,
                dependencies=[],
                labels=[],
            ),
        ]

        # Act
        schedule = calculate_optimal_agents(tasks)

        # Assert - should only schedule the TODO task
        assert (
            schedule.optimal_agents == 1
        ), f"Should schedule 1 task, got {schedule.optimal_agents}"

    def test_all_completed_returns_zero(self):
        """Test that all completed tasks returns zero agents."""
        # Arrange
        tasks = [
            create_task(
                id="task_1",
                name="Done Task 1",
                description="Done",
                status=TaskStatus.DONE,
                priority=Priority.MEDIUM,
                estimated_hours=1.0,
                dependencies=[],
                labels=[],
            ),
            create_task(
                id="task_2",
                name="Done Task 2",
                description="Done",
                status=TaskStatus.DONE,
                priority=Priority.MEDIUM,
                estimated_hours=1.0,
                dependencies=[],
                labels=[],
            ),
        ]

        # Act
        schedule = calculate_optimal_agents(tasks)

        # Assert
        assert schedule.optimal_agents == 0
        assert schedule.max_parallelism == 0
