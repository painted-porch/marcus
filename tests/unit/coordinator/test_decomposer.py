"""
Unit tests for Task Decomposer.

Tests the AI-driven task decomposition functionality.
"""

import json
from datetime import datetime, timezone
from unittest.mock import AsyncMock, Mock

import pytest

from src.core.models import Priority, Task, TaskStatus
from src.marcus_mcp.coordinator.decomposer import (
    _adjust_subtask_dependencies,
    _analyze_parallelism,
    _build_decomposition_prompt,
    _calculate_dependency_levels,
    _validate_decomposition,
    decompose_task,
    should_decompose,
)

pytestmark = pytest.mark.unit


class TestShouldDecompose:
    """Test suite for should_decompose decision logic."""

    @pytest.fixture
    def base_task(self):
        """Create base task for testing."""
        return Task(
            id="task-1",
            name="Build user management API",
            description="Create REST API for user management",
            status=TaskStatus.TODO,
            priority=Priority.HIGH,
            assigned_to=None,
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc),
            due_date=None,
            estimated_hours=6.0,
            labels=["backend", "api"],
        )

    def test_should_decompose_large_task(self, base_task):
        """Test large tasks (>4 hours) are decomposed."""
        # Arrange
        base_task.estimated_hours = 5.0

        # Act
        result = should_decompose(base_task)

        # Assert
        assert result is True

    def test_should_not_decompose_small_task(self, base_task):
        """Test small tasks (< 12 minutes / 0.2 hours) are not decomposed."""
        # Arrange
        base_task.estimated_hours = 0.15  # 9 minutes - below 12 min threshold
        # Change description to avoid multi-component indicators
        base_task.description = "Create user service"

        # Act
        result = should_decompose(base_task)

        # Assert
        assert result is False

    def test_should_not_decompose_bugfix(self, base_task):
        """Test bugfix tasks are not decomposed."""
        # Arrange
        base_task.labels = ["bugfix", "backend"]

        # Act
        result = should_decompose(base_task)

        # Assert
        assert result is False

    def test_should_not_decompose_deployment(self, base_task):
        """Test deployment tasks are not decomposed."""
        # Arrange
        base_task.name = "Deploy to production"
        base_task.estimated_hours = 5.0

        # Act
        result = should_decompose(base_task)

        # Assert
        assert result is False

    def test_should_decompose_multi_component_task(self, base_task):
        """Test tasks with multiple components are decomposed."""
        # Arrange
        base_task.estimated_hours = 3.5
        base_task.description = (
            "Build API endpoint with database model and frontend UI components"
        )

        # Act
        result = should_decompose(base_task)

        # Assert
        assert result is True

    # ===== Project Complexity Mode Tests =====

    def test_prototype_mode_never_decomposes(self, base_task):
        """Test prototype mode never decomposes regardless of task characteristics."""
        # Arrange
        base_task.estimated_hours = 10.0  # Large task
        base_task.description = (
            "Build API with database and frontend UI"  # Multi-component
        )

        # Act
        result = should_decompose(base_task, project_complexity="prototype")

        # Assert
        assert result is False, "Prototype mode should never decompose"

    def test_standard_mode_time_threshold_12_minutes(self, base_task):
        """Test standard mode decomposes tasks >= 0.2 hours (12 minutes)."""
        # Arrange - Just above threshold
        base_task.estimated_hours = 0.2
        base_task.description = "Simple task"

        # Act
        result = should_decompose(base_task, project_complexity="standard")

        # Assert
        assert result is True, "Standard mode should decompose at 0.2h"

    def test_standard_mode_below_time_threshold(self, base_task):
        """Test standard mode doesn't decompose tasks < 0.2 hours."""
        # Arrange - Just below threshold
        base_task.estimated_hours = 0.19
        base_task.description = "Simple task"

        # Act
        result = should_decompose(base_task, project_complexity="standard")

        # Assert
        assert result is False, "Standard mode should not decompose below 0.2h"

    def test_standard_mode_multi_component_threshold_3(self, base_task):
        """Test standard mode requires >= 3 component indicators."""
        # Arrange - Exactly 3 indicators: "api", "database", "frontend"
        base_task.estimated_hours = 0.1  # Below time threshold
        base_task.description = "Build api with database and frontend"

        # Act
        result = should_decompose(base_task, project_complexity="standard")

        # Assert
        assert result is True, "Standard mode should decompose with 3 indicators"

    def test_standard_mode_below_multi_component_threshold(self, base_task):
        """Test standard mode doesn't decompose with < 3 indicators."""
        # Arrange - Only 2 indicators: "api", "database"
        base_task.estimated_hours = 0.1  # Below time threshold
        base_task.description = "Build api with database"

        # Act
        result = should_decompose(base_task, project_complexity="standard")

        # Assert
        assert result is False, "Standard mode should not decompose with 2 indicators"

    def test_enterprise_mode_time_threshold_6_minutes(self, base_task):
        """Test enterprise mode decomposes tasks >= 0.1 hours (6 minutes)."""
        # Arrange - Just above enterprise threshold, below standard threshold
        base_task.estimated_hours = 0.1
        base_task.description = "Simple task"

        # Act
        result = should_decompose(base_task, project_complexity="enterprise")

        # Assert
        assert result is True, "Enterprise mode should decompose at 0.1h"

    def test_enterprise_mode_multi_component_threshold_2(self, base_task):
        """Test enterprise mode requires >= 2 component indicators."""
        # Arrange - Exactly 2 indicators: "api", "database"
        base_task.estimated_hours = 0.05  # Just above minimum
        base_task.description = "Build api with database"

        # Act
        result = should_decompose(base_task, project_complexity="enterprise")

        # Assert
        assert result is True, "Enterprise mode should decompose with 2 indicators"

    def test_enterprise_mode_forces_implement_tasks(self, base_task):
        """Test enterprise mode force decomposes all Implement tasks."""
        # Arrange - Below time threshold, no multi-component indicators
        base_task.name = "Implement User Authentication"
        base_task.estimated_hours = 0.06  # Below enterprise time threshold
        base_task.description = "Simple implementation"  # No indicators

        # Act
        result = should_decompose(base_task, project_complexity="enterprise")

        # Assert
        assert result is True, "Enterprise mode should force decompose Implement tasks"

    def test_enterprise_mode_more_aggressive_than_standard(self, base_task):
        """Test enterprise mode decomposes more tasks than standard mode."""
        # Arrange - Task characteristics between standard and enterprise thresholds
        test_cases = [
            # (hours, description, expected_standard, expected_enterprise)
            (0.15, "Simple task", False, True),  # Time: 9 min (enterprise yes)
            (
                0.05,
                "Build api endpoint",
                False,
                True,
            ),  # 2 indicators (enterprise yes): api + endpoint
            (
                0.1,
                "Implement feature",
                False,
                True,
            ),  # Force implement (enterprise yes)
        ]

        for hours, description, expected_std, expected_ent in test_cases:
            base_task.estimated_hours = hours
            base_task.description = description
            if "implement" in description.lower():
                base_task.name = description

            # Act
            std_result = should_decompose(base_task, project_complexity="standard")
            ent_result = should_decompose(base_task, project_complexity="enterprise")

            # Assert
            assert (
                std_result == expected_std
            ), f"Standard mode failed for: {description}"
            assert (
                ent_result == expected_ent
            ), f"Enterprise mode failed for: {description}"

    def test_enterprise_mode_still_respects_skip_conditions(self, base_task):
        """Test enterprise mode still skips bugfix/deployment/design tasks."""
        # Arrange - Large implement task but with skip label
        base_task.name = "Implement hotfix"
        base_task.estimated_hours = 5.0
        base_task.labels = ["bugfix"]

        # Act
        result = should_decompose(base_task, project_complexity="enterprise")

        # Assert
        assert result is False, "Enterprise mode should still skip bugfix tasks"

    def test_default_mode_behaves_like_standard(self, base_task):
        """Test None (default) complexity behaves like standard mode."""
        # Arrange
        base_task.estimated_hours = 0.2
        base_task.description = "Simple task"

        # Act
        result_default = should_decompose(base_task, project_complexity=None)
        result_standard = should_decompose(base_task, project_complexity="standard")

        # Assert
        assert (
            result_default == result_standard
        ), "Default should behave like standard mode"

    def test_should_decompose_none_estimated_hours(self, base_task):
        """Test that None estimated_hours doesn't crash should_decompose."""
        # Arrange
        base_task.estimated_hours = None

        # Act - should not raise TypeError
        result = should_decompose(base_task)

        # Assert - None hours should not decompose (treated as unknown/small)
        assert result is False, "Tasks with None estimated_hours should not decompose"

    def test_should_decompose_none_estimated_hours_standard_mode(self, base_task):
        """Test None estimated_hours in standard mode."""
        # Arrange
        base_task.estimated_hours = None

        # Act
        result = should_decompose(base_task, project_complexity="standard")

        # Assert
        assert result is False, "None hours in standard mode should not decompose"

    def test_should_decompose_none_estimated_hours_enterprise_mode(self, base_task):
        """Test None estimated_hours in enterprise mode."""
        # Arrange
        base_task.estimated_hours = None
        base_task.name = (
            "Implement User Authentication"  # Should force decompose in enterprise
        )

        # Act
        result = should_decompose(base_task, project_complexity="enterprise")

        # Assert - Enterprise mode force decomposes "Implement" tasks even with None hours
        assert result is True, "Enterprise mode should force decompose Implement tasks"


