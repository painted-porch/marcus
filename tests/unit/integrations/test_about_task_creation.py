"""
Unit tests for About task creation with hierarchical formatting.

Tests the _create_about_task method in NaturalLanguageProjectCreator
to ensure that it lists the project's cards.
"""

from datetime import datetime, timezone
from unittest.mock import Mock

import pytest

from src.core.models import Priority, Task, TaskStatus
from src.integrations.nlp_tools import NaturalLanguageProjectCreator

pytestmark = pytest.mark.unit


class TestAboutTaskCreation:
    """Test suite for About task creation with hierarchical formatting."""

    @pytest.fixture
    def mock_kanban_client(self):
        """Create mock kanban client."""
        client = Mock()
        client.project_id = "test_project"
        client.board_id = "test_board"
        return client

    @pytest.fixture
    def mock_ai_engine(self):
        """Create mock AI engine."""
        return Mock()

    @pytest.fixture
    def creator(self, mock_kanban_client, mock_ai_engine):
        """Create NaturalLanguageProjectCreator."""
        creator = NaturalLanguageProjectCreator(
            kanban_client=mock_kanban_client,
            ai_engine=mock_ai_engine,
        )
        return creator

    @pytest.fixture
    def sample_tasks(self):
        """Create sample tasks for testing."""
        return [
            Task(
                id="task_1",
                name="Setup Database",
                description="Configure PostgreSQL database",
                status=TaskStatus.TODO,
                priority=Priority.HIGH,
                assigned_to=None,
                created_at=datetime.now(timezone.utc),
                updated_at=datetime.now(timezone.utc),
                due_date=None,
                estimated_hours=4.0,
                dependencies=[],
                labels=["backend", "database"],
            ),
            Task(
                id="task_2",
                name="Create API Endpoints",
                description="Build REST API endpoints",
                status=TaskStatus.TODO,
                priority=Priority.MEDIUM,
                assigned_to=None,
                created_at=datetime.now(timezone.utc),
                updated_at=datetime.now(timezone.utc),
                due_date=None,
                estimated_hours=8.0,
                dependencies=["task_1"],
                labels=["backend", "api"],
            ),
            Task(
                id="task_3",
                name="Write Documentation",
                description="Create user documentation",
                status=TaskStatus.TODO,
                priority=Priority.LOW,
                assigned_to=None,
                created_at=datetime.now(timezone.utc),
                updated_at=datetime.now(timezone.utc),
                due_date=None,
                estimated_hours=3.0,
                dependencies=[],
                labels=["documentation"],
            ),
        ]

    def test_create_about_task_lists_every_card(self, creator, sample_tasks):
        """Every card is listed with its hours and labels."""
        description = "Build a REST API for task management"
        project_name = "Task Manager API"

        about_task = creator._create_about_task(description, project_name, sample_tasks)

        # Verify task metadata
        assert about_task.name == "About: Task Manager API"
        assert about_task.status == TaskStatus.DONE
        assert about_task.priority == Priority.LOW
        assert about_task.estimated_hours == 0
        assert "documentation" in about_task.labels
        assert about_task.source_type == "project_about"

        # Verify description contains original description
        assert "Build a REST API for task management" in about_task.description
        assert "## Original Description" in about_task.description

        # Verify flat task list formatting
        assert "## Generated Tasks" in about_task.description
        assert "### 1. Setup Database" in about_task.description
        assert "### 2. Create API Endpoints" in about_task.description
        assert "### 3. Write Documentation" in about_task.description
        assert (
            "**Description:** Configure PostgreSQL database" in about_task.description
        )
        assert "**Estimated Hours:** 4.0" in about_task.description
        assert "**Labels:** backend, database" in about_task.description

    def test_create_about_task_empty_tasks_list(self, creator):
        """Test about task creation with empty tasks list."""
        description = "Empty project"
        project_name = "Empty Project"
        tasks = []

        about_task = creator._create_about_task(description, project_name, tasks)

        # Should still create valid about task
        assert about_task.name == "About: Empty Project"
        assert "## Generated Tasks" in about_task.description
        # Should have no task entries
        assert "### 1." not in about_task.description
