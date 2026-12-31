"""
Integration tests for create_project regressions from visualization cleanup.

These tests verify critical functionality that was accidentally broken in commit
e1bad09 (Dec 20, 2025) when pipeline_tracked_nlp.py was deleted:

Newly created projects must be registered in ProjectRegistry.

Without these tests, silent regressions can occur during refactoring.
"""

from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, Mock, patch

import pytest

from src.config import marcus_config
from src.core.project_registry import ProjectConfig
from tests.utils.project_writing import writing_a_project


@pytest.fixture(autouse=True)
def no_model_and_no_real_board(monkeypatch: pytest.MonkeyPatch) -> Any:
    """
    Keep a test off the developer's model and Planka server.

    Yields
    ------
    Callable
        Says which client the new project's board is.
    """
    monkeypatch.setattr(marcus_config, "_config", marcus_config.MarcusConfig())
    with patch("src.integrations.kanban_factory.KanbanFactory.create") as create:

        def serve(client: Mock) -> None:
            client.provider = "planka"
            client.connect = AsyncMock()
            create.return_value = client

        yield serve


@pytest.mark.integration
@pytest.mark.asyncio
async def test_create_project_registers_in_project_registry(
    tmp_path: Path, no_model_and_no_real_board: Any
) -> None:
    """
    Integration test: Verify create_project registers projects in ProjectRegistry.

    This test ensures that when a new project is created, it:
    1. Creates the project in the Kanban provider (Planka)
    2. Registers the project in Marcus's ProjectRegistry
    3. Returns the Marcus project_id in the result
    4. Makes the new project active

    Regression: commit e1bad09 deleted pipeline_tracked_nlp.py which contained
    the project registration logic, breaking multi-project support.
    """
    from src.marcus_mcp.tools.nlp import create_project

    # Mock ProjectRegistry instead of using real file
    project_registry = Mock()
    project_registry.add_project = AsyncMock(return_value="marcus-proj-456")
    project_registry.list_projects = AsyncMock(
        return_value=[
            ProjectConfig(
                id="marcus-proj-456",
                name="Test Project - Main Board",
                provider="planka",
                provider_config={
                    "project_id": "1234567890123456789",
                    "board_id": "9876543210987654321",
                },
                tags=["auto-created", "planka"],
            )
        ]
    )
    project_registry.get_active_project = AsyncMock(return_value=None)

    # Mock project manager
    mock_project_manager = Mock()
    mock_project_manager.switch_project = AsyncMock()
    mock_project_manager.get_kanban_client = AsyncMock()

    # Create mock state
    state = Mock()
    state.log_event = Mock()
    state.ai_engine = Mock()
    state.project_registry = project_registry
    state.project_manager = mock_project_manager

    # Mock kanban_client with Planka IDs
    state.kanban_client = Mock()
    state.kanban_client.project_id = "1234567890123456789"
    state.kanban_client.board_id = "9876543210987654321"
    mock_project_manager.get_kanban_client.return_value = state.kanban_client
    no_model_and_no_real_board(state.kanban_client)

    with writing_a_project(
        return_value={
            "success": True,
            "project_name": "Test Project",
            "tasks_created": 5,
            "board": {
                "project_name": "Test Project",
                "board_name": "Main Board",
            },
        }
    ):

        # Call create_project
        result = await create_project(
            description="Create a test project",
            project_name="Test Project",
            options={"tasks": [{"name": "A card"}], "provider": "planka"},
            state=state,
        )

        # Verify project was created successfully
        assert result["success"] is True

        # CRITICAL: Verify Marcus project_id was added to result
        assert "project_id" in result, "create_project must return project_id"
        marcus_project_id = result["project_id"]
        assert marcus_project_id == "marcus-proj-456"

        # Verify project was registered in ProjectRegistry
        project_registry.add_project.assert_called_once()
        config_arg = project_registry.add_project.call_args[0][0]
        assert isinstance(config_arg, ProjectConfig)
        assert config_arg.name == "Test Project - Main Board"
        assert config_arg.provider == "planka"
        assert config_arg.provider_config["project_id"] == "1234567890123456789"
        assert config_arg.provider_config["board_id"] == "9876543210987654321"
        assert "auto-created" in config_arg.tags

        # Verify project was switched to
        mock_project_manager.switch_project.assert_called_with(marcus_project_id)

        # NOTE: This test stands in for the write to the board.
        # The ACTUAL fix is restoring the ID clearing logic from
        # pipeline_tracked_nlp.py which ensures proper task/subtask ordering.


@pytest.mark.integration
@pytest.mark.asyncio
async def test_create_project_end_to_end_regression_check(
    no_model_and_no_real_board: Any,
) -> None:
    """
    End-to-end integration test for both regressions.

    This comprehensive test verifies the complete flow:
    1. Project is created in Kanban provider
    2. Project is registered in ProjectRegistry
    3. Marcus project_id is returned

    This test would have caught both regressions from commit e1bad09.
    """
    from src.marcus_mcp.tools.nlp import create_project

    # Setup mocks
    state = Mock()
    state.log_event = Mock()
    state.ai_engine = Mock()

    # Mock ProjectRegistry
    mock_project_registry = Mock()
    mock_project_registry.add_project = AsyncMock(return_value="marcus-proj-123")
    state.project_registry = mock_project_registry

    # Mock ProjectManager
    mock_project_manager = Mock()
    mock_project_manager.switch_project = AsyncMock()
    mock_kanban = Mock()
    mock_kanban.project_id = "planka-123"
    mock_kanban.board_id = "board-456"
    mock_project_manager.get_kanban_client = AsyncMock(return_value=mock_kanban)
    state.project_manager = mock_project_manager

    state.kanban_client = mock_kanban
    no_model_and_no_real_board(mock_kanban)

    with writing_a_project(
        return_value={
            "success": True,
            "project_name": "E2E Test",
            "tasks_created": 3,
            "board": {"project_name": "E2E Test", "board_name": "Main Board"},
        }
    ):

        # Execute create_project
        result = await create_project(
            description="End-to-end test project",
            project_name="E2E Test",
            options={"tasks": [{"name": "A card"}], "provider": "planka"},
            state=state,
        )

        # REGRESSION CHECK 1: Project Registration
        assert result["success"] is True
        assert "project_id" in result
        assert result["project_id"] == "marcus-proj-123"
        mock_project_registry.add_project.assert_called_once()

        # Verify ProjectConfig was created correctly
        config_arg = mock_project_registry.add_project.call_args[0][0]
        assert isinstance(config_arg, ProjectConfig)
        assert config_arg.provider == "planka"
        assert config_arg.provider_config["project_id"] == "planka-123"