class TestDecomposeTask:
    """Test suite for decompose_task AI-driven decomposition."""

    @pytest.fixture
    def task(self):
        """Create task for testing."""
        return Task(
            id="task-1",
            name="Build authentication system",
            description="Create user authentication with JWT tokens",
            status=TaskStatus.TODO,
            priority=Priority.HIGH,
            assigned_to=None,
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc),
            due_date=None,
            estimated_hours=8.0,
            labels=["backend", "security"],
        )

    @pytest.fixture
    def mock_ai_engine(self):
        """Create mock AI engine."""
        ai_engine = Mock()
        ai_engine.generate_structured_response = AsyncMock()
        return ai_engine

    @pytest.fixture
    def sample_decomposition(self):
        """Sample decomposition response from AI."""
        return {
            "subtasks": [
                {
                    "name": "Create User model",
                    "description": "Define User model with email and password",
                    "estimated_hours": 2.0,
                    "dependencies": [],
                    "dependency_types": [],
                    "file_artifacts": ["src/models/user.py"],
                    "provides": "User model",
                    "requires": "None",
                },
                {
                    "name": "Build login endpoint",
                    "description": "Create POST /api/login",
                    "estimated_hours": 3.0,
                    "dependencies": [0],
                    "dependency_types": ["soft"],
                    "file_artifacts": ["src/api/auth/login.py"],
                    "provides": "Login endpoint",
                    "requires": "User model",
                },
            ],
            "shared_conventions": {
                "base_path": "src/api/",
                "file_structure": "src/{component}/{feature}.py",
                "response_format": {"success": {"status": "success", "data": "..."}},
            },
        }

    @pytest.mark.asyncio
    async def test_decompose_task_success(
        self, task, mock_ai_engine, sample_decomposition
    ):
        """Test successful task decomposition.

        The sample decomposition declares one ``provides``/``requires``
        pair (Build login endpoint requires User model), so the
        decomposer auto-appends one integration-wiring subtask. This
        was restored after the dashboard-v99 audit showed that
        omitting wiring tasks produces hollow products where each
        subtask passes in isolation but the composed system is broken.
        """
        # Arrange
        mock_ai_engine.generate_structured_response.return_value = sample_decomposition

        # Act
        result = await decompose_task(task, mock_ai_engine)

        # Assert
        assert result["success"] is True
        assert "subtasks" in result
        # 2 AI-generated + 1 auto-generated wiring task
        assert len(result["subtasks"]) == 3
        assert "shared_conventions" in result

    @pytest.mark.asyncio
    async def test_decompose_task_preserves_subtasks(
        self, task, mock_ai_engine, sample_decomposition
    ):
        """Test decomposition preserves AI-generated subtasks and adds wiring.

        AI subtasks must come through unchanged at indices 0..N-1, with
        any auto-generated integration-wiring tasks appended after.
        """
        # Arrange
        mock_ai_engine.generate_structured_response.return_value = sample_decomposition

        # Act
        result = await decompose_task(task, mock_ai_engine)

        # Assert
        # AI's 2 subtasks preserved at the start
        assert result["subtasks"][0]["name"] == "Create User model"
        assert result["subtasks"][1]["name"] == "Build login endpoint"
        # One auto-generated wiring task appended for the provides→requires pair
        assert len(result["subtasks"]) == 3
        wiring_task = result["subtasks"][2]
        # Wiring task depends on both the provider and consumer
        assert wiring_task["dependencies"] == ["task-1_sub_1", "task-1_sub_2"]
        assert wiring_task["dependency_types"] == ["hard", "hard"]

    @pytest.mark.asyncio
    async def test_decompose_task_adjusts_dependencies_to_ids(
        self, task, mock_ai_engine, sample_decomposition
    ):
        """Test dependencies converted from indices to subtask IDs."""
        # Arrange
        mock_ai_engine.generate_structured_response.return_value = sample_decomposition

        # Act
        result = await decompose_task(task, mock_ai_engine)

        # Assert
        # Second subtask depends on first
        second_subtask = result["subtasks"][1]
        assert second_subtask["dependencies"] == ["task-1_sub_1"]

    @pytest.mark.asyncio
    async def test_decompose_task_handles_ai_error(self, task, mock_ai_engine):
        """Test error handling when AI fails."""
        # Arrange
        mock_ai_engine.generate_structured_response.side_effect = Exception(
            "AI service unavailable"
        )

        # Act
        result = await decompose_task(task, mock_ai_engine)

        # Assert
        assert result["success"] is False
        assert "error" in result
        assert "AI service unavailable" in result["error"]

    @pytest.mark.asyncio
    async def test_decompose_task_includes_parallelism_analysis(
        self, task, mock_ai_engine, sample_decomposition
    ):
        """Test decomposition includes parallelism analysis metrics."""
        # Arrange
        mock_ai_engine.generate_structured_response.return_value = sample_decomposition

        # Act
        result = await decompose_task(task, mock_ai_engine)

        # Assert
        assert result["success"] is True
        assert "parallelism_analysis" in result
        analysis = result["parallelism_analysis"]
        assert "parallelizable_percentage" in analysis
        assert "max_parallel_workers" in analysis
        assert "dependency_chain_depth" in analysis
        assert "soft_dependency_count" in analysis
        assert "hard_dependency_count" in analysis
        assert "parallelism_score" in analysis


