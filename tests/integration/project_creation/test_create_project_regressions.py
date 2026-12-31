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

from src.core.project_registry import ProjectConfig


@pytest.mark.integration
@pytest.mark.asyncio
async def test_create_project_registers_in_project_registry(tmp_path: Path) -> None:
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

    # Mock the NaturalLanguageProjectCreator to avoid actual AI calls
    with patch(
        "src.integrations.nlp_tools.NaturalLanguageProjectCreator"
    ) as MockCreator:
        mock_instance = MockCreator.return_value
        mock_instance.create_project_from_description = AsyncMock(
            return_value={
                "success": True,
                "project_name": "Test Project",
                "tasks_created": 5,
                "board": {
                    "project_name": "Test Project",
                    "board_name": "Main Board",
                },
            }
        )

        # Call create_project
        result = await create_project(
            description="Create a test project",
            project_name="Test Project",
            options={"provider": "planka"},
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

        # NOTE: This test mocks create_project_from_description completely,
        # which bypasses the real _create_tasks_on_board logic that calls
        # _decompose_and_add_subtasks. To properly test subtask creation,
        # we would need an end-to-end test with a real Kanban instance.
        # The ACTUAL fix is restoring the ID clearing logic from
        # pipeline_tracked_nlp.py which ensures proper task/subtask ordering.


@pytest.mark.integration
@pytest.mark.asyncio
async def test_create_project_passes_complexity_parameter() -> None:
    """
    Integration test: Verify complexity parameter is passed to creator.

    This test ensures that the complexity parameter from options is:
    1. Extracted from the options dict
    2. Passed to NaturalLanguageProjectCreator

    Regression: commit e1bad09 removed the complexity parameter extraction.
    """
    from src.marcus_mcp.tools.nlp import create_project

    # Mock state
    state = Mock()
    state.log_event = Mock()
    state.ai_engine = Mock()

    # Mock ProjectRegistry with get_active_project
    mock_project_registry = Mock()
    mock_project_registry.get_active_project = AsyncMock(return_value=None)
    state.project_registry = mock_project_registry
    state.project_manager = None
    state.kanban_client = Mock()
    state.kanban_client.project_id = "1234567890"
    state.kanban_client.board_id = "9876543210"

    # Track what complexity was passed to the creator
    captured_complexity = None

    def capture_creator_init(
        kanban_client: Any,
        ai_engine: Any,
        complexity: str = "standard",
    ) -> Mock:
        nonlocal captured_complexity
        captured_complexity = complexity
        mock_creator = Mock()
        mock_creator.create_project_from_description = AsyncMock(
            return_value={
                "success": True,
                "project_name": "Test",
                "tasks_created": 1,
            }
        )
        return mock_creator

    with patch(
        "src.integrations.nlp_tools.NaturalLanguageProjectCreator",
        side_effect=capture_creator_init,
    ):
        # Test 1: Prototype mode
        await create_project(
            description="Quick prototype",
            project_name="Proto",
            options={"complexity": "prototype"},
            state=state,
        )
        assert captured_complexity == "prototype"

        # Test 2: Enterprise mode
        await create_project(
            description="Enterprise app",
            project_name="Enterprise",
            options={"complexity": "enterprise"},
            state=state,
        )
        assert captured_complexity == "enterprise"

        # Test 3: Default (no options)
        captured_complexity = None
        await create_project(
            description="Standard app",
            project_name="Standard",
            options=None,
            state=state,
        )
        assert captured_complexity == "standard"


@pytest.mark.integration
@pytest.mark.asyncio
async def test_create_project_end_to_end_regression_check() -> None:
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

    with patch(
        "src.integrations.nlp_tools.NaturalLanguageProjectCreator"
    ) as MockCreator:
        mock_creator = MockCreator.return_value
        mock_creator.create_project_from_description = AsyncMock(
            return_value={
                "success": True,
                "project_name": "E2E Test",
                "tasks_created": 3,
                "board": {"project_name": "E2E Test", "board_name": "Main Board"},
            }
        )

        # Execute create_project
        result = await create_project(
            description="End-to-end test project",
            project_name="E2E Test",
            options={"complexity": "standard", "provider": "planka"},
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

        # REGRESSION CHECK 2: Complexity Parameter
        creator_init_call = MockCreator.call_args
        assert creator_init_call[1]["complexity"] == "standard"


if __name__ == "__main__":
    # Run tests with pytest
    pytest.main([__file__, "-v", "-s"])