class TestValidateDecomposition:
    """Test suite for decomposition validation."""

    def test_validate_decomposition_accepts_valid(self):
        """Test valid decomposition passes validation."""
        # Arrange
        decomposition = {
            "subtasks": [
                {
                    "name": "Task 1",
                    "description": "Do thing 1",
                    "estimated_hours": 2.0,
                    "dependencies": [],
                },
                {
                    "name": "Task 2",
                    "description": "Do thing 2",
                    "estimated_hours": 1.5,
                    "dependencies": [0],
                },
            ],
            "shared_conventions": {"base_path": "src/"},
        }

        # Act
        result = _validate_decomposition(decomposition)

        # Assert
        assert result is True

    def test_validate_decomposition_rejects_missing_subtasks(self):
        """Test validation fails when subtasks are missing."""
        # Arrange
        decomposition = {"shared_conventions": {}}

        # Act
        result = _validate_decomposition(decomposition)

        # Assert
        assert result is False

    def test_validate_decomposition_rejects_invalid_dependencies(self):
        """Test validation fails for forward dependencies."""
        # Arrange
        decomposition = {
            "subtasks": [
                {
                    "name": "Task 1",
                    "description": "Do thing 1",
                    "estimated_hours": 2.0,
                    "dependencies": [1],  # Forward dependency - invalid
                },
                {
                    "name": "Task 2",
                    "description": "Do thing 2",
                    "estimated_hours": 1.5,
                },
            ],
            "shared_conventions": {},
        }

        # Act
        result = _validate_decomposition(decomposition)

        # Assert
        assert result is False


class TestAdjustSubtaskDependencies:
    """Test suite for dependency ID adjustment."""

    def test_adjust_subtask_dependencies_converts_indices_to_ids(self):
        """Test conversion from indices to subtask IDs."""
        # Arrange
        parent_id = "task-1"
        decomposition = {
            "subtasks": [
                {"name": "Sub 1", "dependencies": []},
                {"name": "Sub 2", "dependencies": [0]},
                {"name": "Sub 3", "dependencies": [0, 1]},
            ]
        }

        # Act
        result = _adjust_subtask_dependencies(parent_id, decomposition)

        # Assert
        assert result["subtasks"][1]["dependencies"] == ["task-1_sub_1"]
        assert result["subtasks"][2]["dependencies"] == [
            "task-1_sub_1",
            "task-1_sub_2",
        ]

    def test_adjust_subtask_dependencies_handles_empty_dependencies(self):
        """Test adjustment handles subtasks with no dependencies."""
        # Arrange
        parent_id = "task-1"
        decomposition = {
            "subtasks": [
                {"name": "Sub 1", "dependencies": []},
                {"name": "Sub 2"},  # No dependencies key
            ]
        }

        # Act
        result = _adjust_subtask_dependencies(parent_id, decomposition)

        # Assert
        assert result["subtasks"][0]["dependencies"] == []
        assert "dependencies" not in result["subtasks"][1]

    def test_adjust_subtask_dependencies_rejects_string_dependencies(self, caplog):
        """Test non-integer dependencies are rejected and logged as errors."""
        # Arrange
        parent_id = "task-1"
        decomposition = {
            "subtasks": [
                {"name": "Sub 1", "dependencies": []},
                {
                    "name": "Sub 2",
                    "dependencies": ["task_xxx_sub_1"],  # Invalid string dependency
                },
            ]
        }

        # Act
        result = _adjust_subtask_dependencies(parent_id, decomposition)

        # Assert
        # String dependency should be rejected, leaving empty list
        assert result["subtasks"][1]["dependencies"] == []
        # Should log error about non-integer dependency
        assert "non-integer dependency" in caplog.text.lower()

    def test_adjust_subtask_dependencies_handles_invalid_indices(self, caplog):
        """Test out-of-range dependency indices are rejected with warning."""
        # Arrange
        parent_id = "task-1"
        decomposition = {
            "subtasks": [
                {"name": "Sub 1", "dependencies": []},
                {"name": "Sub 2", "dependencies": [0, 5]},  # Index 5 doesn't exist
            ]
        }

        # Act
        result = _adjust_subtask_dependencies(parent_id, decomposition)

        # Assert
        # Valid dependency should be included, invalid should be skipped
        assert result["subtasks"][1]["dependencies"] == ["task-1_sub_1"]
        # Should log warning about invalid index
        assert "invalid dependency index" in caplog.text.lower()


class TestCalculateDependencyLevels:
    """Test suite for dependency level calculation."""

    def test_calculate_levels_no_dependencies(self):
        """Test all tasks at level 0 when no dependencies."""
        # Arrange
        subtasks = [
            {"name": "Task 1", "dependencies": []},
            {"name": "Task 2", "dependencies": []},
            {"name": "Task 3", "dependencies": []},
        ]

        # Act
        levels = _calculate_dependency_levels(subtasks)

        # Assert
        assert 0 in levels
        assert len(levels[0]) == 3
        assert levels[0] == [0, 1, 2]

    def test_calculate_levels_sequential_chain(self):
        """Test sequential chain creates increasing levels."""
        # Arrange
        subtasks = [
            {"name": "Task 1", "dependencies": []},
            {"name": "Task 2", "dependencies": [0]},
            {"name": "Task 3", "dependencies": [1]},
        ]

        # Act
        levels = _calculate_dependency_levels(subtasks)

        # Assert
        assert len(levels) == 3
        assert levels[0] == [0]
        assert levels[1] == [1]
        assert levels[2] == [2]

    def test_calculate_levels_parallel_branches(self):
        """Test parallel branches at same level."""
        # Arrange
        subtasks = [
            {"name": "Task 1", "dependencies": []},
            {"name": "Task 2", "dependencies": [0]},
            {"name": "Task 3", "dependencies": [0]},
            {"name": "Task 4", "dependencies": [1, 2]},
        ]

        # Act
        levels = _calculate_dependency_levels(subtasks)

        # Assert
        assert levels[0] == [0]  # Root task
        assert set(levels[1]) == {1, 2}  # Parallel branches
        assert levels[2] == [3]  # Joins branches

    def test_calculate_levels_complex_dag(self):
        """Test complex DAG with multiple levels."""
        # Arrange
        subtasks = [
            {"name": "Task 1", "dependencies": []},
            {"name": "Task 2", "dependencies": []},
            {"name": "Task 3", "dependencies": [0]},
            {"name": "Task 4", "dependencies": [0, 1]},
            {"name": "Task 5", "dependencies": [2, 3]},
        ]

        # Act
        levels = _calculate_dependency_levels(subtasks)

        # Assert
        assert set(levels[0]) == {0, 1}  # Two roots
        assert set(levels[1]) == {2, 3}  # Both depend on level 0
        assert levels[2] == [4]  # Depends on level 1


class TestAnalyzeParallelism:
    """Test suite for parallelism analysis."""

    def test_analyze_empty_decomposition(self):
        """Test analysis handles empty decomposition."""
        # Arrange
        decomposition = {"subtasks": []}

        # Act
        result = _analyze_parallelism(decomposition)

        # Assert
        assert result["parallelizable_percentage"] == 0.0
        assert result["max_parallel_workers"] == 0
        assert result["dependency_chain_depth"] == 0

    def test_analyze_fully_parallel_tasks(self):
        """Test analysis of fully parallelizable tasks."""
        # Arrange
        decomposition = {
            "subtasks": [
                {"name": "Task 1", "dependencies": [], "dependency_types": []},
                {"name": "Task 2", "dependencies": [], "dependency_types": []},
                {"name": "Task 3", "dependencies": [], "dependency_types": []},
                {"name": "Task 4", "dependencies": [], "dependency_types": []},
            ]
        }

        # Act
        result = _analyze_parallelism(decomposition)

        # Assert
        assert result["parallelizable_percentage"] == 100.0  # All have 0 dependencies
        assert result["max_parallel_workers"] == 4  # All can run in parallel
        assert result["dependency_chain_depth"] == 1  # Only one level
        assert result["soft_dependency_count"] == 0
        assert result["hard_dependency_count"] == 0

    def test_analyze_sequential_chain(self):
        """Test analysis of sequential chain."""
        # Arrange
        decomposition = {
            "subtasks": [
                {"name": "Task 1", "dependencies": [], "dependency_types": []},
                {"name": "Task 2", "dependencies": [0], "dependency_types": ["hard"]},
                {"name": "Task 3", "dependencies": [1], "dependency_types": ["hard"]},
                {"name": "Task 4", "dependencies": [2], "dependency_types": ["hard"]},
            ]
        }

        # Act
        result = _analyze_parallelism(decomposition)

        # Assert
        assert result["parallelizable_percentage"] == 100.0  # All have 0-1 dependencies
        assert result["max_parallel_workers"] == 1  # Only one at each level
        assert result["dependency_chain_depth"] == 4  # Four levels deep
        assert result["soft_dependency_count"] == 0
        assert result["hard_dependency_count"] == 3

    def test_analyze_mixed_dependencies(self):
        """Test analysis with mix of parallel and sequential."""
        # Arrange
        decomposition = {
            "subtasks": [
                {"name": "Task 1", "dependencies": [], "dependency_types": []},
                {"name": "Task 2", "dependencies": [0], "dependency_types": ["soft"]},
                {"name": "Task 3", "dependencies": [0], "dependency_types": ["soft"]},
                {"name": "Task 4", "dependencies": [0], "dependency_types": ["soft"]},
                {
                    "name": "Task 5",
                    "dependencies": [1, 2, 3],
                    "dependency_types": ["hard", "hard", "hard"],
                },
            ]
        }

        # Act
        result = _analyze_parallelism(decomposition)

        # Assert
        assert result["parallelizable_percentage"] == 80.0  # 4 of 5 have 0-1 deps
        assert result["max_parallel_workers"] == 3  # Tasks 2,3,4 can run in parallel
        assert result["dependency_chain_depth"] == 3  # Three levels (0, 1, 2)
        assert result["soft_dependency_count"] == 3
        assert result["hard_dependency_count"] == 3

    def test_analyze_parallelism_score_high(self):
        """Test high parallelism score for optimal decomposition."""
        # Arrange - Optimal: 80% parallelizable, mostly soft deps
        decomposition = {
            "subtasks": [
                {"name": "Task 1", "dependencies": [], "dependency_types": []},
                {"name": "Task 2", "dependencies": [0], "dependency_types": ["soft"]},
                {"name": "Task 3", "dependencies": [0], "dependency_types": ["soft"]},
                {"name": "Task 4", "dependencies": [0], "dependency_types": ["soft"]},
                {"name": "Task 5", "dependencies": [0], "dependency_types": ["soft"]},
            ]
        }

        # Act
        result = _analyze_parallelism(decomposition)

        # Assert
        assert result["parallelism_score"] > 80.0  # Should be high score

    def test_analyze_parallelism_score_low(self):
        """Test low parallelism score for sequential decomposition."""
        # Arrange - Poor: sequential chain, all hard deps
        decomposition = {
            "subtasks": [
                {"name": "Task 1", "dependencies": [], "dependency_types": []},
                {"name": "Task 2", "dependencies": [0], "dependency_types": ["hard"]},
                {"name": "Task 3", "dependencies": [1], "dependency_types": ["hard"]},
                {
                    "name": "Task 4",
                    "dependencies": [2],
                    "dependency_types": ["hard"],
                },
                {
                    "name": "Task 5",
                    "dependencies": [3],
                    "dependency_types": ["hard"],
                },
            ]
        }

        # Act
        result = _analyze_parallelism(decomposition)

        # Assert
        assert result["parallelism_score"] < 55.0  # Should be low score (adjusted)

    def test_analyze_counts_dependency_types_correctly(self):
        """Test accurate counting of soft vs hard dependencies."""
        # Arrange
        decomposition = {
            "subtasks": [
                {"name": "Task 1", "dependencies": [], "dependency_types": []},
                {
                    "name": "Task 2",
                    "dependencies": [0],
                    "dependency_types": ["soft"],
                },
                {
                    "name": "Task 3",
                    "dependencies": [0],
                    "dependency_types": ["hard"],
                },
                {
                    "name": "Task 4",
                    "dependencies": [1, 2],
                    "dependency_types": ["soft", "hard"],
                },
            ]
        }

        # Act
        result = _analyze_parallelism(decomposition)

        # Assert
        assert result["soft_dependency_count"] == 2
        assert result["hard_dependency_count"] == 2


class TestParentCriteriaGrounding:
    """
    #557 Fix 1: subtask acceptance criteria must be grounded in the
    parent task's criteria, not invented blind. For contract_first the
    parent's acceptance_criteria are contract-derived, so partitioning
    them keeps subtask criteria traceable to the contract.
    """

    def _task(self, acceptance_criteria):
        return Task(
            id="task-1",
            name="Implement Game State Domain",
            description="Build the game state module",
            status=TaskStatus.TODO,
            priority=Priority.HIGH,
            assigned_to=None,
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc),
            due_date=None,
            estimated_hours=6.0,
            labels=["backend"],
            acceptance_criteria=acceptance_criteria,
        )

    def test_parent_criteria_appear_in_prompt(self) -> None:
        """Parent acceptance criteria are listed in the decomposition prompt."""
        task = self._task(
            [
                "GameState interface exported with score/grid/status",
                "resetGame() returns a fresh GameState",
            ]
        )
        prompt = _build_decomposition_prompt(task, project_context=None)

        assert "Parent Acceptance Criteria" in prompt
        assert "GameState interface exported with score/grid/status" in prompt
        assert "resetGame() returns a fresh GameState" in prompt

    def test_prompt_instructs_partition_not_invent(self) -> None:
        """The prompt tells the planner to draw from parent criteria, not invent."""
        task = self._task(["Criterion A", "Criterion B"])
        prompt = _build_decomposition_prompt(task, project_context=None)

        assert "MUST be drawn from" in prompt
        assert "Do NOT invent" in prompt

    def test_no_parent_criteria_omits_the_block(self) -> None:
        """With no parent criteria, the authoritative block is absent —
        the planner invents criteria (feature_based path)."""
        task = self._task([])
        prompt = _build_decomposition_prompt(task, project_context=None)

        assert "Parent Acceptance Criteria (authoritative)" not in prompt
